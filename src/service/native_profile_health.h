// Live profile decisions. The owner authenticates the process, generation,
// matching capacity and optional cgroup domain independently. No action here
// signals a model or grants a launch.
#pragma once

#include "native_profile_runtime.h"

namespace q4t::service::native::profiles {
struct Domain {
  std::string binding_sha256;
  uint64_t high_bytes = 0, max_bytes = 0, max_tasks = 0;
};

struct Observation {
  uint64_t generation;
  std::string capacity_sha256;
  bool ready;
  std::optional<Sample> host;
  const Json* group;
};

enum class Action { kHold, kPreparing, kDrain, kConfirming };

class Monitor {
 public:
  // A missing domain explicitly selects host-only operation. A configured
  // domain cannot fall back to host-only on observation loss.
  Monitor(Runtime& runtime, std::optional<Domain> domain);
  // Validate a collector reply before exposing a snapshot. Live decisions
  // additionally compare limits with the independently verified domain.
  static void CheckSample(const Json& row, uint64_t now,
                          const std::string& digest);
  // Single owner, same steady clock as Runtime. Use on every controller
  // tick for the serving generation, including periods without readiness.
  Action Tick(uint64_t now, const Observation& input) noexcept;

 private:
  struct Counters {
    uint64_t ns, used, high, max, oom, kill, denied;
    std::optional<uint64_t> group_kill;
    bool operator==(const Counters&) const = default;
  };
  static Counters Read(const Json& row, uint64_t now, bool light,
                       const Domain& domain);
  bool ObserveGroup(const Json* row, uint64_t now, bool light);
  void Reset();
  void ResetGroup();
  Action Decide(uint64_t now, const Observation& input, bool receipt_known);

  Runtime& runtime_;
  const std::optional<Domain> domain_;
  std::optional<Counters> prior_;
  std::optional<uint64_t> since_, clear_since_;
  std::optional<Detector> detector_;
  uint64_t extra_ = 0, pressure_ = 0, recovery_ = 0, hold_ = 0;
  uint64_t generation_ = 0, resume_ = 0, barrier_ = 0;
  std::string capacity_, pending_;
};
}  // namespace q4t::service::native::profiles
