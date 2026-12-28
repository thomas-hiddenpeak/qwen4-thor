// One managed Guardian owner, with at most one outstanding attempt.
// An in-memory owner cannot be reconstructed from an on-disk witness.
#pragma once

#include <functional>
#include <memory>
#include <optional>
#include <stdexcept>

#include "native_deployment.h"
#include "native_outer.h"

namespace q4t::service::native::outer {
class Tree {
 public:
  // The attempt is already charged. No bootstrap has been sent. A child
  // may still need reaping before the original owner retires the attempt.
  class DispatchFailed final : public std::runtime_error {
   public:
    DispatchFailed() : std::runtime_error("outer dispatch unconfirmed") {}
  };

  // The caller supplies the already selected, verified deployment descriptor.
  // Recheck that binding while holding the deployment and instance locks.
  Tree(const std::string& path, const Json& descriptor,
       deployment::Mode mode = deployment::Mode::kPublished);
  ~Tree();
  Tree(const Tree&) = delete;
  Tree& operator=(const Tree&) = delete;

  // One dispatch per attempt. Never reuse a receipt or an external command.
  // The approved runtime sends its private bootstrap on Channel after Start.
  // A foreground operator may set RUNNING once, under both revision fences.
  void Activate(uint64_t core, uint64_t outer);
  // A fresh owner needs proof of a previous boot or the original bound
  // empty service leaf. Resume may consume RUNNING but never writes it.
  Json Recover(uint64_t core, uint64_t outer, bool resume,
               const std::optional<Json>& domain = std::nullopt);
  // Finish only verified pending renames when read-only status is UNKNOWN.
  Json Replay();
  // A cross-boot cooldown may commit a new clock origin without a start.
  // The final guard runs only for an eligible ticket, before any debit.
  using BeforeCharge = std::function<bool()>;
  std::string Start(uint64_t expected_revision, int lease = -1,
                    uint64_t* deferred_revision = nullptr,
                    const Json* resource = nullptr,
                    const BeforeCharge& before_charge = {});
  static Json VerifyChild(const std::string& path, const std::string& service,
                          int root, ProcessIdentity parent,
                          const std::string& manifest);
  int Channel() const;
  ProcessIdentity Identity() const;
  bool Recorded() const;
  bool Exited();
  // Latch the operator's intent before signalling. True confirms a durable
  // STOPPED in the original journal. Cleanup is a separate condition.
  // While the Guardian is alive, continue supervision and retry after exit.
  bool RequestStop();
  // Call after actual exit. Returns false while children remain. Timeout
  // leaves the owner and the charged attempt intact for continued cleanup.
  bool Drain(uint64_t term_ns = 30'000'000'000,
             uint64_t kill_ns = 5'000'000'000);
  // The owner must survive an expired signal budget or a busy writer.
  // Keep polling through either condition and never dispatch until confirmed.
  enum class Cleanup { kPending, kProtected, kConfirmed };
  Cleanup PollDrain(bool stop, uint64_t term_ns = 30'000'000'000,
                    uint64_t kill_ns = 5'000'000'000);
  // After root exit or DispatchFailed. Only the original tree can finish.
  Cleanup PollRetire(bool stop, bool bootstrap_sent);
  Json Reconcile(bool bootstrap_sent);
  // Only after successful reconciliation. Retain both service locks. The
  // next Start must still pass the full cold-start policy and cooldown.
  void Rearm(uint64_t expected_revision);

 private:
  class Owner;
  class Journals;
  std::unique_ptr<Owner> owner_;
};
}  // namespace q4t::service::native::outer
