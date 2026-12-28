// One observer per activated model. A lost observation can close admission.
// It cannot authorize retirement, a new grant or a model restart.
#pragma once

#include "native_gateway_role.h"

namespace q4t::service::native::managed {
enum class CoreStatus {
  kActivated,
  kReady,
  kNotReady,
  kUnknown,
  kPleUnavailable,
  kCudaContext,
};

class CoreMonitor {
 public:
  void Step(ProcessIdentity owner, int port) noexcept;
  CoreStatus Status() const { return result_; }
  // Activation already checked both listeners, readiness and a private Chat.
  bool Open() const {
    return result_ == CoreStatus::kActivated || result_ == CoreStatus::kReady;
  }
  void Cancel() { peer_.Reset(); }

 private:
  void VerifyOwner() const;
  void Begin(bool readiness);
  bool Received();
  CoreStatus Classify() const;

  CoreStatus result_ = CoreStatus::kActivated;
  ProcessIdentity owner_{};
  int port_ = 0;
  OwnedFd peer_;
  uint64_t next_ = 0, deadline_ = 0;
  bool readiness_ = false;
  std::string_view request_;
  gateway::Response response_;
};
}  // namespace q4t::service::native::managed
