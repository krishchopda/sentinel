// REFERENCE implementation (std::map + std::list). Kept to verify the fast engine
// produces identical results. See order_book.hpp for the production engine.
//
// Prices are integer ticks (no floating point), so ES at 5000.25 with a
// 0.25 tick size is stored as 20001. Each side keeps price levels in a
// sorted map; each level is a FIFO queue, so at the same price the oldest
// order fills first. An id -> iterator index makes cancels O(1) after the
// lookup instead of scanning the queue.
#pragma once

#include <cstdint>
#include <functional>
#include <list>
#include <map>
#include <optional>
#include <unordered_map>
#include <vector>

#include "types.hpp"

namespace sentinel {

class ReferenceOrderBook {
public:
    SubmitResult submit(OrderType type, Side side, OrderId id, Price price, Qty qty,
                        std::uint64_t trader = 0);
    RejectReason cancel(OrderId id);
    // Reduce a resting order's size, keeping its queue position (standard exchange behaviour).
    RejectReason reduce(OrderId id, Qty new_qty);

    std::optional<Price> best_bid() const;
    std::optional<Price> best_ask() const;
    std::vector<Level> depth(Side side, std::size_t levels) const;
    std::size_t order_count() const { return index_.size(); }

private:
    using Queue = std::list<Order>;
    struct Loc { Side side; Price price; Queue::iterator it; };

    // Bids: highest price first. Asks: lowest price first.
    std::map<Price, Queue, std::greater<Price>> bids_;
    std::map<Price, Queue, std::less<Price>> asks_;
    std::unordered_map<OrderId, Loc> index_;

    template <typename Book>
    void match(Book& book, Order& taker, bool is_market, SubmitResult& out);
    void rest(const Order& o);
};

}  // namespace sentinel
