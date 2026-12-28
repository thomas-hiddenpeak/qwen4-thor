#include "shell_authority.h"

#include <algorithm>
#include <set>

#include "container_tool_credentials.h"
#include "object_protocol.h"
#include "q4t/server/responses_python.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_tool_search.h"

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
    const auto* options = ContainerToolOptionsField(tool);
    if (!options || !tool.Has(options)) continue;
    const bool shell = tool.GetString("type") == "shell";
    auto& env = Field(tool, options);
    if (!env.Has("network_policy")) continue;
    auto& network = Field(env, "network_policy");
    if (network.IsNull()) continue;
    const auto at =
        (path.empty() ? "tools[" : path + ".tools[") + std::to_string(i) + "]";
    ChatPlanError error;
    auto valid =
        shell ? ValidateHostedShellEnvironment(env, &error, at + ".environment")
              : ValidatePythonTool(tool, &error, at);
    if (!valid) {
      valid = ResponsesCallerError(owner, path, &error, std::move(valid));
      auto failed = Error(error.http_status, error.code, valid.message());
      failed.value = Object({{"param", String(error.param)}});
      return failed;
    }
    const auto* secrets = network.GetArray("domain_secrets");
    const auto* domains = network.GetArray("allowed_domains");
    if (authority && shell && network.GetString("type") == "allowlist" &&
        domains && !domains->array.empty()) {
      auto allowed = CheckShellNetworkPolicy(network, deployment);
      if (allowed.ok())
        allowed = AuthorizeShellResource(*deployment, access.scope,
                                         deployment->endpoint);
      if (!allowed.ok()) {
        allowed.value = Object({{"param", String(at + ".environment")}});
        return allowed;
      }
    }
    Json values;
    if (secrets && !secrets->array.empty()) {
      if (!DomainSecretsMatchAllowlist(network)) {
        auto reply =
            Error(400, shell ? "shell_credential_invalid" : "invalid_container",
                  "Secret domain must be in allowed_domains");
        reply.value =
            Object({{"param", String(at + "." + options +
                                     ".network_policy.domain_secrets")}});
        return reply;
      }
      if (authority && shell) {
        if (!deployment)
          return Error(400, "shell_credential_invalid",
                       "Invalid shell credential domain");
        auto bound = ValidateShellResourceCredentials(*secrets, *deployment);
        if (!bound.ok()) return bound;
      }
      if (authority) values = *secrets;
      std::erase_if(network.object, [](const auto& field) {
        return field.first == "domain_secrets";
      });
    }
    if (!authority) continue;
    std::string key;
    if (!InputValueIdentity(tool, &key))
      return Error(400,
                   shell ? "shell_credential_invalid" : "invalid_container",
                   "Invalid container tool declaration");
    if (values.IsNull()) unbound->insert(key);
    if (unbound->contains(key)) {
      if (authority->Has(key) || !values.IsNull())
        return Error(400,
                     shell ? "shell_credential_conflict"
                           : "container_credential_conflict",
                     "Ambiguous container tool credential binding");
      continue;
    }
    if (const auto* previous = authority->Find(key)) {
      if (OutputJson(*previous) != OutputJson(values))
        return Error(400,
                     shell ? "shell_credential_conflict"
                           : "container_credential_conflict",
                     "Ambiguous container tool credential binding");
    } else {
      Set(authority, key, std::move(values));
    }
  }
  return {};
}
}  // namespace

ObjectReply CaptureContainerToolAuthority(Json& request,
                                          const ShellNetworkPolicy* deployment,
                                          const StateAccess& access,
                                          Json* authority) {
  if (authority) *authority = Object();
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
  if (authority && !authority->object.empty() &&
      OutputJson(*authority).size() > (64 << 10))
    return Error(413, "shell_credential_capacity",
                 "Container tool credential capacity exceeded");
  return {};
}

const Json* ContainerToolCredentials(const Json& declaration,
                                     const Json& authority) {
  if (authority.object.empty()) return nullptr;
  std::string key;
  return InputValueIdentity(declaration, &key) ? authority.Find(key) : nullptr;
}
Json BoundContainerToolOptions(const Json& declaration, const Json& authority) {
  const auto* field = ContainerToolOptionsField(declaration);
  if (!field) return {};
  const auto* value = declaration.Find(field);
  auto env = value && !value->IsNull()
                 ? *value
                 : Object({{"type", String("container_auto")}});
  if (declaration.GetString("type") == "code_interpreter")
    NormalizePythonContainerOptions(&env);
  if (const auto* secrets = ContainerToolCredentials(declaration, authority);
      secrets && env.Has("network_policy"))
    Set(&Field(env, "network_policy"), "domain_secrets", *secrets);
  return env;
}
}  // namespace q4t::server
