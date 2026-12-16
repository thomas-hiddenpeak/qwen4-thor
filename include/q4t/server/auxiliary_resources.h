// Allocation envelope for optional models sharing one execution owner.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <memory>
#include <mutex>
#include <new>
#include <optional>

#include "q4t/status.h"

namespace q4t::server {
// Live sessions and optional backends can pass their own limits concurrently
// before any of their storage shows up in system/cgroup counters. Account for
// pending claims across both paths, retaining one shared safety margin.
class OptionalMemoryBudget {
 public:
  using Observe = bool (*)(uint64_t);
  static constexpr uint64_t kMargin = 512ULL << 20;

  explicit OptionalMemoryBudget(Observe observe) : observe_(observe) {}

  // Isolated child slots are process-wide. Bind their budget when the first
  // service is constructed, before even cache or object I/O can start. A
  // detached controller can outlive the server. Keep only the observation
  // function and counters, never a server or request callback. Standalone
  // tools which have no service retain their individual process limits.
  static std::shared_ptr<OptionalMemoryBudget> Service(
      Observe observe = nullptr) {
    struct Registry {
      std::mutex mutex;
      std::shared_ptr<OptionalMemoryBudget> budget;
    };
    static auto* registry = new Registry;
    const std::lock_guard lock(registry->mutex);
    if (!registry->budget && observe)
      registry->budget = std::make_shared<OptionalMemoryBudget>(observe);
    return registry->budget;
  }

  uint64_t Used() const {
    const std::lock_guard lock(mu_);
    return pending_;
  }

 private:
  friend class OptionalMemoryLease;
  friend class HttpBodyBudget;

  // The owner rechecking an upload substitutes only the still-unbacked
  // portion of its own claim. Other callers continue to see the full claim.
  bool Admit(uint64_t bytes, bool guarded,
             std::optional<uint64_t> recheck = std::nullopt) {
    const uint64_t own = recheck.value_or(0);
    std::unique_lock lock(mu_);
    // Continuous turnover must not stall an optional request indefinitely.
    constexpr int kMaxObservations = 64;
    for (int attempt = 0; attempt < kMaxObservations; ++attempt) {
      const uint64_t observed = revision_;
      const uint64_t others = pending_ - own;
      const bool margin = guarded || guarded_bytes_ || metadata_;
      const uint64_t floor = margin ? kMargin : 0;
      constexpr auto maximum = std::numeric_limits<uint64_t>::max();
      if (bytes > maximum - others || others + bytes > maximum - floor)
        return false;
      // Do not hold the ledger across procfs reads or block lease release.
      lock.unlock();
      try {
        if (!observe_(others + bytes + floor)) return false;
      } catch (...) {
        return false;
      }
      lock.lock();
      // A load can finish and leave resident weights while we sample. Even
      // identical pending byte counts can then refer to different claims.
      if (observed != revision_) continue;
      if (!recheck) {
        ++revision_;
        pending_ += bytes;
        if (guarded) {
          guarded_bytes_ += bytes;
          if (!bytes) ++metadata_;
        }
      }
      return true;
    }
    return false;
  }

  void Release(uint64_t bytes, bool guarded) {
    const std::lock_guard lock(mu_);
    ++revision_;
    pending_ -= bytes;
    if (guarded) {
      guarded_bytes_ -= bytes;
      if (!bytes) --metadata_;
    }
  }

  const Observe observe_;
  mutable std::mutex mu_;
  uint64_t revision_ = 0;
  uint64_t pending_ = 0, guarded_bytes_ = 0, metadata_ = 0;
};

class OptionalMemoryLease {
 public:
  explicit OptionalMemoryLease(OptionalMemoryBudget& budget)
      : budget_(budget) {}
  explicit OptionalMemoryLease(const std::shared_ptr<OptionalMemoryBudget>& owner)
      : owner_(owner), budget_(*owner_) {}
  OptionalMemoryLease(const OptionalMemoryLease&) = delete;
  OptionalMemoryLease& operator=(const OptionalMemoryLease&) = delete;
  ~OptionalMemoryLease() {
    if (held_) budget_.Release(bytes_, guarded_);
  }

  bool Acquire(uint64_t bytes) { return Reserve(bytes, true); }
  // A filtered read can discover another batch after retaining an earlier
  // one. Charge only the increase, without dropping the existing claim.
  // Never convert a metadata-only reservation or an unguarded exact claim.
  bool GrowGuardedTo(uint64_t total) {
    if (!total) return false;
    if (!held_) return Acquire(total);
    if (!guarded_ || !bytes_) return false;
    if (total <= bytes_) return true;
    if (!budget_.Admit(total - bytes_, true)) return false;
    bytes_ = total;
    return true;
  }
  // Commit all processes needed for one operation before starting the
  // first one. A delayed exit may outlive the enclosing service object.
  static std::shared_ptr<const OptionalMemoryLease> ReserveWorkers(
      const std::shared_ptr<OptionalMemoryBudget>& owner, uint64_t bytes) {
    if (!owner || !bytes) return {};
    try {
      auto lease = std::make_shared<OptionalMemoryLease>(owner);
      if (lease->Acquire(bytes)) return lease;
    } catch (const std::bad_alloc&) {
      // An optional process must be rejectable under allocation pressure.
    }
    return {};
  }
  // Small allocations and plans with their own margins do not independently
  // require 512 MiB. They must still respect a concurrent owner's margin.
  bool AcquireExact(uint64_t bytes) { return Reserve(bytes, false); }
  bool CheckRemaining(uint64_t bytes) const {
    return held_ && guarded_ && bytes <= bytes_ &&
           budget_.Admit(bytes, true, bytes_);
  }
  // Metadata-only loads fit inside their existing margin. A small unguarded
  // load (VAD) must not acquire a new margin just because the reader started.
  bool CheckStaging(uint64_t bytes) const {
    if (!held_) return false;
    if (guarded_ && !bytes_)
      return bytes <= OptionalMemoryBudget::kMargin && CheckRemaining(0);
    return bytes <= bytes_ && budget_.Admit(bytes, guarded_, bytes_);
  }

 private:
  bool Reserve(uint64_t bytes, bool guarded) {
    if (held_ || !budget_.Admit(bytes, guarded)) return false;
    held_ = true;
    bytes_ = bytes;
    guarded_ = guarded;
    return true;
  }
  const std::shared_ptr<OptionalMemoryBudget> owner_;
  OptionalMemoryBudget& budget_;
  uint64_t bytes_ = 0;
  bool held_ = false, guarded_ = false;
};

using LiveWorkerReservation = std::shared_ptr<const OptionalMemoryLease>;

struct AuxiliaryResourceBudget {
  uint64_t resident_bytes = 0;
  uint64_t pending_host_bytes = 0;
  uint64_t sequence_bytes = 0;

  // Both groups must be fully included in resident_bytes first. Only their
  // device weights are mutually exclusive; metadata/worker margins persist.
  Status ShareWeights(uint64_t first, uint64_t second) {
    if (first > resident_bytes || second > resident_bytes - first)
      return Status::Fail("auxiliary resident groups exceed charged weights");
    resident_bytes -= std::min(first, second);
    return {};
  }

  // All weights/metadata and pending HTTP bodies remain charged. The caller
  // must serialize loads and workspaces under one owned sequence slot before
  // taking the maximum of their transient allocations. Metadata-only reads
  // stay within the separate per-model resident host margins.
  Status Add(uint64_t resident, uint64_t pending, uint64_t loading,
             uint64_t executing) {
    constexpr auto maximum = std::numeric_limits<uint64_t>::max();
    if (resident > maximum - resident_bytes ||
        pending > maximum - pending_host_bytes)
      return Status::Fail("auxiliary allocation estimate overflow");
    const auto next_resident = resident_bytes + resident;
    const auto next_pending = pending_host_bytes + pending;
    const auto next_sequence = std::max({sequence_bytes, loading, executing});
    if (next_pending > maximum - next_resident ||
        next_sequence > maximum - next_resident - next_pending)
      return Status::Fail("auxiliary allocation estimate overflow");
    resident_bytes = next_resident;
    pending_host_bytes = next_pending;
    sequence_bytes = next_sequence;
    return {};
  }
};
}  // namespace q4t::server
