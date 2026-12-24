import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["SENTINEL_NO_LOOP"] = "1"   # tests step the market by hand

import pytest
import sentinel_engine as se
from fastapi.testclient import TestClient

from bots import Simulation
from exchange import TICK_VALUE, Account, Exchange, to_ticks


# ---- accounting: every number below can be checked by hand ----

def test_round_trip_long():
    a = Account(1)
    a.apply_fill(se.Side.Buy, 20000, 2)              # long 2 @ 5000.00
    pnl = a.apply_fill(se.Side.Sell, 20004, 2)       # sell @ 5001.00: +4 ticks x 2
    assert pnl == 4 * 2 * TICK_VALUE == 100.0
    assert a.position == 0 and a.fees == 4.0


def test_average_price_and_partial_close():
    a = Account(1)
    a.apply_fill(se.Side.Buy, 20000, 1)
    a.apply_fill(se.Side.Buy, 20004, 1)              # avg = 20002
    assert a.avg_price == 20002
    pnl = a.apply_fill(se.Side.Sell, 20010, 1)       # +8 ticks on 1 lot
    assert pnl == 8 * TICK_VALUE and a.position == 1 and a.avg_price == 20002


def test_flip_long_to_short():
    a = Account(1)
    a.apply_fill(se.Side.Buy, 20000, 1)
    pnl = a.apply_fill(se.Side.Sell, 19996, 3)       # close 1 at -4 ticks, open short 2
    assert pnl == -4 * TICK_VALUE
    assert a.position == -2 and a.avg_price == 19996


def test_short_unrealized():
    a = Account(1)
    a.apply_fill(se.Side.Sell, 20000, 1)
    assert a.unrealized(19990) == 10 * TICK_VALUE


def test_tick_grid():
    assert to_ticks(5000.25) == 20001
    with pytest.raises(ValueError):
        to_ticks(5000.1)


# ---- exchange and simulation ----

def test_both_sides_of_a_trade_are_booked():
    ex = Exchange()
    ex.submit(7, se.Side.Sell, 3, 20001)
    r = ex.submit(9, se.Side.Buy, 2)                 # market buy
    assert r["status"] == "filled" and r["fills"][0]["price"] == 5000.25
    assert ex.account(9).position == 2 and ex.account(7).position == -2
    assert ex.open_orders[1].remaining == 1
    assert [e["type"] for e in ex.events[9]] == ["order", "fill"]


def test_simulation_stays_sane():
    sim = Simulation()
    for _ in range(500):
        sim.step()
        bid, ask = sim.ex.book.best_bid(), sim.ex.book.best_ask()
        assert bid is not None and ask is not None and bid < ask
    assert len(sim.ex.trades) > 0
    # Zero-sum: across all traders, net position is flat.
    assert sum(a.position for a in sim.ex.accounts.values()) == 0


# ---- API ----

@pytest.fixture
def client():
    import server
    with TestClient(server.app) as c:
        yield c


def test_api_market_order_updates_account(client):
    book = client.get("/book").json()
    assert book["best_bid"] < book["best_ask"]
    r = client.post("/orders", json={"trader": 1, "side": "Buy", "qty": 1})
    assert r.status_code == 200 and r.json()["status"] == "filled"
    acct = client.get("/accounts/1").json()
    assert acct["position"] == 1
    assert client.get("/events/1").json()[0]["type"] == "order"


def test_api_limit_rest_and_cancel(client):
    r = client.post("/orders", json={"trader": 2, "side": "Buy", "qty": 1, "price": 4000.0})
    oid = r.json()["id"]
    assert r.json()["status"] == "resting"
    assert client.get("/orders", params={"trader": 2}).json()[0]["id"] == oid
    assert client.delete(f"/orders/{oid}", params={"trader": 3}).status_code == 404  # not yours
    assert client.delete(f"/orders/{oid}", params={"trader": 2}).status_code == 200


def test_api_validation(client):
    assert client.post("/orders", json={"trader": 1, "side": "Buy", "qty": 1,
                                        "price": 5000.1}).status_code == 422
    assert client.post("/orders", json={"trader": 1, "side": "Buy", "qty": 0}).status_code == 422
    assert client.post("/orders", json={"trader": 1001, "side": "Buy", "qty": 1}).status_code == 422


def test_websocket_sends_book(client):
    with client.websocket_connect("/ws/market") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "book" and msg["bids"] and msg["asks"]


def test_api_risk_and_cooldown(client):
    import server
    from tilt import TILT
    trader = 5
    client.put(f"/risk/{trader}/settings", json={"daily_loss_limit": 50, "cooldown_enabled": True})
    # Buy then dump: crossing the spread twice loses money on every round trip.
    for _ in range(6):
        if client.post("/orders", json={"trader": trader, "side": "Buy", "qty": 5}).status_code == 423:
            break
        r = client.post("/orders", json={"trader": trader, "side": "Sell", "qty": 5})
        if r.status_code == 423:
            break
        for _ in range(3):
            server.sim.step()
    report = client.get(f"/risk/{trader}").json()
    assert report["level"] == TILT
    assert any(a["rule"] == "daily_loss_limit" for a in report["alerts"])
    blocked = client.post("/orders", json={"trader": trader, "side": "Buy", "qty": 1})
    assert blocked.status_code == 423 and blocked.json()["detail"]["reason"] == "cooldown"


def test_alerts_websocket(client):
    with client.websocket_connect("/ws/alerts/8") as ws:
        first = ws.receive_json()
        assert first["type"] == "risk" and first["level"] == "calm"


def test_cooldown_still_allows_closing(client):
    import server
    trader = 6
    server.guard.for_trader(trader).cooldown_enabled = True
    client.post("/orders", json={"trader": trader, "side": "Buy", "qty": 2})
    server.guard.cooldown_until[trader] = 1e12          # force an active cooldown
    assert client.post("/orders", json={"trader": trader, "side": "Buy", "qty": 1}).status_code == 423
    assert client.post("/orders", json={"trader": trader, "side": "Sell", "qty": 3}).status_code == 423  # would flip short
    assert client.post("/orders", json={"trader": trader, "side": "Sell", "qty": 2}).status_code == 200  # flattening is allowed
    assert client.get(f"/accounts/{trader}").json()["position"] == 0


def test_settings_round_trip(client):
    client.put("/risk/9/settings", json={"daily_loss_limit": 250, "cooldown_enabled": True})
    s = client.get("/risk/9/settings").json()
    assert s["daily_loss_limit"] == 250 and s["cooldown_enabled"] is True
