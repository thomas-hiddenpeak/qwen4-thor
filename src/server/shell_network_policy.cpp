#include "q4t/server/shell_network.h"

#include <algorithm>
#include <cstdio>
#include <set>

#include "file_fetch_internal.h"
#include "object_protocol.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/mcp_policy.h"

namespace q4t::server {
namespace {
using namespace object_detail;
Status Invalid() {
  return Status::Fail("Invalid hosted shell resource policy");
}
ObjectReply Denied() {
  return Error(403, "shell_network_denied",
               "This shell resource is outside the permitted scope");
}
}  // namespace

Json ShellResourceDescription() {
  return Object({{"profile", String("q4t-shell-resource-v1")},
                 {"method", String("GET")},
                 {"match", String("exact_uri")},
                 {"redirects", Boolean(false)},
                 {"max_reads_per_action", Number(kShellResourceReads)},
                 {"max_body_bytes", Number(kShellResourceBytes)}});
}

Status ParseShellNetworkPolicy(std::string_view raw,
                               ShellNetworkPolicy* output) {
  if (!output || raw.empty() || raw.size() > 65536) return Invalid();
  Json value;
  std::string unknown;
  if (!io::ParseJson(std::string(raw), &value, true,
                     {.max_depth = 6,
                      .max_values = 2048,
                      .max_string_bytes = 65536,
                      .reject_duplicate_keys = true}) ||
      !InputFields(value, {"version", "endpoint", "scopes", "fetch"},
                   &unknown) ||
      !value.Find("version") || !value.Find("version")->IsNumber() ||
      value.Find("version")->str != "1")
    return Invalid();
  ShellNetworkPolicy next;
  const auto* fetch = value.Find("fetch");
  if (fetch && !ParseFileFetchOptions(*fetch, &next.network).ok())
    return Invalid();
  if (fetch && ((fetch->Has("allow_http") && next.network.allow_http) ||
                (fetch->Has("max_redirects") && next.network.max_redirects)))
    return Invalid();
  next.network.allow_http = false;
  next.network.max_redirects = 0;
  next.endpoint = value.GetString("endpoint");
  file_detail::Url url;
  if (next.endpoint.find_first_of("?#") != std::string::npos ||
      !file_detail::ParseUrl(next.endpoint, &url) || !url.tls ||
      url.Text() != next.endpoint ||
      !file_detail::AllowedUrl(url, next.network))
    return Invalid();
  next.host = url.host;
  const auto* scopes = value.GetArray("scopes");
  if (!scopes || scopes->array.empty() || scopes->array.size() > 128)
    return Invalid();
  for (const auto& scope : scopes->array) {
    if (!scope.IsString() || scope.str.empty() || scope.str.size() > 256 ||
        scope.str == "*" ||
        !std::ranges::all_of(
            scope.str, [](unsigned char c) { return c >= 33 && c < 127; }) ||
        std::ranges::find(next.scopes, scope.str) != next.scopes.end())
      return Invalid();
    next.scopes.push_back(scope.str);
  }
  *output = std::move(next);
  return {};
}

Status LoadShellNetworkPolicy(const std::string& path,
                              ShellNetworkPolicy* output) {
  std::string contents;
  if (!ReadMcpPrivateConfig(path, &contents)) return Invalid();
  return ParseShellNetworkPolicy(contents, output);
}

int RunShellNetworkPolicyCheck(int argc, char** argv) {
  ShellNetworkPolicy policy;
  std::string raw;
  if (argc != 3 || !ReadMcpPrivateConfig(argv[2], &raw) ||
      !ParseShellNetworkPolicy(raw, &policy)) {
    std::fprintf(stderr,
                 "Expected a private, valid hosted shell resource policy\n");
    return 2;
  }
  auto result = Object({{"profile", String("q4t-shell-resource-v1")},
                        {"configured", Boolean(true)},
                        {"sha256", String(Digest(raw))},
                        {"request_override", Boolean(false)},
                        {"mode", String("allowlist")},
                        {"method", String("GET")},
                        {"endpoints", Number(1)}});
  std::puts(OutputJson(result).c_str());
  return 0;
}

ObjectReply CheckShellNetworkPolicy(const Json& network,
                                    const ShellNetworkPolicy* deployment) {
  if (network.GetString("type") == "disabled") return {};
  if (network.GetString("type") != "allowlist" || !deployment)
    return Error(503, "shell_network_policy_unavailable",
                 "Hosted shell networking is unavailable");
  const auto* hosts = network.GetArray("allowed_domains");
  if (!hosts || !std::ranges::all_of(hosts->array, [&](const Json& name) {
        return name.IsString() && name.str == deployment->host;
      }))
    return Denied();
  return {};
}

ObjectReply ValidateShellResourceCredentials(
    const Json& secrets, const ShellNetworkPolicy& deployment) {
  if (!secrets.IsArray() || secrets.array.size() > 64)
    return Error(400, "shell_credential_invalid",
                 "Invalid shell credential count");
  const auto letter = [](unsigned char c) {
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
  };
  std::set<std::string> names;
  for (const auto& secret : secrets.array) {
    const auto name = secret.GetString("name");
    const auto* value = secret.Find("value");
    if (name.empty() || name.size() > 128 || !letter(name[0]) ||
        !std::ranges::all_of(name,
                             [&](unsigned char c) {
                               return letter(c) || (c >= '0' && c <= '9');
                             }) ||
        name == "HOME" || name == "PATH" || name == "PWD" || name == "IFS" ||
        name == "__proto__" || !names.insert(name).second ||
        secret.GetString("domain") != deployment.host || !value ||
        !value->IsString() || value->str.empty() || value->str.size() > 4096 ||
        !std::ranges::all_of(
            value->str, [](unsigned char c) { return c >= 33 && c <= 126; }))
      return Error(400, "shell_credential_invalid",
                   "Invalid shell credential binding");
  }
  return {};
}

ObjectReply AuthorizeShellResource(const ShellNetworkPolicy& deployment,
                                   std::string_view scope,
                                   std::string_view url) {
  if (url != deployment.endpoint ||
      std::ranges::find(deployment.scopes, scope) == deployment.scopes.end())
    return Denied();
  return {};
}
}  // namespace q4t::server
