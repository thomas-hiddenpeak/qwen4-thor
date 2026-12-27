// #1653. One owner under model_mu_, one legacy default CUDA stream.
// Only the target KV is paged. The model still owns sequence commit, valid
// QSA lengths, draft/pending correction and recurrent checkpoint rollback.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <span>
#include <string>
#include <vector>

#include "q4t/runtime/sequence_capacity.h"
#include "q4t/status.h"

namespace q4t::d2 {
constexpr int kRows = 16;
constexpr int kLayers = 12;
constexpr size_t kRowBytes = 2 * 2 * 256 * sizeof(uint16_t);
constexpr size_t kLayerBytes = kRows * kRowBytes;
constexpr size_t kBytes = kLayers * kLayerBytes;
constexpr size_t Pages(size_t rows) { return (rows + kRows - 1) / kRows; }

struct Ticket {
  int slot = -1;
  uint64_t generation = 0;
};

// A fresh object per saved revision, including incremental rewrites. The
// leased SessionCache entry (not a request or a token hash) issues it.
struct Revision {
  uint64_t worker, file;
};
struct Origin {
  std::shared_ptr<const Revision> revision;
  std::string tenant, key;
  int prefix = 0;
  bool draft = false;

  bool Valid() const {
    return revision && revision->worker && revision->file && !tenant.empty() &&
           !key.empty() && prefix >= kRows;
  }
  bool operator==(const Origin&) const = default;
};

using Page = std::shared_ptr<std::byte>;

// Borrowed only inside the synchronous session transfer with model_mu_ held.
// Preserve logical range sizes, 8 MiB blocks, checksums and disk offsets.
struct View {
  std::span<const Page> pages;
  int layer = 0;
  size_t skip_restore = 0;
  size_t length = 0;

  template <class Copy>
  Status Transfer(void* host, size_t offset, size_t bytes, bool restore,
                  const Copy& copy) const {
    if (layer < 0 || layer >= kLayers || offset > length ||
        bytes > length - offset || length > pages.size() * kLayerBytes)
      return Status::Fail("D2 snapshot bounds");
    for (size_t done = 0; done < bytes;) {
      const size_t pos = offset + done;
      const size_t i = pos / kLayerBytes;
      const size_t within = pos % kLayerBytes;
      const size_t n = std::min(bytes - done, kLayerBytes - within);
      if (!restore || i >= skip_restore) {
        auto s =
            copy(static_cast<std::byte*>(host) + done,
                 pages[i].get() + layer * kLayerBytes + within, n, restore);
        if (!s) return s;
      }
      done += n;
    }
    return {};
  }
};

struct Stats {
  size_t reserved = 0, logical = 0, live = 0, peak = 0;
  size_t allocated = 0, released = 0, shared = 0, cow = 0;
  bool poisoned = false;
};

template <class Device>
class Pool {
 public:
  Pool(Device& device, std::span<const int> capacities, size_t limit)
      : device_(device), slots_(capacities.size()), limit_(limit) {
    if (capacities.empty() ||
        !runtime::ValidSequenceCapacities(
            capacities, *std::max_element(capacities.begin(), capacities.end()),
            static_cast<int>(capacities.size()))) {
      stats_.poisoned = true;
      return;
    }
    for (size_t i = 0; i < capacities.size(); ++i)
      slots_[i].capacity = capacities[i];
  }
  Pool(const Pool&) = delete;
  Pool& operator=(const Pool&) = delete;
  ~Pool() {
    if (stats_.live && !device_.Drain()) stats_.poisoned = true;
    slots_.clear();
  }
  const Stats& Get() const { return stats_; }

  // Charge private worst case, including verification tail. Never promise
  // capacity to a second request based on an optional cache hit.
  Status Open(int id, size_t required, size_t lookahead, Ticket* ticket) {
    if (!Valid(id) || !ticket || !required || slots_[id].generation ||
        required > slots_[id].capacity || next_ == UINT64_MAX)
      return Status::Fail("D2 invalid admission");
    auto& slot = slots_[id];
    const size_t rows =
        required + std::min(lookahead, slot.capacity - required);
    if (Pages(rows) > limit_ - stats_.reserved)
      return Status::Fail("D2 page budget exhausted");
    slot.pages.reserve(Pages(rows));
    slot.rows = rows;
    stats_.reserved += Pages(rows);
    *ticket = {id, slot.generation = ++next_};
    return {};
  }

  Status Reset(int id) {
    if (!Owned(id)) return Status::Fail("D2 reset outside lease");
    auto& slot = slots_[id];
    if (!slot.pages.empty()) {
      // All readers and cache copies have submitted on the owner stream.
      // Invalidate before dropping the last ref. On error quarantine until
      // process teardown instead of guessing whether the device is done.
      if (!device_.Drain() || !device_.Clear(id, 0, slot.pages.size()))
        return Poison();
      stats_.logical -= slot.pages.size();
      slot.pages.clear();
    }
    slot.origin = {};
    slot.sealed = slot.borrowed = slot.end = 0;
    return stats_.poisoned ? Poison() : Status{};
  }

  Status Close(Ticket ticket) {
    if (!Owned(ticket.slot) ||
        slots_[ticket.slot].generation != ticket.generation)
      return Status::Fail("D2 stale lease");
    auto s = Reset(ticket.slot);
    if (s) {
      auto& slot = slots_[ticket.slot];
      stats_.reserved -= Pages(slot.rows);
      slot.rows = slot.generation = 0;
    }
    return s;
  }

  // Called after BeginSequence, before any state is restored. Only complete
  // pages at the identical logical offset can be borrowed. Partial last pages
  // remain private, as do all draft rows, even on a page boundary.
  Status Restore(int id, size_t rows, const Origin& from) {
    if (!Owned(id) || !rows || !slots_[id].pages.empty() ||
        rows > slots_[id].rows)
      return Status::Fail("D2 restore outside lease");
    auto& slot = slots_[id];
    if (from.Valid()) {
      if (static_cast<size_t>(from.prefix) != rows)
        return Status::Fail("D2 prefix length mismatch");
      slot.origin = from;
      for (const auto& source : slots_) {
        if (source.origin == from && source.sealed == rows / kRows) {
          slot.pages.assign(source.pages.begin(),
                            source.pages.begin() + source.sealed);
          break;
        }
      }
    }
    slot.borrowed = slot.pages.size();
    stats_.logical += slot.borrowed;
    auto s = Grow(id, rows, 0);
    if (!s) {
      if (stats_.poisoned) return s;
      slot.origin = {};
      stats_.logical -= slot.borrowed;
      slot.pages.clear();
      slot.borrowed = 0;
      return s;
    }
    stats_.shared += slot.borrowed;
    slot.end = rows;
    return {};
  }

  // Seal only after all bytes and execution metadata are validated.
  Status Seal(int id, const Origin& from) {
    if (!Owned(id) || !from.Valid() || slots_[id].origin != from ||
        slots_[id].sealed || slots_[id].end != static_cast<size_t>(from.prefix))
      return Status::Fail("D2 invalid prefix seal");
    auto& slot = slots_[id];
    if (!device_.Drain()) return Poison();
    slot.sealed = slot.end / kRows;
    slot.borrowed = 0;
    return {};
  }

  Status Snapshot(int id, int layer, size_t rows, View* out) const {
    if (!Owned(id) || !out || layer < 0 || layer >= kLayers || !rows ||
        rows > slots_[id].end)
      return Status::Fail("D2 snapshot outside written range");
    const auto& slot = slots_[id];
    *out = {{slot.pages.data(), Pages(rows)},
            layer,
            slot.borrowed,
            rows * kRowBytes};
    return {};
  }

  // Called at the same checkpoint as recurrent rollback, before commit.
  // Partially used pages remain private. A wholly rejected page is returned.
  Status Reject(int id, size_t count) {
    if (!Owned(id) || !count || count >= slots_[id].end ||
        slots_[id].end - count < slots_[id].sealed * kRows)
      return Status::Fail("D2 invalid rejected tail");
    auto& slot = slots_[id];
    slot.end -= count;
    const auto keep = Pages(slot.end);
    if (keep < slot.pages.size()) {
      if (!device_.Drain() ||
          !device_.Clear(id, keep, slot.pages.size() - keep))
        return Poison();
      stats_.logical -= slot.pages.size() - keep;
      slot.pages.resize(keep);
      if (stats_.poisoned) return Poison();
    }
    return {};
  }

  Status WriteBatch(int id, const int* ids, const int* positions, int count) {
    if (!positions || count < 1) return Status::Fail("D2 empty batch");
    for (int t = 0; t < count;) {
      const int slot = ids ? ids[t] : id;
      const int first = positions[t++];
      if (first < 0 || first >= 262144) return Status::Fail("D2 position");
      int end = first + 1;
      while (t < count && (!ids || ids[t] == slot) && positions[t] == end) {
        ++end;
        ++t;
      }
      auto s = Write(slot, first, end);
      if (!s) return s;
    }
    return {};
  }

  // end is an addressability frontier, never the sequence's committed length.
  // Rejected verify rows can only be overwritten; QSA and snapshots use the
  // caller's actual causal positions and completed prefix, respectively.
  Status Write(int id, size_t first, size_t end) {
    if (!Owned(id) || first >= end || first > slots_[id].end ||
        end > slots_[id].rows || slots_[id].borrowed ||
        (slots_[id].origin.Valid() && !slots_[id].sealed))
      return Status::Fail("D2 write outside lease");
    auto& slot = slots_[id];
    const size_t page = first / kRows;
    if (page < slot.sealed) {
      // Rewind invalidates the entire reusable suffix. Detach every touched
      // shared page and discard later aliases before resuming at 'first'.
      if (!device_.Drain()) return Poison();
      const size_t keep = std::min(slot.pages.size(), Pages(end));
      std::vector<Page> copies(std::min(keep, slot.sealed) - page);
      for (size_t i = page; i < std::min(keep, slot.sealed); ++i) {
        if (slot.pages[i].use_count() == 1) continue;
        Page fresh = Allocate();
        if (!fresh) return Status::Fail("D2 COW allocation");
        if (!device_.Copy(fresh.get(), slot.pages[i].get())) return Poison();
        copies[i - page] = std::move(fresh);
      }
      if (!device_.Drain()) return Poison();
      if (keep < slot.pages.size()) {
        if (!device_.Clear(id, keep, slot.pages.size() - keep)) return Poison();
        stats_.logical -= slot.pages.size() - keep;
        slot.pages.resize(keep);
      }
      for (size_t i = 0; i < copies.size(); ++i) {
        if (!copies[i]) continue;
        slot.pages[page + i] = std::move(copies[i]);
        ++stats_.cow;
      }
      slot.origin = {};
      slot.sealed = page;
      slot.end = first;
      if (stats_.poisoned || !device_.Publish(id, slot.pages, page))
        return Poison();
    }
    if (end > slot.pages.size() * kRows) {
      auto s = Grow(id, end, slot.pages.size());
      if (!s) return s;
    }
    slot.end = end;
    return {};
  }

 private:
  struct Slot {
    size_t capacity = 0, rows = 0, end = 0, sealed = 0, borrowed = 0;
    uint64_t generation = 0;
    Origin origin;
    std::vector<Page> pages;
  };
  bool Valid(int id) const {
    return !stats_.poisoned && id >= 0 && size_t(id) < slots_.size();
  }
  bool Owned(int id) const { return Valid(id) && slots_[id].generation; }
  Status Poison() {
    stats_.poisoned = true;
    return Status::Fail("D2 device failure, quarantine");
  }
  Page Allocate() {
    if (stats_.live >= limit_ || stats_.poisoned) return {};
    auto* p = device_.Allocate();
    if (!p) {
      if (device_.Failed()) stats_.poisoned = true;
      return {};
    }
    ++stats_.allocated;
    stats_.peak = std::max(stats_.peak, ++stats_.live);
    return Page(p, [this](std::byte* ptr) {
      if (stats_.poisoned || !device_.Release(ptr)) {
        stats_.poisoned = true;
        return;
      }
      ++stats_.released;
      --stats_.live;
    });
  }
  Status Grow(int id, size_t rows, size_t publish_from) {
    auto& pages = slots_[id].pages;
    const size_t old = pages.size();
    while (pages.size() < Pages(rows)) {
      Page page = Allocate();
      if (!page) {
        pages.resize(old);
        return Status::Fail("D2 device allocation failed");
      }
      pages.push_back(std::move(page));
    }
    stats_.logical += pages.size() - old;
    if (!device_.Publish(id, pages, publish_from)) return Poison();
    return {};
  }
  Device& device_;
  std::vector<Slot> slots_;
  size_t limit_;
  Stats stats_;
  uint64_t next_ = 0;
};
}  // namespace q4t::d2
