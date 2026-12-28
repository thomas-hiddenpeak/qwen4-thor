// This object belongs to the single-threaded controller. It must be closed
// before that owner exits. Its worker has no model or GPU authority.
#pragma once

#include <array>

#include "native_managed_access.h"
#include "native_selection.h"

namespace q4t::service::native::managed_access {
class Gateway;
}
namespace q4t::service::native::managed_limits {
class Admission;
}
namespace q4t::service::native::managed_usage {
class Runtime;
}
namespace q4t::service::native::profiles {
class Runtime {
 public:
  // Supply the original directory descriptor and a separately verified pair.
  Runtime(Binding binding, std::string boot);
  Runtime(const Runtime&) = delete;
  Runtime& operator=(const Runtime&) = delete;
  ~Runtime();

  // Pass the same monotonic time base used for memory samples. Poll once
  // before consuming a receipt. No wait, lock acquisition or disk I/O here.
  void Step(uint64_t now, bool allow_start = true) noexcept;
  const Json* Ready() const;
  const std::string& Service() const { return binding_.service_id; }
  const char* Reason() const { return reason_; }
  bool PrepareSwitch(const std::string& target, const std::string& reason,
                     uint64_t generation);
  bool Confirm(uint64_t generation, const std::string& observed_capacity);

  // A successful preflight selects a capacity only. Guardian must still
  // establish process cleanup, GPU custody, program identity and a grant.
  // Call again with fresh evidence before using any selected capacity.
  Decision Preflight(uint64_t now, Sample sample, Floors floors,
                     bool memory_fault, uint64_t previous_generation,
                     Json* selected_policy = nullptr);
  bool Park();
  void Unpark();
  bool Close();

 private:
  friend class Monitor;
  friend class managed_usage::Runtime;
  friend class managed_limits::Admission;
  friend class managed_access::Gateway;
  // Share child custody and bounded retries. The owner selects exactly one
  // journal operation set before forking, never through the wire protocol.
  enum class IoDomain { kProfiles, kUsage, kLimits, kAccess };
  Runtime(Binding binding, std::string boot, IoDomain domain);
  const IoDomain domain_;
  uint64_t resume_sequence_ = 0;
  using Time = uint64_t;
  void Queue(Json candidate, std::string id, bool resume);
  void Start();
  void Poll();
  void Stop();
  bool Reap();
  void Drop();

  Binding binding_;
  std::string boot_;
  OwnedFd root_, channel_, claim_;
  pid_t child_ = -1;
  Time now_ = 0, retry_ = 0, deadline_ = 0, sequence_ = 0;
  std::array<Time, 3> starts_{};
  size_t count_ = 0;
  Json state_, transaction_;
  managed_access::Snapshot access_frame_;
  bool waiting_ = false, stopping_ = false, resumed_ = false;
  bool resuming_ = false, parked_ = false, closed_ = false;
  const char* reason_ = "profile_state_wait";
  Json prepared_;
  std::string choice_;
  uint64_t source_generation_ = 0;
  bool memory_fault_ = false;
  bool reap_observed_ = false;
  std::optional<Time> reaped_at_;
};
}  // namespace q4t::service::native::profiles
