"""Simulated market participants.

- MarketMaker: quotes several price levels on both sides around a fair value,
  cancelling and re-quoting each step (this is what keeps the book liquid).
- NoiseTrader: sends random small market and limit orders (this creates trades).
- FairValue: a random walk with occasional jumps, so the market has volatility
  regimes the AI copilot can talk about.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

import sentinel_engine as se

from exchange import Exchange


@dataclass
class FairValue:
    ticks: int = 20000          # 5000.00
    vol: float = 1.2            # std dev of a step, in ticks
    jump_prob: float = 0.01
    rng: random.Random = field(default_factory=lambda: random.Random(11))

    def step(self) -> int:
        move = self.rng.gauss(0, self.vol)
        if self.rng.random() < self.jump_prob:
            move += self.rng.choice([-1, 1]) * self.rng.randint(8, 20)
        self.ticks = max(100, self.ticks + round(move))
        return self.ticks


@dataclass
class MarketMaker:
    trader: int
    levels: int = 5
    size: int = 5
    half_spread: int = 1
    rng: random.Random = field(default_factory=lambda: random.Random(3))
    live: list = field(default_factory=list)

    def step(self, ex: Exchange, fair: int):
        for oid in self.live:
            ex.cancel(self.trader, oid)
        self.live.clear()
        # Lean quotes against inventory so the maker doesn't build a huge position.
        skew = -ex.account(self.trader).position // 10
        for i in range(self.levels):
            for side, px in ((se.Side.Buy, fair - self.half_spread - i + skew),
                             (se.Side.Sell, fair + self.half_spread + i + skew)):
                r = ex.submit(self.trader, side, self.size + self.rng.randint(0, 5), px)
                if r.get("resting"):
                    self.live.append(r["id"])


@dataclass
class NoiseTrader:
    trader: int
    rate: float = 0.6
    rng: random.Random = field(default_factory=lambda: random.Random(5))

    def step(self, ex: Exchange, fair: int):
        if self.rng.random() > self.rate:
            return
        side = self.rng.choice([se.Side.Buy, se.Side.Sell])
        qty = self.rng.randint(1, 4)
        if self.rng.random() < 0.5:
            ex.submit(self.trader, side, qty)  # market order
        else:
            offset = self.rng.randint(-2, 2)
            ex.submit(self.trader, side, qty, fair + offset)


@dataclass
class Simulation:
    ex: Exchange = field(default_factory=Exchange)
    fair: FairValue = field(default_factory=FairValue)
    makers: list = field(default_factory=lambda: [MarketMaker(1001), MarketMaker(1002, half_spread=2)])
    noise: list = field(default_factory=lambda: [NoiseTrader(2001), NoiseTrader(2002, rng=random.Random(9))])

    def step(self):
        with self.ex.lock:
            self._step()

    def _step(self):
        fair = self.fair.step()
        for m in self.makers:
            m.step(self.ex, fair)
        for n in self.noise:
            n.step(self.ex, fair)
