#include "shell_credentials.h"

#include <algorithm>

#include "responses_json.h"

namespace q4t::server {
namespace {
using responses_detail::Field;
bool RemoveFromTools(io::Json& owner) {
  if (!owner.GetArray("tools")) return false;
  bool found = false;
  for (auto& tool : Field(owner, "tools").array) {
    const auto type = tool.GetString("type");
    if (type == "namespace") found |= RemoveFromTools(tool);
    if (type != "shell" || !tool.Has("environment")) continue;
    auto& env = Field(tool, "environment");
    if (!env.Has("network_policy")) continue;
    auto& policy = Field(env, "network_policy");
    found |= std::erase_if(policy.object, [](const auto& entry) {
               return entry.first == "domain_secrets" &&
                      !entry.second.IsNull() &&
                      !(entry.second.IsArray() && entry.second.array.empty());
             }) != 0;
  }
  return found;
}
}  // namespace

bool RemoveDiscoveredShellSecrets(io::Json& item) {
  const auto type = item.GetString("type");
  return (type == "additional_tools" || type == "tool_search_output") &&
         RemoveFromTools(item);
}

void RemoveShellHistorySecrets(io::Json& history) {
  for (auto& item : history.array) RemoveDiscoveredShellSecrets(item);
}

bool RemoveShellDomainSecrets(io::Json& request) {
  bool found = RemoveFromTools(request);
  if (request.GetArray("input"))
    for (auto& item : Field(request, "input").array)
      found |= RemoveDiscoveredShellSecrets(item);
  return found;
}
}  // namespace q4t::server
