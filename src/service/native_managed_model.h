// Internal v28 model command builder. The selected release and the per-run
// policy have different lifetimes. Never persist a command or use this as a
// launch permit, and never return private arguments from the service CLI.
#pragma once

#include "native_state.h"

namespace q4t::service::native {
namespace registration {
struct Bundle;
}
namespace managed {
class Inputs;
struct ProbeImage {
  std::string path, sha256;
};
// v28 hashes the engine settings after selecting the runtime profile.
struct FaultKeys {
  std::string engine, ple, cuda, unknown, deadline;
  static FaultKeys From(const std::string& binary, const Json& assets,
                        const Json& settings);
};
}  // namespace managed
class ManagedModel {
 public:
  // Only the per-generation credential may replace the sealed identity.
  // Later live quota revisions travel over the separate admin channel.
  std::string PolicyBytes(const std::string& token) const;
  std::vector<std::string> Arguments(const std::string& state,
                                     const std::string& client_policy,
                                     const std::string& token) const;

 private:
  friend struct ManagedProfiles;
  friend class managed::Inputs;
  ManagedModel() = default;
  std::vector<std::string> Compile(const std::string& state,
                                   const std::string& client_policy,
                                   const std::string& digest) const;
  Json policy_;
  managed::FaultKeys faults_;
  std::string original_token_hash_;
  ManagedV28 legacy_{};
  Settings backend_;
  Json application_;
  std::vector<std::string> options_;
};

struct ManagedProfiles {
  Json bindings;
  ManagedModel primary, light;

  enum class Actor { kInspect, kDispatcher, kGuardian };
  static std::string ProcessLease(const std::string& package,
                                  const std::string& approved,
                                  Actor actor = Actor::kInspect);
  static ManagedProfiles Read(const std::string& package,
                              const std::string& approved,
                              const std::string& model,
                              const std::string& state,
                              const Json& offline_models = {});

 private:
  friend class managed::Inputs;
  friend struct registration::Bundle;
  static ManagedProfiles Inspect(const std::string& package,
                                 const std::string& approved,
                                 const std::string& model,
                                 const std::string& state,
                                 const Json& offline_models, bool retired);
  managed::ProbeImage probe_;
  Json content_;
  std::string capabilities_;
  unsigned interruption_ = 0;
  ManagedProfiles() = default;
  Json Gateway(const std::string& package) const;
};
}  // namespace q4t::service::native
