"""Copilot tests use a scripted fake Claude client: no API key or network needed.
They check the agent loop itself: tools really run against exchange state,
results flow back, errors are handled, and the loop is bounded."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import sentinel_engine as se

import copilot as cp
from exchange import Exchange
from tilt import Guard


def text(t):
    return NS(type="text", text=t)


def tool(name, args=None, id_="t1"):
    return NS(type="tool_use", name=name, input=args or {}, id=id_)


def reply(*blocks, stop="end_turn", tin=100, tout=20):
    return NS(content=list(blocks), stop_reason=stop, usage=NS(input_tokens=tin, output_tokens=tout))


class FakeClaude:
    def __init__(self, script):
        self.script, self.calls = list(script), []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return self.script.pop(0)


def setup_losing_trader():
    ex = Exchange()
    ex.submit(1001, se.Side.Sell, 10, 20001)
    ex.submit(1001, se.Side.Buy, 10, 19999)
    ex.submit(1, se.Side.Buy, 2)            # buys at 5000.25
    ex.submit(1, se.Side.Sell, 2)           # sells at 4999.75 -> -2 ticks x 2 = -$50
    return ex


def test_tools_run_against_live_state_and_results_flow_back():
    ex = setup_losing_trader()
    fake = FakeClaude([
        reply(tool("get_account", id_="a"), tool("get_closed_trades", {"limit": 5}, id_="b"),
              stop="tool_use"),
        reply(text("You lost $50 on your last trade by crossing the spread."), tin=300, tout=40),
    ])
    ans = cp.Copilot(ex, Guard(), client=fake).ask(1, "Why am I down?")
    assert ans.text.startswith("You lost $50")
    assert [c["tool"] for c in ans.tool_calls] == ["get_account", "get_closed_trades"]
    # Second request must carry both tool results, with real numbers in them.
    results = fake.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]
    account = json.loads(results[0]["content"])
    trades = json.loads(results[1]["content"])
    assert account["realized"] == -50.0 and account["position"] == 0
    assert trades[-1]["pnl"] == -50.0 and trades[-1]["qty"] == 2
    assert (ans.input_tokens, ans.output_tokens) == (400, 60)


def test_only_read_only_tools_are_offered():
    names = {t["name"] for t in cp.TOOLS}
    assert names == {"get_account", "get_risk_report", "get_closed_trades",
                     "get_recent_activity", "get_market"}
    assert not any(w in n for n in names for w in ("place", "cancel", "order", "submit"))


def test_tool_error_is_reported_not_raised():
    fake = FakeClaude([reply(tool("delete_everything"), stop="tool_use"),
                       reply(text("I can't do that."))])
    ans = cp.Copilot(Exchange(), Guard(), client=fake).ask(1, "hi")
    err = fake.calls[1]["messages"][-1]["content"][0]
    assert err["is_error"] is True and "unknown tool" in err["content"]
    assert ans.text == "I can't do that."


def test_loop_is_bounded():
    fake = FakeClaude([reply(tool("get_market"), stop="tool_use")] * cp.MAX_TURNS)
    ans = cp.Copilot(Exchange(), Guard(), client=fake).ask(1, "loop forever")
    assert ans.stopped_early and len(fake.calls) == cp.MAX_TURNS


def test_risk_tool_includes_evidence_and_settings():
    ex = setup_losing_trader()
    g = Guard()
    g.for_trader(1).daily_loss_limit = 60          # $50 loss = 83% of limit
    report = cp.ToolBox(ex, g, 1).run("get_risk_report", {})
    assert report["settings"]["daily_loss_limit"] == 60
    assert any(a["rule"] == "daily_loss_warning" for a in report["alerts"])


def test_follow_up_keeps_short_history():
    fake = FakeClaude([reply(text("First answer.")), reply(text("Second answer."))])
    c = cp.Copilot(Exchange(), Guard(), client=fake)
    c.ask(1, "q1"); c.ask(1, "q2")
    sent = fake.calls[1]["messages"]
    assert [m["content"] for m in sent] == ["q1", "First answer.", "q2"]


def test_api_returns_503_without_key(monkeypatch):
    import os
    os.environ["SENTINEL_NO_LOOP"] = "1"
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import server
    from fastapi.testclient import TestClient
    server.copilot._client = None
    with TestClient(server.app) as c:
        assert c.post("/copilot/1", json={"question": "hi"}).status_code == 503
        server.copilot._client = FakeClaude([reply(text("Calm so far."))])
        r = c.post("/copilot/1", json={"question": "how am I doing?"})
        assert r.status_code == 200 and r.json()["text"] == "Calm so far."
    server.copilot._client = None


def test_tools_are_safe_while_market_moves():
    """Smoke test: copilot reads from a worker thread while the market loop mutates
    state. Races are timing-dependent, so passing cannot prove there are none;
    the guarantee comes from every read and write holding Exchange.lock."""
    import threading
    from bots import Simulation
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-4)          # switch threads often to make races likelier
    sim = Simulation()
    box = cp.ToolBox(sim.ex, Guard(), 2001)
    stop = threading.Event()
    def market():
        while not stop.is_set():
            sim.step()
    t = threading.Thread(target=market); t.start()
    try:
        for _ in range(300):
            box.run("get_market", {"levels": 10})
            box.run("get_recent_activity", {"limit": 50})
            box.run("get_closed_trades", {"limit": 50})
    finally:
        stop.set(); t.join()
        sys.setswitchinterval(old)
