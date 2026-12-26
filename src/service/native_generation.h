// One single-threaded controller owns this object for its entire lifetime.
// The caller must already hold a launch grant. The private binding is only
// for the Guardian's bind transaction, never a license to launch or route.
#pragma once

#include "native_gateway_role.h"
#include "native_managed_admission.h"

namespace q4t::service::native::generation {
struct Receipt {
  bool refusal = false;
  uint64_t prompt = 0, completion = 0;
  std::string id;
};
Receipt Validate(const Json& response);

class Activation {
 public:
  explicit Activation(const gateway::Plan& plan);
  // Validate the exact launch policy both before spawn and before binding.
  server::GatewayClientPolicy Bootstrap(const std::string& raw) const;
  // Supply the exact bytes used to launch the direct child after startup
  // health and resource checks. Probe failure before a POST is retryable.
  void Begin(uint64_t generation, ProcessIdentity owner, const std::string& raw,
             const std::string& capacity, uint64_t not_before,
             managed_limits::Migration migration = {});
  // The controller keeps ticking its own watchdog, stop and fault handling.
  void Step(bool allow_worker = true) noexcept;
  bool Failed() const;
  bool Checked() const;
  Receipt CheckResult() const;
  bool Ready() const;
  Json PrivateProof() const;
  bool Freeze();
  bool Sealed() const;
  // Stop requesting new work immediately. Repeat until I/O workers exit.
  bool Detach();

 private:
  enum class Phase {
    kIdle,
    kCheck,
    kAttach,
    kRestore,
    kDrain,
    kFailed,
    kLeaving
  };
  bool Live() const;
  void Exchange();
  const gateway::Plan& plan_;
  managed_limits::Admission admission_;
  const std::string boot_;
  Phase phase_ = Phase::kIdle;
  OwnedFd process_, peer_;
  ProcessIdentity owner_{};
  uint64_t generation_ = 0, gate_ = 0, deadline_ = 0, retry_ = 0;
  std::string last_token_, bootstrap_, request_;
  size_t sent_ = 0;
  gateway::Response response_;
  managed_limits::Migration migration_;
  Receipt check_;
  Json binding_;
};
}  // namespace q4t::service::native::generation
