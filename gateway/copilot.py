"""AI copilot: a Claude agent that answers questions about YOUR trading,
grounded in live data through tools.

Design rules
- Read-only tools. The copilot can look at the account, risk report, history
  and order book, but has no tool that places or cancels orders.
- Grounded. The system prompt requires it to fetch data before making any
  claim, and every tool result is real exchange state, not a guess.
- Bounded. The tool loop stops after MAX_TURNS so a confused model can't spin.
- Tool errors go back to the model as is_error results instead of crashing.
- Token usage is counted per question so cost is visible.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Callable

from exchange import Exchange, to_price
from tilt import Guard, _closed_trades, assess

MODEL = os.getenv("SENTINEL_MODEL", "claude-sonnet-5-5")
MAX_TURNS = 6
HISTORY_MESSAGES = 12

SYSTEM_PROMPT = """You are Sentinel, a calm trading-risk copilot inside a futures trading app (ES, the E-mini S&P 500; 1 tick = 0.25 points = $12.50).

How you work:
- Before stating any number about the trader's account, trades, risk or the market, call a tool to get it. Never estimate or invent figures.
- Explain risk in plain, kind, direct language. Name the specific behaviour and the evidence (for example "you doubled your size 12 seconds after a $80 loss").
- You only observe. You cannot place, cancel or change orders, and you must not tell the trader to buy or sell, predict prices, or give personalised financial advice. You can suggest process steps: pausing, reducing size, sticking to their own rules, or turning on a cooldown in settings.
- If the trader seems on tilt, lead with that, gently.
- Keep answers short: 2 to 5 sentences unless asked for detail."""

TOOLS = [
    {"name": "get_account",
     "description": "Current position, average entry price, realized and unrealized P&L, fees and net P&L for the trader.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_risk_report",
     "description": "Tilt engine report: level (calm/caution/tilt), score 0-100, each triggered rule with its evidence, today's P&L, current losing streak, and the trader's risk settings.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_closed_trades",
     "description": "The trader's most recent closed trades with realized P&L, quantity and time, newest last, plus seconds since the previous trade.",
     "input_schema": {"type": "object", "properties": {
         "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "How many trades (default 10)."}}}},
    {"name": "get_recent_activity",
     "description": "The trader's raw recent events (orders, fills, cancels) with timestamps, newest last.",
     "input_schema": {"type": "object", "properties": {
         "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "How many events (default 20)."}}}},
    {"name": "get_market",
     "description": "Live ES order book: best bid/ask, spread, top price levels with size, last price and recent trades.",
     "input_schema": {"type": "object", "properties": {
         "levels": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Book depth per side (default 5)."}}}},
]


@dataclass
class ToolBox:
    """Executes copilot tools against live exchange state for one trader."""
    ex: Exchange
    guard: Guard
    trader: int

    def run(self, name: str, args: dict) -> Any:
        fn: Callable[..., Any] | None = getattr(self, f"_t_{name}", None)
        if fn is None:
            raise ValueError(f"unknown tool {name}")
        with self.ex.lock:   # read a consistent snapshot; the market keeps moving on another thread
            return json.loads(json.dumps(fn(**args), default=str))

    def _t_get_account(self):
        return self.ex.account(self.trader).snapshot(self.ex.mark())

    def _t_get_risk_report(self):
        s = self.guard.for_trader(self.trader)
        out = assess(self.ex.events[self.trader], s).to_dict()
        out["settings"] = {"daily_loss_limit": s.daily_loss_limit,
                           "cooldown_enabled": s.cooldown_enabled,
                           "cooldown_minutes": s.cooldown_minutes}
        out["cooldown_seconds_left"] = round(self.guard.blocked_for(self.trader), 1)
        return out

    def _t_get_closed_trades(self, limit: int = 10):
        events = self.ex.events[self.trader]
        qty = {e["id"]: e["qty"] for e in events if e["type"] == "order"}
        trades = _closed_trades(events)[-limit:]
        out, prev = [], None
        for t in trades:
            out.append({"order_id": t["id"], "pnl": round(t["pnl"], 2), "qty": qty.get(t["id"]),
                        "time": t["t"],
                        "seconds_since_previous": round(t["t"] - prev, 1) if prev else None})
            prev = t["t"]
        return out

    def _t_get_recent_activity(self, limit: int = 20):
        return self.ex.events[self.trader][-limit:]

    def _t_get_market(self, levels: int = 5):
        snap = self.ex.snapshot(levels)
        if snap["best_bid"] is not None and snap["best_ask"] is not None:
            snap["spread"] = snap["best_ask"] - snap["best_bid"]
        snap["trades"] = snap["trades"][-10:]
        return snap


@dataclass
class Answer:
    text: str
    tool_calls: list = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    stopped_early: bool = False

    def to_dict(self):
        return self.__dict__


class Copilot:
    def __init__(self, ex: Exchange, guard: Guard, client=None, model: str = MODEL):
        self.ex, self.guard, self.model = ex, guard, model
        self._client = client
        self.history: dict[int, list] = {}

    @property
    def client(self):
        if self._client is None:
            from anthropic import Anthropic   # imported lazily so tests need no key
            self._client = Anthropic()
        return self._client

    def ask(self, trader: int, question: str) -> Answer:
        box = ToolBox(self.ex, self.guard, trader)
        messages = list(self.history.get(trader, [])) + [{"role": "user", "content": question}]
        ans = Answer(text="")

        for _ in range(MAX_TURNS):
            msg = self.client.messages.create(model=self.model, max_tokens=800,
                                              system=SYSTEM_PROMPT, tools=TOOLS, messages=list(messages))
            ans.input_tokens += msg.usage.input_tokens
            ans.output_tokens += msg.usage.output_tokens
            messages.append({"role": "assistant", "content": msg.content})

            if msg.stop_reason != "tool_use":
                ans.text = "".join(b.text for b in msg.content if b.type == "text").strip()
                break

            results = []
            for block in (b for b in msg.content if b.type == "tool_use"):
                try:
                    data = box.run(block.name, dict(block.input or {}))
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": json.dumps(data, default=str)})
                    ans.tool_calls.append({"tool": block.name, "input": block.input})
                except Exception as e:  # the model sees the error and can recover
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "is_error": True, "content": f"{type(e).__name__}: {e}"})
                    ans.tool_calls.append({"tool": block.name, "input": block.input, "error": str(e)})
            messages.append({"role": "user", "content": results})
        else:
            ans.stopped_early = True
            ans.text = "I couldn't finish looking that up. Please try asking more specifically."

        # Keep a short plain-text history so follow-up questions have context.
        hist = self.history.setdefault(trader, [])
        hist += [{"role": "user", "content": question}, {"role": "assistant", "content": ans.text}]
        del hist[:-HISTORY_MESSAGES]
        return ans

    def nudge(self, trader: int) -> Answer:
        """Proactive message when the tilt engine flags a trader."""
        return self.ask(trader, "[automatic check] My risk level just changed. In 2 sentences, "
                                "tell me what you see and one process step I could take.")
