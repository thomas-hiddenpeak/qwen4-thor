// Single-threaded owner only. Keep polling Close until the worker has
// actually exited. A lost sample never implies a device or model fault.
#pragma once

#include "native_resource.h"

namespace q4t::service::native::resources {
class Observer {
 public:
  Observer(std::string directory, std::string service, std::string digest);
  Observer(const Observer&) = delete;
  Observer& operator=(const Observer&) = delete;
  ~Observer();

  void Step(bool allow_start = true) noexcept;
  bool Close() noexcept;
  bool Busy() const { return child_ >= 0; }
  const Json* Snapshot() const;
  const char* Reason() const { return reason_; }

 private:
  void Start(uint64_t now);
  void Complete(uint64_t now, int status);
  void Stop(const char* reason) noexcept;
  bool Reap(int* status) noexcept;

  const std::string directory_, service_, digest_;
  OwnedFd channel_, claim_;
  pid_t child_ = -1;
  uint64_t next_ = 0, start_ = 0, valid_until_ = 0;
  bool closed_ = false, discard_ = false, signalled_ = false;
  const char* reason_ = "resource_observation_pending";
  Json result_;
};

// The owner must independently verify the runtime generation and capacity.
// Only the observer below supplies group observations to this monitor.
class BoundMonitor {
 public:
  BoundMonitor(profiles::Runtime& runtime, const Json& binding);
  profiles::Action Tick(uint64_t generation, const std::string& capacity,
                        bool ready, std::optional<profiles::Sample> host);
  void Step(bool allow_start = true) { observer_.Step(allow_start); }
  const Json* Snapshot() const { return observer_.Snapshot(); }
  bool Close() {
    closed_ = true;
    return observer_.Close();
  }

 private:
  profiles::Domain domain_;
  Observer observer_;
  profiles::Monitor monitor_;
  bool closed_ = false;
};

Json ReadOnce(const std::string& directory, const std::string& service,
              const std::string& digest);
}  // namespace q4t::service::native::resources
