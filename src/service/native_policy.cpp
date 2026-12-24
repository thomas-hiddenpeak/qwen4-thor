#include "native_state.h"

#include <filesystem>
#include <utility>

#include "q4t/server/client_policy.h"
#include "q4t/server/server_options.h"

namespace q4t::service::native {

std::string PolicyIdentity(const Settings& settings) {
  if (settings.policy_path.empty()) return {};
  std::error_code error;
  const auto path = std::filesystem::canonical(settings.policy_path, error);
  server::GatewayClientPolicy policy;
  Check(!error && path == settings.policy_path &&
            server::LoadGatewayClientPolicy(settings.policy_path, &policy).ok(),
        "invalid private client policy");
  const auto digest = policy.sha256;
  server::ClientAdmission clients;
  Check(clients.Configure(std::move(policy)).ok(), "invalid client policy");
  const auto& c = settings.capacity;
  // The implicit local profile always uses one model slot.
  const int inflight = c.IsNull() ? server::TextAdmissionLimit(1)
                                  : Integer(c, "max_inflight_requests");
  const int queued =
      c.IsNull() ? inflight - 1 : Integer(c, "max_queued_requests");
  Check(clients.FairCapacity(inflight, queued),
        "client policy exceeds fair queue capacity");
  return digest;
}

bool MatchesPolicy(const Settings& settings, const Json& config) {
  const auto* actual = config.Find("client_policy");
  return actual && actual->IsObject() && actual->GetBool("enabled") &&
         actual->GetString("profile") == "q4t-gateway-clients-v1" &&
         actual->GetString("sha256") == settings.policy_sha256 &&
         !settings.policy_sha256.empty();
}

}  // namespace q4t::service::native
