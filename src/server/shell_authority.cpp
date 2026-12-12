#include "shell_authority.h"

#include <algorithm>
#include <set>

#include "object_protocol.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/responses_item_shape.h"

namespace q4t::server {
namespace {
using namespace object_detail;
ObjectReply Capture(Json& owner, const std::string& path,
                    const ShellNetworkPolicy* deployment,
                    const StateAccess& access, Json* authority,
                    std::set<std::string>* unbound) {
  if (!owner.GetArray("tools")) return {};
  auto& tools = Field(owner, "tools").array;
  for (size_t i = 0; i < tools.size(); ++i) {
    auto& tool = tools[i];
    if (tool.GetString("type") != "shell" || !tool.Has("environment")) continue;
    auto& env = Field(tool, "environment");
    if (!env.Has("network_policy")) continue;
    auto& network = Field(env, "network_policy");
    if (network.IsNull()) continue;
    const auto at = (path.empty() ? "tools[" : path + ".tools[") +
                    std::to_string(i) + "].environment";
    ChatPlanError error;
    auto valid = ValidateHostedShellEnvironment(env, &error, at);
    if (!valid) {
      auto failed = Error(error.http_status, error.code, valid.message());
      failed.value = Object({{"param", String(error.param)}});
      return failed;
    }
    const auto* secrets = network.GetArray("domain_secrets");
    const auto* domains = network.GetArray("allowed_domains");
    if (network.GetString("type") == "allowlist" && domains &&
        !domains->array.empty()) {
      auto allowed = CheckShellNetworkPolicy(network, deployment);
      if (allowed.ok())
        allowed = AuthorizeShellResource(*deployment, access.scope,
                                         deployment->endpoint);
      if (!allowed.ok()) return allowed;
    }
    Json values;
    if (secrets && !secrets->array.empty()) {
      if (!deployment || !domains || domains->array.empty())
        return Error(400, "shell_credential_invalid",
                     "Invalid shell credential domain");
      auto valid = ValidateShellResourceCredentials(*secrets, *deployment);
      if (!valid.ok()) return valid;
      values = *secrets;
      std::erase_if(network.object, [](const auto& field) {
        return field.first == "domain_secrets";
      });
    }
    std::string key;
    if (!InputValueIdentity(tool, &key))
      return Error(400, "shell_credential_invalid",
                   "Invalid shell declaration");
    if (values.IsNull()) unbound->insert(key);
    if (unbound->contains(key)) {
      if (authority->Has(key) || !values.IsNull())
        return Error(400, "shell_credential_conflict",
                     "Ambiguous shell credential binding");
      continue;
    }
    if (const auto* previous = authority->Find(key)) {
      if (OutputJson(*previous) != OutputJson(values))
        return Error(400, "shell_credential_conflict",
                     "Ambiguous shell credential binding");
    } else {
      Set(authority, key, std::move(values));
    }
  }
  return {};
}
}  // namespace

ObjectReply CaptureShellAuthority(Json& request,
                                  const ShellNetworkPolicy* deployment,
                                  const StateAccess& access, Json* authority) {
  *authority = Object();
  std::set<std::string> unbound;
  auto result = Capture(request, "", deployment, access, authority, &unbound);
  if (!result.ok()) return result;
  if (request.GetArray("input")) {
    auto& input = Field(request, "input").array;
    for (size_t i = 0; i < input.size(); ++i) {
      const auto type = input[i].GetString("type");
      if (type != "additional_tools" && type != "tool_search_output") continue;
      result = Capture(input[i], "input[" + std::to_string(i) + "]", deployment,
                       access, authority, &unbound);
      if (!result.ok()) return result;
    }
  }
  if (!authority->object.empty() && OutputJson(*authority).size() > (64 << 10))
    return Error(413, "shell_credential_capacity",
                 "Shell credential capacity exceeded");
  return {};
}

const Json* ShellToolCredentials(const Json& declaration,
                                 const Json& authority) {
  if (authority.object.empty()) return nullptr;
  std::string key;
  return InputValueIdentity(declaration, &key) ? authority.Find(key) : nullptr;
}
Json ShellExecutionEnvironment(const Json& declaration, const Json& authority) {
  const auto* value = declaration.Find("environment");
  auto env = value && !value->IsNull()
                 ? *value
                 : Object({{"type", String("container_auto")}});
  if (const auto* secrets = ShellToolCredentials(declaration, authority);
      secrets && env.Has("network_policy"))
    Set(&Field(env, "network_policy"), "domain_secrets", *secrets);
  return env;
}
}  // namespace q4t::server
