// Throughput and latency benchmark on a realistic random order mix:
// ~70% limit orders near the touch, ~10% market orders, ~20% cancels.
// Runs the identical stream through the production engine and the
// reference engine so the speedup is measured, not assumed.
#include "order_book.hpp"
#include "reference_book.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <random>
#include <vector>

using namespace sentinel;
using Clock = std::chrono::steady_clock;

struct Stats { double mops, p50, p99, p999; std::size_t fills; };

// A fixed, pre-generated order stream so every engine and every repeat sees
// identical work and the random generator isn't part of the timing.
struct Op { int kind; Side side; Price px; Qty qty; std::size_t pick; };

static std::vector<Op> make_ops(int N) {
    std::mt19937_64 rng(7);
    std::vector<Op> ops(N);
    for (auto& o : ops) {
        const auto r = rng() % 100;
        o.kind = r < 20 ? 0 : r >= 90 ? 2 : 1;       // 0 cancel, 1 limit, 2 market
        o.side = rng() % 2 ? Side::Buy : Side::Sell;
        o.px = 20000 + static_cast<Price>(rng() % 11) - 5;
        o.qty = 1 + static_cast<Qty>(rng() % 5);
        o.pick = rng();
    }
    return ops;
}

template <typename Book, bool Timed>
Stats replay(const std::vector<Op>& ops) {
    Book book;
    std::vector<OrderId> live;
    live.reserve(ops.size());
    std::vector<double> lat;
    if (Timed) lat.reserve(ops.size());
    std::size_t fills = 0;
    SubmitResult buf;
    OrderId id = 1;
    for (int i = 0; i < 1000; ++i, ++id) {
        Side s = i % 2 ? Side::Buy : Side::Sell;
        Price px = s == Side::Buy ? 20000 - 1 - i % 10 : 20000 + 1 + i % 10;
        book.submit(OrderType::Limit, s, id, px, 1 + i % 5);
        live.push_back(id);
    }
    const auto start = Clock::now();
    for (const Op& o : ops) {
        Clock::time_point t0;
        if (Timed) t0 = Clock::now();
        if (o.kind == 0 && !live.empty()) {
            const std::size_t pick = o.pick % live.size();
            book.cancel(live[pick]);
            live[pick] = live.back(); live.pop_back();
        } else {
            if constexpr (requires { book.submit_into(buf, OrderType::Limit, o.side, id, o.px, o.qty); })
                book.submit_into(buf, o.kind == 2 ? OrderType::Market : OrderType::Limit,
                                 o.side, id, o.px, o.qty);
            else
                buf = book.submit(o.kind == 2 ? OrderType::Market : OrderType::Limit,
                                  o.side, id, o.px, o.qty);
            const SubmitResult& res = buf;
            fills += res.fills.size();
            if (res.resting) live.push_back(id);
            ++id;
        }
        if (Timed) lat.push_back(std::chrono::duration<double, std::nano>(Clock::now() - t0).count());
    }
    const double secs = std::chrono::duration<double>(Clock::now() - start).count();
    Stats st{ops.size() / secs / 1e6, 0, 0, 0, fills};
    if (Timed) {
        std::sort(lat.begin(), lat.end());
        auto pct = [&](double p) { return lat[static_cast<std::size_t>(p * (lat.size() - 1))]; };
        st.p50 = pct(0.5); st.p99 = pct(0.99); st.p999 = pct(0.999);
    }
    return st;
}

// Throughput: median of several untimed runs. Latency: one separate timed run.
template <typename Book>
Stats measure(const std::vector<Op>& ops, int repeats = 7) {
    std::vector<double> mops;
    Stats last{};
    for (int r = 0; r < repeats; ++r) { last = replay<Book, false>(ops); mops.push_back(last.mops); }
    std::sort(mops.begin(), mops.end());
    Stats lat = replay<Book, true>(ops);
    return {mops[mops.size() / 2], lat.p50, lat.p99, lat.p999, last.fills};
}

template <typename Book>
Stats run(int N) {
    Book book;
    std::mt19937_64 rng(7);
    std::vector<OrderId> live;
    live.reserve(N);
    std::vector<double> lat;
    lat.reserve(N);
    std::size_t fills = 0;
    OrderId id = 1;
    for (int i = 0; i < 1000; ++i, ++id) {
        Side s = i % 2 ? Side::Buy : Side::Sell;
        Price px = s == Side::Buy ? 20000 - 1 - i % 10 : 20000 + 1 + i % 10;
        book.submit(OrderType::Limit, s, id, px, 1 + i % 5);
        live.push_back(id);
    }
    const auto start = Clock::now();
    for (int i = 0; i < N; ++i, ++id) {
        const auto r = rng() % 100;
        const auto t0 = Clock::now();
        if (r < 20 && !live.empty()) {
            auto pick = rng() % live.size();
            book.cancel(live[pick]);
            live[pick] = live.back(); live.pop_back();
        } else {
            Side s = rng() % 2 ? Side::Buy : Side::Sell;
            bool market = r >= 90;
            Price px = 20000 + static_cast<Price>(rng() % 11) - 5;
            auto res = book.submit(market ? OrderType::Market : OrderType::Limit, s, id, px,
                                   1 + static_cast<Qty>(rng() % 5));
            fills += res.fills.size();
            if (res.resting) live.push_back(id);
        }
        lat.push_back(std::chrono::duration<double, std::nano>(Clock::now() - t0).count());
    }
    const double secs = std::chrono::duration<double>(Clock::now() - start).count();
    std::sort(lat.begin(), lat.end());
    auto pct = [&](double p) { return lat[static_cast<std::size_t>(p * (lat.size() - 1))]; };
    return {N / secs / 1e6, pct(0.5), pct(0.99), pct(0.999), fills};
}

int main() {
    const auto ops = make_ops(2'000'000);
    measure<OrderBook>(make_ops(200'000), 1);      // warm up
    Stats ref = measure<ReferenceOrderBook>(ops);
    Stats fast = measure<OrderBook>(ops);
    std::printf("%-22s %12s %10s %10s %10s\n", "engine", "M ops/sec", "p50 ns", "p99 ns", "p99.9 ns");
    std::printf("%-22s %12.2f %10.0f %10.0f %10.0f\n", "reference (map+list)", ref.mops, ref.p50, ref.p99, ref.p999);
    std::printf("%-22s %12.2f %10.0f %10.0f %10.0f\n", "fast (array+pool)", fast.mops, fast.p50, fast.p99, fast.p999);
    std::printf("speedup: %.2fx   identical fills: %s\n", fast.mops / ref.mops,
                fast.fills == ref.fills ? "yes" : "NO");
}
