#include "order_book.hpp"

#include <algorithm>

namespace sentinel {

OrderBook::OrderBook(Price max_price_ticks, std::size_t expected_orders)
    : max_price_(max_price_ticks), best_{-1, -1} {
    for (int side = 0; side < 2; ++side) {
        levels_[side].assign(static_cast<std::size_t>(max_price_), PriceLevel{});
        bits_[side].assign(static_cast<std::size_t>((max_price_ + 63) / 64), 0);
    }
    pool_.reserve(expected_orders);
    free_.reserve(expected_orders);
    index_ = FlatIndex(expected_orders);
}

// ---------- bitmap search ----------

Price OrderBook::next_up(int side, Price from) const {
    if (from < 0) from = 0;
    if (from >= max_price_) return -1;
    const auto& b = bits_[side];
    std::size_t w = static_cast<std::size_t>(from) >> 6;
    std::uint64_t word = b[w] & (~0ULL << (from & 63));
    while (true) {
        if (word) return static_cast<Price>((w << 6) + __builtin_ctzll(word));
        if (++w == b.size()) return -1;
        word = b[w];
    }
}

Price OrderBook::next_down(int side, Price from) const {
    if (from < 0) return -1;
    if (from >= max_price_) from = max_price_ - 1;
    const auto& b = bits_[side];
    std::size_t w = static_cast<std::size_t>(from) >> 6;
    const int bit = static_cast<int>(from & 63);
    std::uint64_t word = b[w] & (bit == 63 ? ~0ULL : ((1ULL << (bit + 1)) - 1));
    while (true) {
        if (word) return static_cast<Price>((w << 6) + 63 - __builtin_clzll(word));
        if (w == 0) return -1;
        word = b[--w];
    }
}

// ---------- pool and queues ----------

std::uint32_t OrderBook::alloc(const Node& n) {
    if (!free_.empty()) {
        const std::uint32_t i = free_.back();
        free_.pop_back();
        pool_[i] = n;
        return i;
    }
    pool_.push_back(n);
    return static_cast<std::uint32_t>(pool_.size() - 1);
}

void OrderBook::push_back(int side, Price px, std::uint32_t idx) {
    PriceLevel& lv = levels_[side][px];
    Node& n = pool_[idx];
    n.prev = lv.tail;
    n.next = NIL;
    if (lv.tail != NIL) pool_[lv.tail].next = idx; else lv.head = idx;
    lv.tail = idx;
    lv.total += n.qty;
    if (lv.count++ == 0) {
        bits_[side][px >> 6] |= 1ULL << (px & 63);
        if (side == 0 ? (best_[0] < px) : (best_[1] < 0 || px < best_[1])) best_[side] = px;
    }
}

void OrderBook::unlink(int side, Price px, std::uint32_t idx) {
    PriceLevel& lv = levels_[side][px];
    const Node& n = pool_[idx];
    if (n.prev != NIL) pool_[n.prev].next = n.next; else lv.head = n.next;
    if (n.next != NIL) pool_[n.next].prev = n.prev; else lv.tail = n.prev;
    lv.total -= n.qty;
    if (--lv.count == 0) level_emptied(side, px);
    free_.push_back(idx);
}

void OrderBook::level_emptied(int side, Price px) {
    bits_[side][px >> 6] &= ~(1ULL << (px & 63));
    if (best_[side] == px) best_[side] = side == 0 ? next_down(0, px) : next_up(1, px);
}

// ---------- matching ----------

SubmitResult OrderBook::submit(OrderType type, Side side, OrderId id, Price price, Qty qty,
                               std::uint64_t trader) {
    SubmitResult out;
    submit_into(out, type, side, id, price, qty, trader);
    return out;
}

void OrderBook::submit_into(SubmitResult& out, OrderType type, Side side, OrderId id,
                            Price price, Qty qty, std::uint64_t trader) {
    out.reject = RejectReason::None;
    out.fills.clear();
    out.resting = out.cancelled = 0;
    if (qty <= 0) { out.reject = RejectReason::BadQty; return; }
    const bool is_market = type == OrderType::Market;
    if (!is_market && (price <= 0 || price >= max_price_)) {
        out.reject = RejectReason::BadPrice;
        return;
    }
    if (index_.contains(id)) { out.reject = RejectReason::DuplicateId; return; }

    const int me = s(side), opp = 1 - me;
    Qty remaining = qty;

    while (remaining > 0 && best_[opp] >= 0) {
        const Price px = best_[opp];
        if (!is_market && (side == Side::Buy ? price < px : price > px)) break;

        PriceLevel& lv = levels_[opp][px];
        while (remaining > 0 && lv.head != NIL) {
            const std::uint32_t mi = lv.head;     // oldest order at this price
            Node& maker = pool_[mi];
            const Qty traded = std::min(remaining, maker.qty);
            out.fills.push_back({id, maker.id, trader, maker.trader, side, px, traded});
            remaining -= traded;
            maker.qty -= traded;
            lv.total -= traded;
            if (maker.qty == 0) {
                index_.erase(maker.id);
                // pop front (unlink handles totals; qty is already 0)
                unlink(opp, px, mi);
            }
        }
    }

    if (remaining > 0) {
        if (is_market) {
            out.cancelled = remaining;       // market orders never rest
        } else {
            const std::uint32_t idx =
                alloc(Node{id, trader, remaining, static_cast<std::int32_t>(price), NIL, NIL, side});
            push_back(me, price, idx);
            index_.insert(id, idx);
            out.resting = remaining;
        }
    }
}

RejectReason OrderBook::cancel(OrderId id) {
    const std::uint32_t* found = index_.find(id);
    if (!found) return RejectReason::UnknownId;
    const std::uint32_t idx = *found;
    index_.erase(id);
    const Node& n = pool_[idx];
    unlink(s(n.side), n.price, idx);
    return RejectReason::None;
}

RejectReason OrderBook::reduce(OrderId id, Qty new_qty) {
    const std::uint32_t* found = index_.find(id);
    if (!found) return RejectReason::UnknownId;
    if (new_qty <= 0) return cancel(id);
    Node& n = pool_[*found];
    if (new_qty >= n.qty) return RejectReason::BadQty;   // increases must cancel/replace
    levels_[s(n.side)][n.price].total -= n.qty - new_qty;
    n.qty = new_qty;
    return RejectReason::None;
}

// ---------- queries ----------

std::optional<Price> OrderBook::best_bid() const {
    if (best_[0] < 0) return std::nullopt;
    return best_[0];
}

std::optional<Price> OrderBook::best_ask() const {
    if (best_[1] < 0) return std::nullopt;
    return best_[1];
}

std::vector<Level> OrderBook::depth(Side side, std::size_t levels) const {
    std::vector<Level> out;
    const int sd = s(side);
    Price px = best_[sd];
    while (px >= 0 && out.size() < levels) {
        const PriceLevel& lv = levels_[sd][px];
        out.push_back({px, lv.total, lv.count});
        px = sd == 0 ? next_down(0, px - 1) : next_up(1, px + 1);
    }
    return out;
}

}  // namespace sentinel
