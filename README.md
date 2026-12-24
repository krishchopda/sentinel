# Sentinel

**An AI risk copilot for futures traders, running on its own exchange.**

Retail futures traders often blow up their accounts through emotional trading: sizing up after losses, trading faster, abandoning their rules. Trading platforms have the data to see it happening in real time but usually act only afterwards. Sentinel watches every order as it happens and steps in before the damage is done.

## Architecture

| Layer | Tech | Status |
|---|---|---|
| **Matching engine**: limit order book, price-time priority | C++20 | ✅ Built and tested |
| **Market simulator + gateway**: liquidity bots, accounts, REST + WebSocket | Python (FastAPI) on the C++ engine via pybind11 | ✅ Built and tested |
| **Tilt and risk engine**: real-time behavior rules, opt-in cooldowns | Python (Scala port planned) | ✅ Built and tested |
| **AI copilot**: grounded tool-use agent, proactive tilt nudges | Claude API (Anthropic SDK) | ✅ Built and tested |
| **Mobile trading app**: live book, orders, P&L, risk meter, copilot chat | React Native (Expo SDK 58), TypeScript | ✅ Built, type-checked, browser-tested |

## Matching engine (`engine/`)

**How it works**
- Prices are **integer ticks**, never floating point (ES 5000.25 is stored as 20001), so no rounding errors.
- Best price fills first; at the same price, the **oldest order fills first** (price-time priority).
- Trades execute at the **resting order's price**, so aggressive orders get price improvement, as on a real exchange.
- **Market orders never rest**: unfilled quantity is cancelled and reported.
- **Reduce keeps queue priority**; increasing size requires cancel and replace (standard exchange behavior).

**Why it's fast**

| Technique | Replaces | Effect |
|---|---|---|
| Flat array of price levels, indexed by tick | `std::map` (a tree) | Finding a level is one array index |
| Preallocated order pool with a free list, linked by 32-bit indices | `std::list` (one heap allocation per order) | No allocation per order; orders sit close together in memory |
| Bitmap of non-empty levels + cached best bid/ask | Tree walk | Next-best price found 64 levels per CPU instruction |
| Open-addressing hash table with backward-shift deletion (`flat_index.hpp`) | `std::unordered_map` | One contiguous array, no allocation per insert, no tombstones |
| `submit_into()` reuses a caller-owned fill buffer | A new `std::vector` per order | Zero allocations on the hot path |

The original `std::map` + `std::list` engine is kept as `ReferenceOrderBook`, a simple, obviously-correct version. A **differential test** runs 200,000 random limits, markets, cancels and reduces through both engines and requires **identical fills, rejects and book depth**.

**Testing:** 161,352 checks pass, including the differential test, a randomized conservation test (every lot is traded, resting or cancelled, and the book is never crossed), and a test of the hash table against `std::unordered_map` with 300,000 random inserts and deletes. All of it also passes under **AddressSanitizer and UndefinedBehaviorSanitizer**.

**Benchmark** (2,000,000-operation stream: 70% limit, 10% market, 20% cancel; throughput = median of 7 runs; latency from a separate timed run; shared 2-core cloud VM)

| Engine | Throughput | p50 | p99 | p99.9 |
|---|---|---|---|---|
| Reference (`map` + `list`) | ~5.6 M ops/sec | ~175 ns | ~1.1 µs | ~2.0 µs |
| **Production (array + pool)** | **~12.5 M ops/sec** | **~125 ns** | **~0.7 µs** | **~1.1 µs** |

About **2.2x faster** with identical results. Numbers vary roughly ±10% between runs on a shared machine; latency includes timer overhead.

**What I measured along the way:** swapping in the custom hash table alone gave only ~5–9%, less than expected. The bigger wins were the flat price array and removing per-order allocation, which shows profiling beats guessing.

**Build and run**

```bash
cd engine
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
./build/test_order_book
./build/bench
```


## Market simulator and gateway (`gateway/`)

The C++ engine is compiled into a Python module with **pybind11**, so the gateway calls the real matching engine directly, with no reimplementation.

**What runs**
- **Fair value** follows a random walk with occasional jumps, so the market has calm and volatile periods.
- **Two market makers** quote 5 levels on each side, re-quote every step, and lean their prices against their inventory.
- **Two noise traders** send random market and limit orders, which creates real trades.
- **Accounts** track position, weighted-average entry, realized and unrealized P&L, and fees, for both sides of every trade.
- **Every order, fill and cancel is logged per trader.** This event stream is what the tilt engine and AI copilot will read.

**API**

| Endpoint | Purpose |
|---|---|
| `GET /book` | Book snapshot (10 levels, last trade, recent trades) |
| `POST /orders` | `{"trader":1,"side":"Buy","qty":1,"price":5000.25}`; omit `price` for a market order |
| `DELETE /orders/{id}?trader=1` | Cancel (only your own orders) |
| `GET /accounts/{trader}` | Position and P&L |
| `GET /events/{trader}` | Order and fill history |
| `WS /ws/market` | Live book stream, every 250 ms |

Validation rejects prices off the 0.25 tick grid, zero or oversized quantities, and attempts to trade as a bot.

**Testing:** 11 tests cover hand-checked P&L math (round trips, averaging in, flipping long to short), both sides of every trade being booked, a 500-step simulation that must never cross the book and must stay **zero-sum across all accounts**, and the REST and WebSocket API.

**Run it**

```bash
pip install pybind11 fastapi "uvicorn[standard]" httpx pytest
./build_engine.sh
cd gateway
python -m pytest -q
uvicorn server:app --port 8000      # then open http://localhost:8000/docs
```

## Tilt engine (`gateway/tilt.py`)

Reads each trader's own event stream and scores their behavior after every order. Every alert carries its **evidence**, so the AI copilot can explain it instead of guessing.

| Rule | Triggers when | Points |
|---|---|---|
| Daily loss limit | Realized loss today reaches the trader's limit | 100 |
| Daily loss warning | 80% of the limit used | 30 |
| Size escalation | Order is ≥2× the trader's usual size, within 10 min of a loss | 35 |
| Revenge entry | New order within 30 s of a losing trade | 25 |
| Loss streak | 3+ losing trades in a row | 25 |
| Overtrading | 10+ orders in 5 minutes | 20 |

Score 0–19 is **calm**, 20–59 **caution**, 60+ **tilt**. Thresholds are per-trader settings.

**Opt-in cooldown.** A trader can choose to have new orders blocked for a set time when they hit tilt (HTTP 423). **Orders that only reduce the position are always allowed**, so a cooldown can never trap someone in a losing trade. This rule came from a live test where the first version did exactly that.

**Live run** (daily limit $150, cooldown on). A trader buys and sells at market, then starts sizing up:

```
-> normal: buy 1, then sell 1          level=calm
-> normal: buy 1, then sell 1          level=caution  New order 0s after a $25.00 loss.
-> normal: buy 1, then sell 1          level=caution  3 losing trades in a row.
-> sizing up: buy 2, then sell 2       level=tilt     score=85
     3 losing trades in a row. | New order 0s after a $25.00 loss. |
     Order size 2 is 2.0x your usual 1, placed after a loss.
     BLOCKED: You turned on cooldowns. Take a breather. (300s left)
```

**API:** `GET /risk/{trader}`, `PUT /risk/{trader}/settings`, `WS /ws/alerts/{trader}` (pushes a report when the level changes). Every order response also includes the trader's current risk report.

**Testing:** 9 scripted-session tests (a disciplined trader stays calm, waiting 2 minutes after a loss is not revenge, yesterday's losses don't count, a multi-fill order is one trade, cooldowns are opt-in) plus API tests for alerts, cooldown blocking and closing-allowed. **23 tests total pass.**

## AI copilot (`gateway/copilot.py`)

A Claude agent that answers questions about **your** trading, using tools that read live exchange state. Ask *"why am I on tilt?"*, *"what went wrong in my last 3 trades?"* or *"how wide is the spread right now?"*

**Tools (all read-only)**

| Tool | Returns |
|---|---|
| `get_account` | Position, average entry, realized and unrealized P&L, fees |
| `get_risk_report` | Tilt level, score, each triggered rule with evidence, the trader's settings |
| `get_closed_trades` | Recent trades with P&L, size and time between trades |
| `get_recent_activity` | Raw orders, fills and cancels |
| `get_market` | Live book, spread, last price, recent trades |

**Design decisions**
- **It can't trade.** No tool places or cancels orders, and a test asserts that. An AI next to money should observe and explain, not act.
- **Grounded, not guessing.** The system prompt requires a tool call before any number is stated, and every tool returns real exchange state.
- **Bounded loop.** At most 6 model turns per question, so a confused model can't spin or run up cost.
- **Failures are contained.** A bad tool call goes back to the model as an `is_error` result; if the AI is down, trading continues unaffected.
- **Costs are visible.** Every answer reports input and output tokens.
- **Proactive.** When a trader newly hits **tilt**, the copilot writes a 2-sentence nudge and pushes it over `/ws/alerts/{trader}`.
- **No financial advice.** It suggests process steps (pause, reduce size, use a cooldown), never buy/sell calls or price predictions.

**Thread safety:** the copilot runs in a worker thread while the market loop keeps trading, so every exchange read and write holds one `Exchange.lock`, and tools return a deep copy of the data. I found this race while reviewing the design, not from a crash.

**Testing:** 8 tests (including a concurrency smoke test) use a scripted fake Claude client (no key or network): tools really run and their real numbers flow back, parallel tool calls, unknown-tool errors, the turn limit, short follow-up history, and the API returning 503 without a key. **32 tests total pass.**

**Run it**

```bash
export ANTHROPIC_API_KEY=sk-ant-...
cd gateway
uvicorn server:app --port 8000
python chat.py --trader 1          # in a second terminal
```

## Mobile app (`mobile/`)

Trade, Risk, Copilot and Settings screens on top of the live gateway. See [`mobile/README.md`](mobile/README.md) for screenshots and setup.
