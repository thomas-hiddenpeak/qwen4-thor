// Internal v28 model command builder. The selected release and the per-run
// policy have different lifetimes. Never persist a command or use this as a
// launch permit, and never return private arguments from the service CLI.
#pragma once

#include "native_state.h"

namespace q4t::service::native {
class ManagedModel {
 public:
  // Rebind the application directory and generation-specific policy at
  // the point of use. Neither the model nor the engine is caller supplied.
  std::vector<std::string> Arguments(const std::string& state,
                                     const std::string& client_policy,
                                     const std::string& digest) const;

 private:
  friend struct ManagedProfiles;
  ManagedModel() = default;
  ManagedV28 legacy_{};
  Settings backend_;
  Json application_;
  std::vector<std::string> options_;
};

struct ManagedProfiles {
  Json bindings;
  ManagedModel primary, light;

  static ManagedProfiles Read(const std::string& package,
                              const std::string& approved,
                              const std::string& model,
                              const std::string& state);

 private:
  ManagedProfiles() = default;
};
}  // namespace q4t::service::native
