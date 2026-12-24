// Types shared by the production engine and the reference engine.
#pragma once

#include <cstdint>
#include <vector>

namespace sentinel {

using OrderId = std::uint64_t;
using Price = std::int64_t;     // in ticks (ES 5000.25 with a 0.25 tick = 20001)
using Qty = std::int64_t;

enum class Side : std::uint8_t { Buy, Sell };
enum class OrderType : std::uint8_t { Limit, Market };

struct Order {
    OrderId id;
    Side side;
    Price price;   // ignored for market orders
    Qty qty;       // remaining quantity
    std::uint64_t trader;
};

struct Fill {
    OrderId taker;
    OrderId maker;
    std::uint64_t taker_trader;
    std::uint64_t maker_trader;
    Side taker_side;
    Price price;   // always the resting (maker) order's price
    Qty qty;
};

enum class RejectReason : std::uint8_t { None, DuplicateId, BadQty, BadPrice, UnknownId };

struct SubmitResult {
    RejectReason reject = RejectReason::None;
    std::vector<Fill> fills;
    Qty resting = 0;    // quantity left on the book
    Qty cancelled = 0;  // unfilled market-order quantity (no liquidity)
};

struct Level {
    Price price;
    Qty qty;
    std::size_t orders;
};

}  // namespace sentinel
