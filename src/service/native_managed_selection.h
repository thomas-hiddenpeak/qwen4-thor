// Private handoff from the published deployment owner to a controller.
// A binding is a continuity check, never a device permit or a start intent.
#pragma once

#include "native_managed_inputs.h"
#include "native_selection.h"

namespace q4t::service::native::managed {
struct PublishedBinding {
  std::string publication, gateway;
  uint64_t device, inode;
  bool operator==(const PublishedBinding&) const = default;
};

// A version switch changes the payload while leaving the operator's
// published control root, service identity and deployment locks untouched.
struct RootPin {
  std::string package, manifest, engine;
};

class PublishedInputs {
 public:
  static PublishedInputs Prepare(
      const Source& source, ProcessIdentity self, uint64_t gateway_generation,
      std::optional<PublishedBinding> reopen = std::nullopt,
      std::optional<RootPin> root = std::nullopt);
  PublishedInputs(const PublishedInputs&) = delete;
  PublishedInputs& operator=(const PublishedInputs&) = delete;

  const gateway::Plan& Plan() const { return inputs_.Plan(); }
  const PublishedBinding& Binding() const { return binding_; }
  const Json& Profiles() const { return inputs_.Bindings(); }

  // Use the policy returned by Runtime::Preflight after worker reap. Return the
  // current Runtime::Preflight decision only when independent live checks
  // also pass. Never reduce a light recovery decision to a Boolean.
  // A deferred start keeps its inputs but drops all selection locks.
  // The optional final guard checks expiry after the publication rehash.
  using Preflight = std::function<profiles::Decision()>;
  bool Start(Session& session, Json policy, const Preflight& preflight,
             const managed_limits::Migration& migration = {},
             const Session::Guard& fresh = {});

  // Synchronous preparation only. The visitor borrows a request and a
  // recheck for its duration. Return false only for an unconsumed attempt.
  using Visitor = std::function<bool(const Launch&, const Session::Guard&)>;
  bool WithLaunch(uint64_t generation, Json policy, const Preflight& preflight,
                  const managed_limits::Migration& migration,
                  const Visitor& visit);

 private:
  friend class LaunchAttempt;
  void VerifySelection(const Json& policy) const;
  PublishedInputs(Inputs inputs, PublishedBinding binding, RootPin root,
                  std::string payload)
      : inputs_(std::move(inputs)),
        binding_(std::move(binding)),
        root_(std::move(root)),
        payload_(std::move(payload)) {}

  Inputs inputs_;
  PublishedBinding binding_;
  RootPin root_;
  std::string payload_, selection_;
  std::optional<Launch> pending_;
  bool unavailable_ = false;
};
}  // namespace q4t::service::native::managed
