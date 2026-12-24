"""Exchange layer: wraps the C++ order book with accounts, order tracking and an event log.

Prices are integer ticks inside the engine. Contract: ES (0.25 tick, $12.50 per tick).
Every order and fill is recorded per trader, which is what the tilt engine and
AI copilot will read later.
"""
from __future__ import annotations

import itertools
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

import sentinel_engine as se

TICK_SIZE = 0.25
TICK_VALUE = 12.50
FEE_PER_CONTRACT = 1.00  # per side


def to_price(ticks: int) -> float:
    return ticks * TICK_SIZE


def to_ticks(price: float) -> int:
    ticks = price / TICK_SIZE
    if abs(ticks - round(ticks)) > 1e-9:
        raise ValueError(f"price {price} is not on the {TICK_SIZE} tick grid")
    return int(round(ticks))


@dataclass
class Account:
    """Position and P&L for one trader. avg_price is in ticks."""
    trader: int
    position: int = 0
    avg_price: float = 0.0
    realized: float = 0.0
    fees: float = 0.0

    def apply_fill(self, side: se.Side, price: int, qty: int) -> float:
        """Update position; returns realized P&L (dollars) from this fill."""
        signed = qty if side == se.Side.Buy else -qty
        self.fees += FEE_PER_CONTRACT * qty
        realized = 0.0
        if self.position == 0 or (self.position > 0) == (signed > 0):
            # Opening or adding: weighted-average entry.
            new_pos = self.position + signed
            self.avg_price = (self.avg_price * abs(self.position) + price * qty) / abs(new_pos)
            self.position = new_pos
        else:
            # Reducing, closing or flipping.
            closing = min(qty, abs(self.position))
            direction = 1 if self.position > 0 else -1
            realized = (price - self.avg_price) * closing * direction * TICK_VALUE
            self.realized += realized
            self.position += signed
            if self.position == 0:
                self.avg_price = 0.0
            elif (self.position > 0) != (direction > 0):
                self.avg_price = float(price)  # flipped: remainder opened at this price
        return realized

    def unrealized(self, mark: int | None) -> float:
        if not self.position or mark is None:
            return 0.0
        return (mark - self.avg_price) * self.position * TICK_VALUE

    def snapshot(self, mark: int | None) -> dict:
        u = self.unrealized(mark)
        return {
            "trader": self.trader, "position": self.position,
            "avg_price": to_price(self.avg_price) if self.position else None,
            "realized": round(self.realized, 2), "unrealized": round(u, 2),
            "fees": round(self.fees, 2), "net": round(self.realized + u - self.fees, 2),
        }


@dataclass
class OpenOrder:
    id: int
    trader: int
    side: se.Side
    price: int
    remaining: int


@dataclass
class Exchange:
    book: se.OrderBook = field(default_factory=se.OrderBook)
    accounts: dict = field(default_factory=dict)
    open_orders: dict = field(default_factory=dict)
    trades: deque = field(default_factory=lambda: deque(maxlen=200))
    events: dict = field(default_factory=lambda: defaultdict(list))
    last_price: int | None = None
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1))
    # The market loop and order handlers run on the event loop, but the AI copilot
    # reads state from a worker thread. One re-entrant lock keeps reads consistent.
    lock: threading.RLock = field(default_factory=threading.RLock)

    def submit(self, trader: int, side: se.Side, qty: int, price: int | None = None) -> dict:
        """Market order if price is None, otherwise limit."""
        with self.lock:
            return self._submit_unlocked(trader, side, qty, price)

    def cancel(self, trader: int, oid: int) -> bool:
        with self.lock:
            return self._cancel_unlocked(trader, oid)

    def snapshot(self, levels: int = 10) -> dict:
        with self.lock:
            return self._snapshot_unlocked(levels)

    def account(self, trader: int) -> Account:
        return self.accounts.setdefault(trader, Account(trader))

    def _log(self, trader: int, kind: str, **data):
        self.events[trader].append({"t": time.time(), "type": kind, **data})

    def _submit_unlocked(self, trader: int, side: se.Side, qty: int,
               price: int | None = None) -> dict:
        """Market order if price is None, otherwise limit."""
        oid = next(self._ids)
        otype = se.OrderType.Market if price is None else se.OrderType.Limit
        res = self.book.submit(otype, side, oid, price or 0, qty, trader)
        if res.reject != se.RejectReason.None_:
            return {"id": oid, "status": "rejected", "reason": res.reject.name}

        self._log(trader, "order", id=oid, side=side.name, qty=qty,
                  price=to_price(price) if price is not None else None,
                  order_type=otype.name)
        fills = []
        for f in res.fills:
            self._apply_fill(f)
            fills.append({"price": to_price(f.price), "qty": f.qty, "maker": f.maker})
        if res.resting:
            self.open_orders[oid] = OpenOrder(oid, trader, side, price, res.resting)
        status = ("filled" if not res.resting and not res.cancelled
                  else "partially_filled" if fills else "resting" if res.resting else "cancelled")
        return {"id": oid, "status": status, "fills": fills,
                "resting": res.resting, "cancelled": res.cancelled}

    def _apply_fill(self, f):
        maker_side = se.Side.Sell if f.taker_side == se.Side.Buy else se.Side.Buy
        for trader, side, oid in ((f.taker_trader, f.taker_side, f.taker),
                                  (f.maker_trader, maker_side, f.maker)):
            pnl = self.account(trader).apply_fill(side, f.price, f.qty)
            self._log(trader, "fill", id=oid, side=side.name, qty=f.qty,
                      price=to_price(f.price), realized=round(pnl, 2),
                      position=self.account(trader).position)
        maker = self.open_orders.get(f.maker)
        if maker:
            maker.remaining -= f.qty
            if maker.remaining <= 0:
                del self.open_orders[f.maker]
        self.last_price = f.price
        self.trades.append({"t": time.time(), "price": to_price(f.price), "qty": f.qty,
                            "aggressor": f.taker_side.name})

    def _cancel_unlocked(self, trader: int, oid: int) -> bool:
        o = self.open_orders.get(oid)
        if not o or o.trader != trader:
            return False
        if self.book.cancel(oid) == se.RejectReason.None_:
            del self.open_orders[oid]
            self._log(trader, "cancel", id=oid)
            return True
        return False

    def mark(self) -> int | None:
        bid, ask = self.book.best_bid(), self.book.best_ask()
        if bid is not None and ask is not None:
            return (bid + ask) // 2
        return self.last_price

    def _snapshot_unlocked(self, levels: int = 10) -> dict:
        lv = lambda side: [{"price": to_price(l.price), "qty": l.qty, "orders": l.orders}
                           for l in self.book.depth(side, levels)]
        bid, ask = self.book.best_bid(), self.book.best_ask()
        return {
            "t": time.time(), "symbol": "ES",
            "bids": lv(se.Side.Buy), "asks": lv(se.Side.Sell),
            "best_bid": to_price(bid) if bid is not None else None,
            "best_ask": to_price(ask) if ask is not None else None,
            "last": to_price(self.last_price) if self.last_price is not None else None,
            "trades": list(self.trades)[-20:],
        }

    def orders_for(self, trader: int) -> list[dict]:
        return [{"id": o.id, "side": o.side.name, "price": to_price(o.price),
                 "remaining": o.remaining}
                for o in self.open_orders.values() if o.trader == trader]
