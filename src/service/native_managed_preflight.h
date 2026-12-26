// One attempt to select, authorize and launch a managed generation.
// Own the profile worker only during preflight. Other controller workers
// must be parked before the Guardian is asked to verify an empty tree.
#pragma once

#include "native_managed_selection.h"
#include "native_profile_runtime.h"

namespace q4t::service::native::managed {
class LaunchAttempt {
 public:
  using Guard = Session::Guard;
  using Reader = std::function<profiles::Sample()>;
  static profiles::Sample ReadHost();

  LaunchAttempt(PublishedInputs& inputs, uint64_t previous_generation,
                profiles::Floors floors, bool memory_fault,
                Reader reader = ReadHost);
  LaunchAttempt(const LaunchAttempt&) = delete;
  LaunchAttempt& operator=(const LaunchAttempt&) = delete;

  // False may retain one deferred ticket. Poll with current device,
  // resource, stop and ownership checks. Only an explicit independent guard
  // can request a CUDA check. Call Close until the worker is gone on exit.
  bool Step(Session& session, const Guard& launch,
            const managed_limits::Migration& migration = {},
            const Guard& probe = {}, const Guard& checkpoint = {});
  bool Close();

  // A pending selection is informational. Only Step can spend the grant.
  const std::string& Target() const { return target_; }

 private:
  bool Prepare(const Guard& live);
  bool Fresh() const;
  profiles::Decision Recheck(const Guard& live);
  bool BeforeGrant(const Guard& live);

  PublishedInputs& inputs_;
  profiles::Runtime worker_;
  const uint64_t previous_;
  const profiles::Floors floors_;
  const bool memory_fault_;
  Reader read_;
  Json policy_;
  std::string target_;
  uint64_t prepared_at_ = 0, sampled_at_ = 0, generation_ = 0;
  const Session* owner_ = nullptr;
  bool closed_ = false;
};
}  // namespace q4t::service::native::managed
