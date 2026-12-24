"""Sentinel gateway: REST for orders and accounts, WebSocket for live market data.

    uvicorn server:app --port 8000

  GET    /book                     current book snapshot
  POST   /orders                   {"trader": 1, "side": "Buy", "qty": 1, "price": 5000.25}
                                   (omit price for a market order)
  DELETE /orders/{id}?trader=1     cancel
  GET    /accounts/{trader}        position and P&L
  GET    /orders?trader=1          open orders
  GET    /events/{trader}          order/fill history (input for the tilt engine)
  GET    /risk/{trader}            tilt report: level, score, alerts with evidence
  GET/PUT /risk/{trader}/settings  daily loss limit, opt-in cooldown, rule thresholds
  WS     /ws/market                streams a book snapshot every step
  WS     /ws/alerts/{trader}       pushes a risk report whenever the level changes
  POST   /copilot/{trader}         {"question": "..."} -> AI answer grounded in live data
                                   (needs ANTHROPIC_API_KEY)
"""
from __future__ import annotations

import asyncio
import contextlib
import os
from typing import Optional

import sentinel_engine as se
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from bots import Simulation
from exchange import to_ticks
from copilot import Copilot
from tilt import TILT, Guard, RiskSettings, assess

STEP_SECONDS = float(os.getenv("SENTINEL_STEP", "0.25"))
MAX_ORDER_QTY = 50


class OrderIn(BaseModel):
    trader: int = Field(ge=1, lt=1000, description="human traders use ids 1-999; bots use 1000+")
    side: str = Field(pattern="^(Buy|Sell)$")
    qty: int = Field(ge=1, le=MAX_ORDER_QTY)
    price: Optional[float] = Field(default=None, gt=0)


class Hub:
    """Fans each market snapshot out to every connected WebSocket client."""
    def __init__(self):
        self.clients: set[WebSocket] = set()

    async def broadcast(self, msg: dict):
        dead = []
        for ws in self.clients:
            try:
                await ws.send_json(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


sim = Simulation()
hub = Hub()
guard = Guard()
alert_hubs: dict[int, Hub] = {}
copilot = Copilot(sim.ex, guard)


def copilot_ready() -> bool:
    return copilot._client is not None or bool(os.getenv("ANTHROPIC_API_KEY"))
last_level: dict[int, str] = {}


def risk_report(trader: int):
    report = assess(sim.ex.events[trader], guard.for_trader(trader))
    guard.update(trader, report)
    out = report.to_dict()
    out["cooldown_seconds_left"] = round(guard.blocked_for(trader), 1)
    return report, out


async def push_if_changed(trader: int):
    report, out = risk_report(trader)
    changed = last_level.get(trader) != report.level
    if changed or report.alerts:
        last_level[trader] = report.level
        if trader in alert_hubs:
            await alert_hubs[trader].broadcast({"type": "risk", **out})
    # Proactive AI nudge when a trader newly hits tilt and someone is listening.
    if changed and report.level == TILT and trader in alert_hubs and copilot_ready():
        asyncio.create_task(_send_nudge(trader))


async def _send_nudge(trader: int):
    try:
        ans = await asyncio.to_thread(copilot.nudge, trader)
        await alert_hubs[trader].broadcast({"type": "copilot", **ans.to_dict()})
    except Exception as e:   # an AI outage must never break trading
        print(f"copilot nudge failed: {e}")


async def run_market():
    while True:
        sim.step()
        await hub.broadcast({"type": "book", **sim.ex.snapshot()})
        await asyncio.sleep(STEP_SECONDS)


@contextlib.asynccontextmanager
async def lifespan(_app):
    for _ in range(20):          # warm up so the book has liquidity on first request
        sim.step()
    task = asyncio.create_task(run_market()) if os.getenv("SENTINEL_NO_LOOP") != "1" else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Sentinel Gateway", lifespan=lifespan)
# Lets the Expo web build call the API during local development.
# Lock this down to known origins before deploying anywhere public.
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("SENTINEL_CORS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/book")
def book(levels: int = 10):
    return sim.ex.snapshot(levels)


@app.post("/orders")
async def place(o: OrderIn):
    left = guard.blocked_for(o.trader)
    pos = sim.ex.account(o.trader).position
    reduces_risk = (pos > 0 and o.side == "Sell" or pos < 0 and o.side == "Buy") and o.qty <= abs(pos)
    if left and not reduces_risk:   # a cooldown never traps you in a position
        raise HTTPException(423, {"reason": "cooldown", "seconds_left": round(left, 1),
                                  "message": "You turned on cooldowns. Take a breather."})
    try:
        ticks = to_ticks(o.price) if o.price is not None else None
    except ValueError as e:
        raise HTTPException(422, str(e))
    side = se.Side.Buy if o.side == "Buy" else se.Side.Sell
    result = sim.ex.submit(o.trader, side, o.qty, ticks)
    if result["status"] == "rejected":
        raise HTTPException(400, result)
    await push_if_changed(o.trader)
    result["risk"] = risk_report(o.trader)[1]
    return result


@app.delete("/orders/{oid}")
def cancel(oid: int, trader: int):
    if not sim.ex.cancel(trader, oid):
        raise HTTPException(404, "no such open order for this trader")
    return {"id": oid, "status": "cancelled"}


@app.get("/orders")
def open_orders(trader: int):
    return sim.ex.orders_for(trader)


@app.get("/accounts/{trader}")
def account(trader: int):
    return sim.ex.account(trader).snapshot(sim.ex.mark())


@app.get("/events/{trader}")
def events(trader: int, limit: int = 200):
    return sim.ex.events[trader][-limit:]


class SettingsIn(BaseModel):
    daily_loss_limit: Optional[float] = Field(default=None, gt=0)
    cooldown_enabled: Optional[bool] = None
    cooldown_minutes: Optional[float] = Field(default=None, gt=0, le=240)
    loss_streak: Optional[int] = Field(default=None, ge=2)
    size_multiple: Optional[float] = Field(default=None, gt=1)


@app.get("/risk/{trader}")
def risk(trader: int):
    return risk_report(trader)[1]


@app.get("/risk/{trader}/settings")
def get_settings(trader: int):
    return guard.for_trader(trader).__dict__


@app.put("/risk/{trader}/settings")
def update_settings(trader: int, body: SettingsIn):
    s = guard.for_trader(trader)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(s, k, v)
    return s.__dict__


class QuestionIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


@app.post("/copilot/{trader}")
async def ask_copilot(trader: int, body: QuestionIn):
    if not copilot_ready():
        raise HTTPException(503, "Copilot needs ANTHROPIC_API_KEY set on the server.")
    ans = await asyncio.to_thread(copilot.ask, trader, body.question)
    return ans.to_dict()


@app.websocket("/ws/alerts/{trader}")
async def alert_feed(ws: WebSocket, trader: int):
    await ws.accept()
    alert_hubs.setdefault(trader, Hub()).clients.add(ws)
    await ws.send_json({"type": "risk", **risk_report(trader)[1]})
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        alert_hubs[trader].clients.discard(ws)


@app.websocket("/ws/market")
async def market_feed(ws: WebSocket):
    await ws.accept()
    hub.clients.add(ws)
    await ws.send_json({"type": "book", **sim.ex.snapshot()})
    try:
        while True:
            await ws.receive_text()   # keep the connection open; clients don't need to send
    except WebSocketDisconnect:
        hub.clients.discard(ws)
