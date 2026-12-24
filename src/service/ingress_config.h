// Shared native and packaged ingress configuration. No I/O or TLS loading.
#pragma once

#include <stdexcept>
#include <string>
#include <vector>

#include "q4t/server/client_identity.h"
#include "q4t/server/file_limits.h"
#include "q4t/server/request_limits.h"
#include "q4t/service/guardian_wire.h"
#include "q4t/service/ingress_address.h"
#include "q4t/service/ingress_cors.h"
#include "q4t/service/ingress_credentials.h"
#include "q4t/service/ingress_proxy.h"

namespace q4t::service::ingress {
struct Client {
  std::string id;
  std::string key;
};

class ManagedGateway;
struct Config {
  ManagedGateway* managed = nullptr;
  ProcessIdentity parent;
  std::string address;
  std::string host;
  std::string listen;
  bool tls = false;
  bool access_deferred = false;
  TlsFiles credentials;
  Cors cors;
  HttpPolicy http;
  int port = 0;
  int backend = 0;
  int operations = 0;
  int global_inflight = 0;
  int client_inflight = 0;
  int rps = 0;
  int burst = 0;
  int idle_seconds = 0;
  size_t body_bytes = 0;
  size_t file_body_bytes = 0;
  std::vector<Network> networks;
  std::vector<Client> clients;
};

namespace config_detail {
inline void Require(bool ok) {
  if (!ok) throw std::runtime_error("invalid ingress configuration");
}

inline uint64_t Number(const io::Json& value, const char* key, uint64_t lower,
                       uint64_t upper) {
  uint64_t number = 0;
  Require(wire::GetUnsigned(value, key, &number).ok() && number >= lower &&
          number <= upper);
  return number;
}

inline std::string Text(const io::Json& value, const char* key, size_t limit) {
  const auto* member = value.Find(key);
  Require(member && member->IsString() && !member->str.empty() &&
          member->str.size() <= limit);
  return member->str;
}

}  // namespace config_detail

inline Config DecodeConfig(const io::Json& root) {
  using config_detail::Number;
  using config_detail::Require;
  using config_detail::Text;
  const auto root_version = Number(root, "version", 1, 3);
  Require(
      root_version == 1
          ? wire::HasKeys(root, {"version", "parent_pid", "parent_start_ticks",
                                 "address", "policy"})
      : root_version == 2
          ? wire::HasKeys(root, {"version", "parent_pid", "parent_start_ticks",
                                 "address", "policy", "tls", "tls_lease"})
          : wire::HasKeys(
                root, {"version", "parent_pid", "parent_start_ticks", "address",
                       "policy", "tls", "tls_lease", "access_deferred"}));
  Config config;
  if (root_version == 3) {
    const auto* deferred = root.Find("access_deferred");
    Require(deferred && deferred->IsBool() && deferred->boolean);
    config.access_deferred = true;
  }
  config.parent.pid =
      static_cast<pid_t>(Number(root, "parent_pid", 2, INT32_MAX));
  config.parent.start_ticks = Number(root, "parent_start_ticks", 1, INT64_MAX);
  config.address = Text(root, "address", 100);
  for (unsigned char c : config.address)
    Require((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-');
  const auto& policy = *root.Find("policy");
  const auto version = Number(policy, "version", 2, 5);
  Require(
      version == 2
          ? wire::HasKeys(
                policy, {"version", "listen_host", "listen_port", "server_name",
                         "upstream_port", "upstream_operations_port", "clients",
                         "allowed_client_cidrs", "per_client_inflight",
                         "global_inflight", "per_client_rps", "burst",
                         "body_bytes", "upstream_idle_seconds"})
      : version == 3
          ? wire::HasKeys(
                policy, {"version", "listen_host", "listen_port", "server_name",
                         "upstream_port", "upstream_operations_port", "clients",
                         "allowed_client_cidrs", "per_client_inflight",
                         "global_inflight", "per_client_rps", "burst",
                         "body_bytes", "upstream_idle_seconds", "cors"})
      : version == 4
          ? wire::HasKeys(
                policy, {"version", "listen_host", "listen_port", "server_name",
                         "upstream_port", "upstream_operations_port", "clients",
                         "allowed_client_cidrs", "per_client_inflight",
                         "global_inflight", "per_client_rps", "burst",
                         "body_bytes", "upstream_idle_seconds", "cors", "http"})
          : wire::HasKeys(
                policy,
                {"version", "listen_host", "listen_port", "server_name",
                 "upstream_port", "upstream_operations_port", "clients",
                 "allowed_client_cidrs", "per_client_inflight",
                 "global_inflight", "per_client_rps", "burst", "body_bytes",
                 "upstream_idle_seconds", "cors", "http", "file_body_bytes"}));
  config.listen = Text(policy, "listen_host", 45);
  const auto listen = Address::Parse(config.listen);
  Require(listen.family != AF_UNSPEC);
  config.host = Text(policy, "server_name", 253);
  for (unsigned char c : config.host)
    Require((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' ||
            c == '.' || (version >= 3 && c == ':'));
  if (version >= 3) {
    const auto* cors = policy.Find("cors");
    Require(cors && (cors->IsNull() || config.cors.Load(*cors)));
  }
  if (version >= 4) Require(config.http.Load(*policy.Find("http")));
  if (root_version >= 2) {
    const auto* tls = root.Find("tls");
    Require(tls != nullptr);
    config.tls = !tls->IsNull();
    if (config.tls) {
      Require(wire::HasKeys(*tls, {"certificate", "key", "ca",
                                   "require_client_certificate"}) ||
              wire::HasKeys(*tls, {"certificate", "key", "ca", "crl",
                                   "require_client_certificate"}));
      config.credentials.certificate = Text(*tls, "certificate", 4096);
      config.credentials.key = Text(*tls, "key", 4096);
      const auto* ca = tls->Find("ca");
      const auto* mtls = tls->Find("require_client_certificate");
      Require(ca && ca->IsString() && ca->str.size() <= 4096 && mtls &&
              mtls->IsBool());
      config.credentials.ca = ca->str;
      config.credentials.client_certificate = mtls->boolean;
      const auto* crl = tls->Find("crl");
      if (crl) {
        Require(crl->IsString() && crl->str.size() <= 4096);
        config.credentials.crl = crl->str;
        Require(crl->str.empty() || config.credentials.client_certificate);
      }
      Require(config.credentials.client_certificate == !ca->str.empty());
      for (const auto* path :
           {&config.credentials.certificate, &config.credentials.key,
            &config.credentials.ca, &config.credentials.crl})
        Require(path->empty() || (path->front() == '/' &&
                                  path->find('\0') == std::string::npos));
      config.credentials.lease = Text(root, "tls_lease", 100);
      config.credentials.name = config.host;
    }
  }
  Require(config.tls || config.listen == "127.0.0.1" || config.listen == "::1");
  config.port = Number(policy, "listen_port", 1024, 65535);
  config.backend = Number(policy, "upstream_port", 1024, 65535);
  config.operations = Number(policy, "upstream_operations_port", 1024, 65535);
  Require(config.port != config.backend && config.port != config.operations &&
          config.backend != config.operations);
  config.global_inflight = Number(policy, "global_inflight", 1, 8);
  config.client_inflight =
      Number(policy, "per_client_inflight", 1, config.global_inflight);
  config.rps = Number(policy, "per_client_rps", 1, 100);
  config.burst = Number(policy, "burst", 1, 128);
  config.body_bytes =
      Number(policy, "body_bytes", 1024, server::kChatBodyBytes);
  config.file_body_bytes = version >= 5 ? Number(policy, "file_body_bytes",
                                                 1024, server::kFileWireBytes)
                                        : config.body_bytes;
  config.idle_seconds = Number(policy, "upstream_idle_seconds", 10, 3600);
  const auto* networks = policy.GetArray("allowed_client_cidrs");
  Require(networks && !networks->array.empty() && networks->array.size() <= 32);
  for (const auto& network : networks->array) {
    Require(network.IsString());
    Network parsed;
    Require(parsed.Parse(network.str));
    config.networks.push_back(parsed);
  }
  const auto* clients = policy.GetArray("clients");
  Require(clients && !clients->array.empty() && clients->array.size() <= 64);
  for (const auto& value : clients->array) {
    Require(wire::HasKeys(value, {"id", "api_key"}));
    Client client{Text(value, "id", 32), Text(value, "api_key", 128)};
    Require(server::ValidClientId(client.id) && client.key.size() >= 32);
    for (unsigned char c : client.key)
      Require((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
              (c >= '0' && c <= '9') || c == '-' || c == '_');
    for (const auto& prior : config.clients)
      Require(prior.id != client.id && prior.key != client.key);
    config.clients.push_back(std::move(client));
  }
  return config;
}

}  // namespace q4t::service::ingress
