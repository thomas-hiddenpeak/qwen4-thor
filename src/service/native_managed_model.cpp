#include "native_managed_model.h"

#include <filesystem>

#include "native_access.h"
#include "native_selection.h"
#include "q4t/server/client_policy.h"
#include "q4t/server/server_options.h"

namespace q4t::service::native {
managed::FaultKeys managed::FaultKeys::From(const std::string& binary,
                                            const Json& assets,
                                            const Json& settings) {
  Check(AccessHash(binary) && settings.IsObject(), "invalid fault identity");
  const auto key = [&](const char* cause) {
    return Digest(profiles::Canonical(w::Object({
        {"binary", w::String(binary)},
        {"assets", assets},
        {"configuration", settings},
        {"cause", w::String(cause)},
    })));
  };
  return {binary, key("PLE_UNAVAILABLE"), key("CUDA_CONTEXT"),
          key("UNKNOWN_MODEL_EXIT"), key("EXECUTION_DEADLINE")};
}

std::string ManagedModel::PolicyBytes(const std::string& token) const {
  Check(AccessHash(token) && token != std::string(64, '0') &&
            Digest(token) != original_token_hash_,
        "expected a fresh managed credential");
  auto policy = policy_;
  policy.object.emplace_back("gateway_token", w::String(token));
  auto bytes = profiles::Canonical(policy) + '\n';
  Check(bytes.size() <= server::kClientPolicyBytes,
        "managed client policy too large");
  return bytes;
}

std::vector<std::string> ManagedModel::Arguments(
    const std::string& state, const std::string& client_policy,
    const std::string& token) const {
  return Compile(state, client_policy, Digest(PolicyBytes(token)));
}

std::vector<std::string> ManagedModel::Compile(
    const std::string& state, const std::string& client_policy,
    const std::string& digest) const {
  const std::filesystem::path root(state);
  Check(root.is_absolute() && root.has_filename() &&
            root.lexically_normal().string() == state &&
            state.find('\0') == state.npos && state.size() <= 4096 &&
            !backend_.engine.empty() && AccessHash(backend_.engine_hash) &&
            !client_policy.empty() && client_policy.size() <= 4096 &&
            client_policy.find('\0') == client_policy.npos &&
            AccessHash(digest),
        "invalid managed model binding");
  auto settings = backend_;
  settings.directory = state;
  settings.policy_path = client_policy;
  settings.policy_sha256 = digest;
  Check(PolicyIdentity(settings) == digest, "managed client policy changed");
  if (!application_.IsNull())
    settings.application = NormalizeApplication(application_, state);
  // v30 binds the lease and storage layout after resolving the deployment.
  // Both the environment default (HOME=state) and the empty application
  // directory default live under state. Repeat this before each generation.
  if (!settings.lease.empty()) CheckModelPlacement(settings);

  auto args = ModelArguments(settings, &legacy_);
  args.insert(args.end(), options_.begin(), options_.end());
  // Apply the packaged exec barrier budget including argv terminators.
  Check(args.size() <= 256, "too many managed arguments");
  size_t bytes = 0;
  for (const auto& arg : args) {
    Check(arg.size() <= 4096 && arg.find('\0') == arg.npos,
          "invalid managed argument");
    bytes += arg.size() + 1;
  }
  Check(bytes <= 65536, "managed argument list too large");
  std::vector<std::string_view> flags(args.begin() + 2, args.end());
  server::ServerOptions parsed;
  Check(server::ParseServerOptions(flags, &parsed).ok(),
        "invalid managed serve arguments");
  return args;
}
}  // namespace q4t::service::native
