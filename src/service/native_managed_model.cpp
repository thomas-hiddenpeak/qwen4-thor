#include "native_managed_model.h"

#include <filesystem>

#include "native_access.h"
#include "q4t/server/server_options.h"

namespace q4t::service::native {
std::vector<std::string> ManagedModel::Arguments(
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

  auto args = ModelArguments(settings, &legacy_);
  args.insert(args.end(), options_.begin(), options_.end());
  std::vector<std::string_view> flags(args.begin() + 2, args.end());
  server::ServerOptions parsed;
  Check(server::ParseServerOptions(flags, &parsed).ok(),
        "invalid managed serve arguments");
  return args;
}
}  // namespace q4t::service::native
