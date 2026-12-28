#include "container_tool_credentials.h"

#include <algorithm>

#include "responses_json.h"

namespace q4t::server {
const char* ContainerToolOptionsField(const io::Json& tool) {
  const auto type = tool.GetString("type");
  if (type == "code_interpreter") return "container";
  if (type == "shell") return "environment";
  return nullptr;
}

bool DomainSecretsMatchAllowlist(const io::Json& policy) {
  const auto* secrets = policy.GetArray("domain_secrets");
  if (!secrets) return true;
  const auto* domains = policy.GetArray("allowed_domains");
  return std::ranges::all_of(secrets->array, [&](const auto& secret) {
    const auto host = secret.GetString("domain");
    return !host.empty() && domains &&
           std::ranges::any_of(domains->array, [&](const auto& allowed) {
             return allowed.IsString() && allowed.str == host;
           });
  });
}

namespace {
using responses_detail::Field;
bool Take(io::Json& from, const char* name, io::Json* saved) {
  const auto* value = from.Find(name);
  if (!value) return false;
  if (saved) responses_detail::Set(saved, name, *value);
  std::erase_if(from.object,
                [&](const auto& entry) { return entry.first == name; });
  return true;
}

bool CleanTools(io::Json& tools, bool include_mcp, io::Json* saved = nullptr) {
  bool removed = false;
  for (size_t i = 0; i < tools.array.size(); ++i) {
    auto& tool = tools.array[i];
    const auto type = tool.GetString("type");
    io::Json fields, nested;
    if (saved) fields = responses_detail::Object();
    auto* values = saved ? &fields : nullptr;
    bool found = false;
    if (type == "namespace" && tool.GetArray("tools")) {
      if (saved) nested = responses_detail::Object();
      found = CleanTools(Field(tool, "tools"), include_mcp,
                         saved ? &nested : nullptr);
      if (found && saved)
        responses_detail::Set(&fields, "tools", std::move(nested));
    } else if (type == "mcp" && include_mcp) {
      found = Take(tool, "authorization", values);
      found |= Take(tool, "headers", values);
    } else if (const auto* field = ContainerToolOptionsField(tool);
               field && tool.Has(field) &&
               Field(tool, field).Has("network_policy")) {
      auto& policy = Field(Field(tool, field), "network_policy");
      const auto* grants = policy.Find("domain_secrets");
      if (grants && !grants->IsNull() &&
          !(grants->IsArray() && grants->array.empty()))
        found = Take(policy, "domain_secrets", values);
    }
    if (found && saved)
      responses_detail::Set(saved, std::to_string(i), std::move(fields));
    removed |= found;
  }
  return removed;
}

bool CleanItem(io::Json& item, bool include_mcp) {
  const auto type = item.GetString("type");
  return (type == "additional_tools" || type == "tool_search_output") &&
         item.GetArray("tools") &&
         CleanTools(Field(item, "tools"), include_mcp);
}
}  // namespace

bool RemovePrivateToolFields(io::Json& tools, io::Json* saved) {
  if (saved) *saved = responses_detail::Object();
  return CleanTools(tools, true, saved);
}

bool BindPrivateToolFields(io::Json& tools, const io::Json& saved) {
  if (!tools.IsArray() || !saved.IsObject()) return false;
  size_t matched = 0;
  for (size_t i = 0; i < tools.array.size(); ++i) {
    const auto* fields = saved.Find(std::to_string(i));
    if (!fields) continue;
    if (!fields->IsObject() || fields->object.empty()) return false;
    auto& tool = tools.array[i];
    for (const auto& [key, value] : fields->object) {
      if (key == "tools" && tool.GetString("type") == "namespace" &&
          tool.GetArray("tools")) {
        if (!BindPrivateToolFields(Field(tool, "tools"), value)) return false;
      } else if ((key == "headers" || key == "authorization") &&
                 tool.GetString("type") == "mcp") {
        responses_detail::Set(&tool, key, value);
      } else {
        const auto* field = ContainerToolOptionsField(tool);
        if (key != "domain_secrets" || !field || !tool.Has(field) ||
            !Field(tool, field).Has("network_policy"))
          return false;
        responses_detail::Set(&Field(Field(tool, field), "network_policy"), key,
                              value);
      }
    }
    ++matched;
  }
  return matched == saved.object.size();
}

bool RemovePrivateDiscoveryFields(io::Json& history) {
  bool removed = false;
  for (auto& item : history.array) removed |= CleanItem(item, true);
  return removed;
}

bool RemoveDiscoveredContainerSecrets(io::Json& item) {
  return CleanItem(item, false);
}

void RemoveContainerHistorySecrets(io::Json& history) {
  for (auto& item : history.array) RemoveDiscoveredContainerSecrets(item);
}

bool RemoveContainerToolSecrets(io::Json& request) {
  bool found =
      request.GetArray("tools") && CleanTools(Field(request, "tools"), false);
  if (request.GetArray("input"))
    for (auto& item : Field(request, "input").array)
      found |= RemoveDiscoveredContainerSecrets(item);
  return found;
}
}  // namespace q4t::server
