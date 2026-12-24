#include "reference_book.hpp"

namespace sentinel {

template <typename Book>
void ReferenceOrderBook::match(Book& book, Order& taker, bool is_market, SubmitResult& out) {
    while (taker.qty > 0 && !book.empty()) {
        auto level = book.begin();  // best opposite price
        const Price px = level->first;
        const bool crosses = is_market ||
            (taker.side == Side::Buy ? taker.price >= px : taker.price <= px);
        if (!crosses) break;

        Queue& q = level->second;
        while (taker.qty > 0 && !q.empty()) {
            Order& maker = q.front();  // oldest order at this price
            const Qty traded = std::min(taker.qty, maker.qty);
            out.fills.push_back({taker.id, maker.id, taker.trader, maker.trader,
                                 taker.side, px, traded});
            taker.qty -= traded;
            maker.qty -= traded;
            if (maker.qty == 0) {
                index_.erase(maker.id);
                q.pop_front();
            }
        }
        if (q.empty()) book.erase(level);
    }
}

void ReferenceOrderBook::rest(const Order& o) {
    if (o.side == Side::Buy) {
        auto& q = bids_[o.price];
        q.push_back(o);
        index_[o.id] = {o.side, o.price, std::prev(q.end())};
    } else {
        auto& q = asks_[o.price];
        q.push_back(o);
        index_[o.id] = {o.side, o.price, std::prev(q.end())};
    }
}

SubmitResult ReferenceOrderBook::submit(OrderType type, Side side, OrderId id, Price price, Qty qty,
                               std::uint64_t trader) {
    SubmitResult out;
    if (qty <= 0) { out.reject = RejectReason::BadQty; return out; }
    if (type == OrderType::Limit && price <= 0) { out.reject = RejectReason::BadPrice; return out; }
    if (index_.count(id)) { out.reject = RejectReason::DuplicateId; return out; }

    Order taker{id, side, price, qty, trader};
    const bool is_market = type == OrderType::Market;
    if (side == Side::Buy) match(asks_, taker, is_market, out);
    else match(bids_, taker, is_market, out);

    if (taker.qty > 0) {
        if (is_market) out.cancelled = taker.qty;   // market orders never rest
        else { rest(taker); out.resting = taker.qty; }
    }
    return out;
}

RejectReason ReferenceOrderBook::cancel(OrderId id) {
    auto found = index_.find(id);
    if (found == index_.end()) return RejectReason::UnknownId;
    const Loc loc = found->second;
    index_.erase(found);
    if (loc.side == Side::Buy) {
        auto lvl = bids_.find(loc.price);
        lvl->second.erase(loc.it);
        if (lvl->second.empty()) bids_.erase(lvl);
    } else {
        auto lvl = asks_.find(loc.price);
        lvl->second.erase(loc.it);
        if (lvl->second.empty()) asks_.erase(lvl);
    }
    return RejectReason::None;
}

RejectReason ReferenceOrderBook::reduce(OrderId id, Qty new_qty) {
    auto found = index_.find(id);
    if (found == index_.end()) return RejectReason::UnknownId;
    if (new_qty <= 0) return cancel(id);
    Order& o = *found->second.it;
    if (new_qty >= o.qty) return RejectReason::BadQty;  // increases must cancel/replace
    o.qty = new_qty;
    return RejectReason::None;
}

std::optional<Price> ReferenceOrderBook::best_bid() const {
    if (bids_.empty()) return std::nullopt;
    return bids_.begin()->first;
}

std::optional<Price> ReferenceOrderBook::best_ask() const {
    if (asks_.empty()) return std::nullopt;
    return asks_.begin()->first;
}

std::vector<Level> ReferenceOrderBook::depth(Side side, std::size_t levels) const {
    std::vector<Level> out;
    auto collect = [&](const auto& book) {
        for (const auto& [px, q] : book) {
            if (out.size() == levels) break;
            Qty total = 0;
            for (const auto& o : q) total += o.qty;
            out.push_back({px, total, q.size()});
        }
    };
    if (side == Side::Buy) collect(bids_); else collect(asks_);
    return out;
}

}  // namespace sentinel
