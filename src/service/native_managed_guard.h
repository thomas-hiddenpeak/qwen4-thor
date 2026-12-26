// Separate launch and live observation, sharing only the disposable reader.
// Only the enclosing controller can supply ownership and recovery authority.
#pragma once

#include "native_managed_preflight.h"
#include "native_resource_observer.h"

namespace q4t::service::native::managed {
// Check a single visible process before it creates a CUDA context.
bool ProcessClear(const std::string& base);

// A separate instance per phase. A live observation never authorizes a grant.
// Lease, socket and worker ownership stay in the single controller thread.
class DeviceReader {
 public:
  explicit DeviceReader(Session& session) : session_(session) {}
  DeviceReader(const DeviceReader&) = delete;
  DeviceReader& operator=(const DeviceReader&) = delete;
  ~DeviceReader() { Collect(true); }

  std::optional<Observation> Poll();
  bool Close();

 private:
  friend class GuardedLaunch;
  void Protect();
  bool Collect(bool cancel);
  void Observe(bool start);
  Session& session_;
  ChildProcess observer_;
  uint64_t started_ = 0, retry_ = 0, expires_ = 0;
  Observation visibility_ = kUnknown;
  bool discard_ = false, reported_ = false, protected_ = false;
};

class GuardedLaunch {
 public:
  using Guard = Session::Guard;

  // The launcher pins a v2 resource binding or explicitly selects host-only
  // operation. A missing observation never removes a configured requirement.
  GuardedLaunch(Session& session, PublishedInputs& inputs,
                const std::optional<Json>& binding, profiles::Floors floors,
                bool memory_fault, Guard authority,
                LaunchAttempt::Reader read = LaunchAttempt::ReadHost);
  ~GuardedLaunch();
  GuardedLaunch(const GuardedLaunch&) = delete;
  GuardedLaunch& operator=(const GuardedLaunch&) = delete;

  // A false result means wait or consult Session::Fault. A successful
  // launch transfers child ownership to Session. A CUDA probe additionally
  // requires an explicit recovery guard and the Guardian transaction.
  bool Step(const managed_limits::Migration& migration = {},
            const Guard& probe = {});
  // Keep polling during shutdown until all independent readers have exited.
  bool Close();
  const char* Reason() const { return reason_; }

 private:
  bool Allowed() const;
  bool ResourcesReady() const;
  bool Live();

  Session& session_;
  DeviceReader device_;
  LaunchAttempt attempt_;
  const Guard authority_;
  Guard admission_;
  std::optional<profiles::Domain> domain_;
  std::optional<resources::Observer> resources_;
  uint64_t barrier_ = 0;
  bool closed_ = false;
  const char* reason_ = "preflight_pending";
};
}  // namespace q4t::service::native::managed
