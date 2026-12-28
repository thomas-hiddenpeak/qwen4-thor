// Build private launch inputs only. The deployment owner provides a trusted
// package selection and pinned private directories. The controller still
// needs a live grant and an independent device and resource preflight.
#pragma once

#include <optional>

#include "native_managed_model.h"
#include "native_managed_session.h"

namespace q4t::service::native::managed {
struct Source {
  std::string package, manifest, model, service, state, directory;
  int state_fd = -1, directory_fd = -1;
};

class Inputs {
 public:
  // The launcher creates an exclusive gateway.json. On controller restart
  // supply its pinned digest to reopen and compare the original inputs.
  static Inputs Prepare(const Source& source, ProcessIdentity self,
                        uint64_t gateway_generation,
                        std::optional<std::string> reopen = std::nullopt);
  const gateway::Plan& Plan() const { return plan_; }
  const Json& Bindings() const { return profiles_.bindings; }
  const std::string& GatewayDigest() const { return digest_; }
  void Verify() const;
  // Only on the launch path. Observation and stop must survive a lost disk.
  void VerifyPlacement(const std::string& capacity) const;

  // Exactly once per granted generation. Retain this result for deferred
  // memory admission. Never recreate a previously used generation directory.
  Launch Model(uint64_t generation, const std::string& capacity,
               managed_limits::Migration migration = {});

 private:
  Inputs(ManagedProfiles profiles, gateway::Plan plan, std::string digest)
      : profiles_(std::move(profiles)),
        plan_(std::move(plan)),
        digest_(std::move(digest)) {}
  ManagedProfiles profiles_;
  gateway::Plan plan_;
  std::string digest_;
  uint64_t last_ = 0;
};
}  // namespace q4t::service::native::managed
