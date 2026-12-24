// Order id -> pool slot lookup, built for the matching engine's hot path.
//
// Open addressing with linear probing in one contiguous array: a lookup
// touches neighbouring memory instead of chasing a pointer per bucket like
// std::unordered_map, and inserts never allocate (the table only grows when
// it passes 50% full). Deletes use backward-shift, so there are no
// tombstones and probe chains stay short forever.
#pragma once

#include <cstdint>
#include <unordered_map>
#include <vector>

namespace sentinel {

#ifdef SENTINEL_STD_INDEX
// Same interface over std::unordered_map, kept only for A/B benchmarking.
class FlatIndex {
public:
    explicit FlatIndex(std::size_t expected = 1 << 16) { m_.reserve(expected); }
    std::size_t size() const { return m_.size(); }
    bool contains(std::uint64_t k) const { return m_.count(k) != 0; }
    const std::uint32_t* find(std::uint64_t k) const {
        auto it = m_.find(k); return it == m_.end() ? nullptr : &it->second;
    }
    void insert(std::uint64_t k, std::uint32_t v) { m_.emplace(k, v); }
    bool erase(std::uint64_t k) { return m_.erase(k) == 1; }
private:
    std::unordered_map<std::uint64_t, std::uint32_t> m_;
};
#else
class FlatIndex {
public:
    explicit FlatIndex(std::size_t expected = 1 << 16) {
        std::size_t cap = 16;
        while (cap < expected * 2) cap <<= 1;
        slots_.assign(cap, Slot{});
        mask_ = cap - 1;
    }

    std::size_t size() const { return size_; }

    bool contains(std::uint64_t key) const { return find(key) != nullptr; }

    const std::uint32_t* find(std::uint64_t key) const {
        for (std::size_t i = hash(key) & mask_;; i = (i + 1) & mask_) {
            const Slot& s = slots_[i];
            if (!s.used) return nullptr;
            if (s.key == key) return &s.value;
        }
    }

    // Caller guarantees the key is not present.
    void insert(std::uint64_t key, std::uint32_t value) {
        if ((size_ + 1) * 2 > slots_.size()) grow();
        place(key, value);
        ++size_;
    }

    bool erase(std::uint64_t key) {
        std::size_t i = hash(key) & mask_;
        while (true) {
            if (!slots_[i].used) return false;
            if (slots_[i].key == key) break;
            i = (i + 1) & mask_;
        }
        // Backward-shift deletion: pull later entries of the same probe chain
        // into the hole so lookups never need tombstones.
        std::size_t hole = i;
        for (std::size_t j = (i + 1) & mask_; slots_[j].used; j = (j + 1) & mask_) {
            const std::size_t home = hash(slots_[j].key) & mask_;
            const bool movable = hole <= j ? (home <= hole || home > j) : (home <= hole && home > j);
            if (movable) {
                slots_[hole] = slots_[j];
                hole = j;
            }
        }
        slots_[hole].used = false;
        --size_;
        return true;
    }

private:
    struct Slot {
        std::uint64_t key = 0;
        std::uint32_t value = 0;
        bool used = false;
    };
    std::vector<Slot> slots_;
    std::size_t mask_ = 0, size_ = 0;

    static std::size_t hash(std::uint64_t k) {   // splitmix64 finalizer: spreads sequential ids
        k ^= k >> 30; k *= 0xbf58476d1ce4e5b9ULL;
        k ^= k >> 27; k *= 0x94d049bb133111ebULL;
        return static_cast<std::size_t>(k ^ (k >> 31));
    }
    void place(std::uint64_t key, std::uint32_t value) {
        std::size_t i = hash(key) & mask_;
        while (slots_[i].used) i = (i + 1) & mask_;
        slots_[i] = Slot{key, value, true};
    }
    void grow() {
        std::vector<Slot> old;
        old.swap(slots_);
        slots_.assign(old.size() * 2, Slot{});
        mask_ = slots_.size() - 1;
        for (const Slot& s : old) if (s.used) place(s.key, s.value);
    }
};
#endif

}  // namespace sentinel
