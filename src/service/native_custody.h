// One explicitly owned managed Guardian attempt in a dedicated process.
// An in-memory owner cannot be reconstructed from an on-disk witness.
#pragma once

#include <memory>

#include "native_deployment.h"
#include "native_outer.h"

namespace q4t::service::native::outer {
class Tree {
 public:
  // The caller supplies the already selected, verified deployment descriptor.
  // Recheck that binding while holding the deployment and instance locks.
  Tree(const std::string& path, const Json& descriptor,
       deployment::Mode mode = deployment::Mode::kPublished);
  ~Tree();
  Tree(const Tree&) = delete;
  Tree& operator=(const Tree&) = delete;

  // One attempt only. Never dispatch an old receipt or an external command.
  // The approved runtime sends its private bootstrap on Channel after Start.
  std::string Start(uint64_t expected_revision);
  int Channel() const;
  ProcessIdentity Identity() const;
  bool Recorded() const;
  bool Exited();
  void RequestStop();
  // Call after actual exit. Returns false while children remain. Timeout
  // leaves the owner and the charged attempt intact for continued cleanup.
  bool Drain(uint64_t term_ns = 30'000'000'000,
             uint64_t kill_ns = 5'000'000'000);
  Json Reconcile();

 private:
  class Owner;
  class Journals;
  std::unique_ptr<Owner> owner_;
};
}  // namespace q4t::service::native::outer
