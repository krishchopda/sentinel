"""Tilt engine: spots emotional, risky trading from a trader's own event stream.

It reads the per-trader log the exchange already writes (orders, fills with
realized P&L, cancels) and checks five behaviour rules. Every alert carries
the evidence behind it, so the AI copilot can explain it in plain words.

Pure functions, no I/O: given the same events and settings, the result is
always the same, which keeps it easy to test and audit.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field

CALM, CAUTION, TILT = "calm", "caution", "tilt"


@dataclass
class RiskSettings:
    daily_loss_limit: float = 500.0     # dollars of realized loss per day
    warn_at: float = 0.8                # warn when this share of the limit is used
    loss_streak: int = 3                # consecutive losing trades
    revenge_seconds: float = 30.0       # new order this soon after a loss
    size_multiple: float = 2.0          # order this many times bigger than usual
    size_window_seconds: float = 600.0  # ...within this long after a loss
    overtrade_window_seconds: float = 300.0
    overtrade_orders: int = 10          # orders inside the window
    cooldown_enabled: bool = False      # opt-in: block new orders when on tilt
    cooldown_minutes: float = 10.0


@dataclass
class Alert:
    rule: str
    severity: int                       # points added to the risk score
    message: str
    evidence: dict = field(default_factory=dict)


@dataclass
class RiskReport:
    level: str
    score: int
    alerts: list
    stats: dict

    def to_dict(self) -> dict:
        return {"level": self.level, "score": self.score, "stats": self.stats,
                "alerts": [a.__dict__ for a in self.alerts]}


def _closed_trades(events: list[dict]) -> list[dict]:
    """Group fills by order id; an order that realized P&L is a closed trade."""
    by_order: dict[int, dict] = {}
    for e in events:
        if e["type"] != "fill" or not e.get("realized"):
            continue
        t = by_order.setdefault(e["id"], {"id": e["id"], "t": e["t"], "pnl": 0.0})
        t["pnl"] += e["realized"]
        t["t"] = max(t["t"], e["t"])
    return sorted(by_order.values(), key=lambda t: t["t"])


def _same_day(t: float, now: float) -> bool:
    return time.gmtime(t)[:3] == time.gmtime(now)[:3]


def assess(events: list[dict], settings: RiskSettings, now: float | None = None) -> RiskReport:
    now = time.time() if now is None else now
    orders = [e for e in events if e["type"] == "order"]
    closed = _closed_trades(events)
    alerts: list[Alert] = []

    # Rule 1: daily loss limit.
    day_pnl = round(sum(c["pnl"] for c in closed if _same_day(c["t"], now)), 2)
    limit = settings.daily_loss_limit
    if day_pnl <= -limit:
        alerts.append(Alert("daily_loss_limit", 100,
                            f"You've lost ${-day_pnl:,.2f} today, past your ${limit:,.0f} limit.",
                            {"day_pnl": day_pnl, "limit": limit}))
    elif day_pnl <= -settings.warn_at * limit:
        alerts.append(Alert("daily_loss_warning", 30,
                            f"You've used {(-day_pnl / limit):.0%} of your ${limit:,.0f} daily loss limit.",
                            {"day_pnl": day_pnl, "limit": limit}))

    # Rule 2: losing streak.
    streak = 0
    for c in reversed(closed):
        if c["pnl"] >= 0:
            break
        streak += 1
    if streak >= settings.loss_streak:
        alerts.append(Alert("loss_streak", 25, f"{streak} losing trades in a row.",
                            {"streak": streak,
                             "losses": [round(c["pnl"], 2) for c in closed[-streak:]]}))

    last_loss = next((c for c in reversed(closed) if c["pnl"] < 0), None)
    last_order = orders[-1] if orders else None

    if last_order and last_loss and last_order["t"] >= last_loss["t"] \
            and last_order["id"] != last_loss["id"]:
        gap = last_order["t"] - last_loss["t"]

        # Rule 3: revenge re-entry right after a loss.
        if gap <= settings.revenge_seconds:
            alerts.append(Alert("revenge_entry", 25,
                                f"New order {gap:.0f}s after a ${-last_loss['pnl']:,.2f} loss.",
                                {"seconds_after_loss": round(gap, 1),
                                 "loss": round(last_loss["pnl"], 2)}))

        # Rule 4: size escalation after a loss.
        earlier = [o["qty"] for o in orders[:-1]]
        if len(earlier) >= 3 and gap <= settings.size_window_seconds:
            usual = statistics.median(earlier)
            if last_order["qty"] >= settings.size_multiple * usual:
                alerts.append(Alert("size_escalation", 35,
                                    f"Order size {last_order['qty']} is {last_order['qty'] / usual:.1f}x "
                                    f"your usual {usual:g}, placed after a loss.",
                                    {"qty": last_order["qty"], "usual_qty": usual}))

    # Rule 5: overtrading.
    recent = [o for o in orders if now - o["t"] <= settings.overtrade_window_seconds]
    if len(recent) >= settings.overtrade_orders:
        mins = settings.overtrade_window_seconds / 60
        alerts.append(Alert("overtrading", 20,
                            f"{len(recent)} orders in the last {mins:g} minutes.",
                            {"orders": len(recent), "window_minutes": mins}))

    score = min(100, sum(a.severity for a in alerts))
    level = TILT if score >= 60 else CAUTION if score >= 20 else CALM
    stats = {"day_pnl": day_pnl, "loss_streak": streak, "orders_today":
             sum(1 for o in orders if _same_day(o["t"], now)), "closed_trades": len(closed)}
    return RiskReport(level, score, alerts, stats)


@dataclass
class Guard:
    """Tracks opt-in cooldowns per trader."""
    settings: dict = field(default_factory=dict)
    cooldown_until: dict = field(default_factory=dict)

    def for_trader(self, trader: int) -> RiskSettings:
        return self.settings.setdefault(trader, RiskSettings())

    def blocked_for(self, trader: int, now: float | None = None) -> float:
        """Seconds of cooldown left (0 if free to trade)."""
        now = time.time() if now is None else now
        return max(0.0, self.cooldown_until.get(trader, 0.0) - now)

    def update(self, trader: int, report: RiskReport, now: float | None = None) -> None:
        now = time.time() if now is None else now
        s = self.for_trader(trader)
        if s.cooldown_enabled and report.level == TILT and not self.blocked_for(trader, now):
            self.cooldown_until[trader] = now + s.cooldown_minutes * 60
