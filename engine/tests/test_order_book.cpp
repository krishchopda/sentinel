// Self-contained tests (no framework needed): each CHECK prints the failing line.
#include "order_book.hpp"
#include "reference_book.hpp"
#include "flat_index.hpp"

#include <unordered_map>

#include <cstdio>
#include <random>

using namespace sentinel;

static int failures = 0, checks = 0;
#define CHECK(cond) do { ++checks; if (!(cond)) { ++failures; \
    std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond); } } while (0)

static void test_rests_without_cross() {
    OrderBook b;
    auto r1 = b.submit(OrderType::Limit, Side::Buy, 1, 100, 5);
    auto r2 = b.submit(OrderType::Limit, Side::Sell, 2, 101, 5);
    CHECK(r1.fills.empty() && r1.resting == 5);
    CHECK(r2.fills.empty() && r2.resting == 5);
    CHECK(b.best_bid() == 100 && b.best_ask() == 101);
}

static void test_price_priority() {
    // A buy at 105 must hit the CHEAPEST ask first (101), then 102.
    OrderBook b;
    b.submit(OrderType::Limit, Side::Sell, 1, 102, 3);
    b.submit(OrderType::Limit, Side::Sell, 2, 101, 3);
    auto r = b.submit(OrderType::Limit, Side::Buy, 3, 105, 4);
    CHECK(r.fills.size() == 2);
    CHECK(r.fills[0].maker == 2 && r.fills[0].price == 101 && r.fills[0].qty == 3);
    CHECK(r.fills[1].maker == 1 && r.fills[1].price == 102 && r.fills[1].qty == 1);
    CHECK(b.best_ask() == 102);
}

static void test_time_priority() {
    // Same price: the older order (id 1) fills before the newer one (id 2).
    OrderBook b;
    b.submit(OrderType::Limit, Side::Buy, 1, 100, 2);
    b.submit(OrderType::Limit, Side::Buy, 2, 100, 2);
    auto r = b.submit(OrderType::Limit, Side::Sell, 3, 100, 3);
    CHECK(r.fills.size() == 2);
    CHECK(r.fills[0].maker == 1 && r.fills[0].qty == 2);
    CHECK(r.fills[1].maker == 2 && r.fills[1].qty == 1);
    auto d = b.depth(Side::Buy, 1);
    CHECK(d.size() == 1 && d[0].qty == 1 && d[0].orders == 1);
}

static void test_trades_at_maker_price() {
    // Aggressive buy at 110 against a resting 100 trades at 100 (price improvement).
    OrderBook b;
    b.submit(OrderType::Limit, Side::Sell, 1, 100, 1);
    auto r = b.submit(OrderType::Limit, Side::Buy, 2, 110, 1);
    CHECK(r.fills.size() == 1 && r.fills[0].price == 100);
}

static void test_partial_fill_rests_remainder() {
    OrderBook b;
    b.submit(OrderType::Limit, Side::Sell, 1, 100, 2);
    auto r = b.submit(OrderType::Limit, Side::Buy, 2, 100, 5);
    CHECK(r.fills.size() == 1 && r.resting == 3);
    CHECK(b.best_bid() == 100 && !b.best_ask().has_value());
}

static void test_market_order_never_rests() {
    OrderBook b;
    b.submit(OrderType::Limit, Side::Sell, 1, 100, 2);
    auto r = b.submit(OrderType::Market, Side::Buy, 2, 0, 5);
    CHECK(r.fills.size() == 1 && r.fills[0].qty == 2);
    CHECK(r.resting == 0 && r.cancelled == 3);
    CHECK(b.order_count() == 0);
}

static void test_cancel_and_reduce() {
    OrderBook b;
    b.submit(OrderType::Limit, Side::Buy, 1, 100, 2);
    b.submit(OrderType::Limit, Side::Buy, 2, 100, 2);
    CHECK(b.reduce(1, 1) == RejectReason::None);          // keeps queue position
    CHECK(b.reduce(1, 5) == RejectReason::BadQty);        // can't increase in place
    CHECK(b.cancel(2) == RejectReason::None);
    CHECK(b.cancel(2) == RejectReason::UnknownId);
    auto r = b.submit(OrderType::Limit, Side::Sell, 3, 100, 5);
    CHECK(r.fills.size() == 1 && r.fills[0].maker == 1 && r.fills[0].qty == 1);
    CHECK(b.order_count() == 1);                          // id 3 rests with 4
}

static void test_rejects() {
    OrderBook b;
    CHECK(b.submit(OrderType::Limit, Side::Buy, 1, 100, 0).reject == RejectReason::BadQty);
    CHECK(b.submit(OrderType::Limit, Side::Buy, 1, 0, 1).reject == RejectReason::BadPrice);
    b.submit(OrderType::Limit, Side::Buy, 1, 100, 1);
    CHECK(b.submit(OrderType::Limit, Side::Buy, 1, 100, 1).reject == RejectReason::DuplicateId);
}

// Randomized check: quantity is conserved and the book never stays crossed.
static void test_invariants_random() {
    OrderBook b;
    std::mt19937_64 rng(42);
    Qty submitted = 0, filled = 0, market_cancelled = 0, user_cancelled = 0;
    std::vector<OrderId> live;
    for (OrderId id = 1; id <= 20000; ++id) {
        if (!live.empty() && rng() % 5 == 0) {
            auto pick = rng() % live.size();
            OrderId victim = live[pick];
            live[pick] = live.back(); live.pop_back();
            auto bid = b.depth(Side::Buy, 1000), ask = b.depth(Side::Sell, 1000);
            Qty before = 0; for (auto& l : bid) before += l.qty; for (auto& l : ask) before += l.qty;
            if (b.cancel(victim) == RejectReason::None) {
                bid = b.depth(Side::Buy, 1000); ask = b.depth(Side::Sell, 1000);
                Qty after = 0; for (auto& l : bid) after += l.qty; for (auto& l : ask) after += l.qty;
                user_cancelled += before - after;
            }
        }
        Side side = rng() % 2 ? Side::Buy : Side::Sell;
        Qty qty = 1 + rng() % 10;
        bool market = rng() % 10 == 0;
        Price px = 1000 + static_cast<Price>(rng() % 21) - 10;
        auto r = b.submit(market ? OrderType::Market : OrderType::Limit, side, id, px, qty);
        submitted += qty;
        for (auto& f : r.fills) filled += f.qty;
        market_cancelled += r.cancelled;
        if (r.resting) live.push_back(id);
        if (b.best_bid() && b.best_ask()) CHECK(*b.best_bid() < *b.best_ask());
    }
    Qty on_book = 0;
    for (auto& l : b.depth(Side::Buy, 1000)) on_book += l.qty;
    for (auto& l : b.depth(Side::Sell, 1000)) on_book += l.qty;
    // Every lot submitted is either traded (counted on both sides), resting,
    // or cancelled.
    CHECK(submitted == 2 * filled + on_book + market_cancelled + user_cancelled);
}

// Differential test: the fast engine must produce EXACTLY the same fills,
// rejects and book state as the simple reference engine on a long random
// stream of limits, markets, cancels and reduces.
static void test_matches_reference() {
    OrderBook fast;
    ReferenceOrderBook ref;
    std::mt19937_64 rng(2026);
    std::vector<OrderId> live;
    for (OrderId id = 1; id <= 200000; ++id) {
        const auto r = rng() % 100;
        if (r < 20 && !live.empty()) {
            auto pick = rng() % live.size();
            OrderId v = live[pick];
            if (r < 5) {
                Qty q = static_cast<Qty>(rng() % 4);
                CHECK(fast.reduce(v, q) == ref.reduce(v, q));
            } else {
                CHECK(fast.cancel(v) == ref.cancel(v));
                live[pick] = live.back(); live.pop_back();
            }
            continue;
        }
        Side side = rng() % 2 ? Side::Buy : Side::Sell;
        OrderType t = r >= 92 ? OrderType::Market : OrderType::Limit;
        Price px = 20000 + static_cast<Price>(rng() % 41) - 20;
        Qty qty = 1 + static_cast<Qty>(rng() % 8);
        auto a = fast.submit(t, side, id, px, qty, id % 7);
        auto b = ref.submit(t, side, id, px, qty, id % 7);
        bool same = a.reject == b.reject && a.resting == b.resting &&
                    a.cancelled == b.cancelled && a.fills.size() == b.fills.size();
        for (std::size_t i = 0; same && i < a.fills.size(); ++i)
            same = a.fills[i].maker == b.fills[i].maker && a.fills[i].price == b.fills[i].price &&
                   a.fills[i].qty == b.fills[i].qty && a.fills[i].maker_trader == b.fills[i].maker_trader;
        if (!same) { CHECK(same); return; }
        if (a.resting) live.push_back(id);
        if (id % 1000 == 0) {
            CHECK(fast.best_bid() == ref.best_bid() && fast.best_ask() == ref.best_ask());
            auto fd = fast.depth(Side::Buy, 50), rd = ref.depth(Side::Buy, 50);
            bool d = fd.size() == rd.size();
            for (std::size_t i = 0; d && i < fd.size(); ++i)
                d = fd[i].price == rd[i].price && fd[i].qty == rd[i].qty && fd[i].orders == rd[i].orders;
            CHECK(d);
            CHECK(fast.order_count() == ref.order_count());
        }
    }
}

static void test_price_band() {
    OrderBook b(1000);
    CHECK(b.submit(OrderType::Limit, Side::Buy, 1, 1000, 1).reject == RejectReason::BadPrice);
    CHECK(b.submit(OrderType::Limit, Side::Buy, 2, 999, 1).reject == RejectReason::None);
    CHECK(b.submit(OrderType::Limit, Side::Sell, 3, 1, 1).reject == RejectReason::None);  // crosses
    CHECK(b.order_count() == 0);
}

static void test_flat_index_matches_std() {
    FlatIndex fi(8);                         // tiny start: forces many grows
    std::unordered_map<std::uint64_t, std::uint32_t> m;
    std::mt19937_64 rng(99);
    for (int i = 0; i < 300000; ++i) {
        std::uint64_t k = rng() % 5000;      // small key space: lots of collisions and deletes
        if (rng() % 3 == 0) {
            CHECK(fi.erase(k) == (m.erase(k) == 1));
        } else if (!m.count(k)) {
            auto v = static_cast<std::uint32_t>(rng());
            fi.insert(k, v); m[k] = v;
        }
        if (i % 997 == 0) {
            bool ok = fi.size() == m.size();
            for (std::uint64_t q = 0; ok && q < 5000; q += 7) {
                auto* f = fi.find(q);
                auto it = m.find(q);
                ok = (f == nullptr) == (it == m.end()) && (!f || *f == it->second);
            }
            CHECK(ok);
        }
    }
}

static void test_submit_into_reuses_buffer() {
    OrderBook b;
    SubmitResult r;
    b.submit_into(r, OrderType::Limit, Side::Sell, 1, 100, 2);
    b.submit_into(r, OrderType::Limit, Side::Sell, 2, 101, 2);
    b.submit_into(r, OrderType::Market, Side::Buy, 3, 0, 3);
    CHECK(r.fills.size() == 2 && r.cancelled == 0 && r.resting == 0);
    const auto* data = r.fills.data();
    b.submit_into(r, OrderType::Market, Side::Buy, 4, 0, 1);    // fills id 2's last lot
    CHECK(r.fills.size() == 1 && r.fills[0].maker == 2);
    CHECK(r.fills.data() == data);                                // same allocation reused
    b.submit_into(r, OrderType::Limit, Side::Buy, 4, 100, 1);    // duplicate id 4? no: 4 never rested
    CHECK(r.reject == RejectReason::None && r.resting == 1);
    b.submit_into(r, OrderType::Limit, Side::Buy, 4, 100, 1);
    CHECK(r.reject == RejectReason::DuplicateId && r.fills.empty());
}

int main() {
    test_rests_without_cross();
    test_price_priority();
    test_time_priority();
    test_trades_at_maker_price();
    test_partial_fill_rests_remainder();
    test_market_order_never_rests();
    test_cancel_and_reduce();
    test_rejects();
    test_invariants_random();
    test_matches_reference();
    test_price_band();
    test_flat_index_matches_std();
    test_submit_into_reuses_buffer();
    std::printf("%d/%d checks passed\n", checks - failures, checks);
    return failures ? 1 : 0;
}
