// Production limit order book: price-time priority, built for speed.
//
// Why it's fast (compared with the std::map + std::list reference engine):
//  1. Price levels live in a FLAT ARRAY indexed by price in ticks, so finding a
//     level is one array index, not a tree walk. Futures prices sit in a narrow
//     band of ticks, so a fixed band is practical.
//  2. Orders live in a preallocated POOL with a free list, linked into their
//     level's FIFO queue by 32-bit indices (an intrusive doubly linked list).
//     No heap allocation per order, and nodes are contiguous in memory.
//  3. A BITMAP marks non-empty levels; when the best level empties, the next
//     best is found by scanning 64 levels per instruction (count-zero builtins).
//  4. Best bid / best ask are cached, so reading the top of book is O(1).
//  5. The id -> order lookup is an open-addressing hash table (flat_index.hpp):
//     one contiguous array, no allocation per insert, no tombstones.
//
// Same public API and identical results as ReferenceOrderBook; a randomized
// differential test checks that every fill matches.
#pragma once

#include <cstdint>
#include <optional>
#include <vector>

#include "flat_index.hpp"
#include "types.hpp"

namespace sentinel {

class OrderBook {
public:
    // Valid limit prices are 1 .. max_price_ticks - 1.
    explicit OrderBook(Price max_price_ticks = 1 << 18, std::size_t expected_orders = 1 << 16);

    SubmitResult submit(OrderType type, Side side, OrderId id, Price price, Qty qty,
                        std::uint64_t trader = 0);
    // Hot-path variant: writes fills into a caller-owned buffer (cleared first)
    // so a busy gateway reuses one allocation instead of one per order.
    // `out.fills` must be that buffer; the other fields are reset.
    void submit_into(SubmitResult& out, OrderType type, Side side, OrderId id, Price price,
                     Qty qty, std::uint64_t trader = 0);
    RejectReason cancel(OrderId id);
    // Reduce a resting order's size, keeping its queue position (standard exchange behaviour).
    RejectReason reduce(OrderId id, Qty new_qty);

    std::optional<Price> best_bid() const;
    std::optional<Price> best_ask() const;
    std::vector<Level> depth(Side side, std::size_t levels) const;
    std::size_t order_count() const { return index_.size(); }

private:
    static constexpr std::uint32_t NIL = 0xFFFFFFFFu;

    struct Node {                 // one resting order
        OrderId id;
        std::uint64_t trader;
        Qty qty;
        std::int32_t price;
        std::uint32_t prev, next; // neighbours in the level's FIFO queue
        Side side;
    };
    struct PriceLevel {
        std::uint32_t head = NIL, tail = NIL;
        Qty total = 0;
        std::uint32_t count = 0;
    };

    Price max_price_;
    std::vector<PriceLevel> levels_[2];        // [Buy], [Sell], indexed by price
    std::vector<std::uint64_t> bits_[2];       // 1 bit per non-empty level
    Price best_[2];                            // cached best bid / best ask, -1 if none
    std::vector<Node> pool_;
    std::vector<std::uint32_t> free_;
    FlatIndex index_;

    static int s(Side side) { return side == Side::Buy ? 0 : 1; }
    std::uint32_t alloc(const Node& n);
    void push_back(int side, Price px, std::uint32_t idx);
    void unlink(int side, Price px, std::uint32_t idx);
    void level_emptied(int side, Price px);
    Price next_up(int side, Price from) const;     // lowest non-empty >= from, or -1
    Price next_down(int side, Price from) const;   // highest non-empty <= from, or -1
};

}  // namespace sentinel
