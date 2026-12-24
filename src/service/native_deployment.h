// A read lease on an existing registration. Never publish, repair a journal,
// grant device access or start a process from an inspection result.
#pragma once

#include <memory>

#include "native_selection.h"

namespace q4t::service::native::deployment {
void Descriptor(const Json& value, const std::string& service);
void Stable(const Json& policy, const std::string& service, bool publication);

// The caller pins the service root. Locks, marker identities and generation
// checks stay live until the end of the operation. No long-lived reader in
// the running controller.
// Selected by trusted configuration. Never infer a private deployment
// from missing, incomplete or unreadable publication files.
enum class Mode { kPublished, kDeploymentOnly, kOriginal };

// A live operator retains both top-level leases. The original runtime
// needs its inner deployment writer during exit and reconciliation.
enum class Hold { kAll, kLiveControl };

class View {
 public:
  View(const std::string& path, int pinned_root, const std::string& service,
       const std::string& package, const std::string& approved, Mode mode,
       Hold hold = Hold::kAll);
  ~View();
  Json Verify() const;

 private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

class Generation {
 public:
  Generation(const std::string& state, int root, const Json& descriptor,
             const Json& publication);
  ~Generation();
  void Verify() const;

 private:
  class Files;
  std::unique_ptr<Files> files_;
};
}  // namespace q4t::service::native::deployment
