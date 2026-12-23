// Stable q4t HTTP entrypoint. Its failure/restart never owns the model lease.
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <cstdio>
#include <iterator>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "q4t/server/client_identity.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/voice_request.h"
#include "q4t/server/file_limits.h"
#include "q4t/server/http_listener.h"
#include "q4t/server/http_request.h"
#include "q4t/server/websocket.h"
#include "q4t/server/model_catalog.h"
#include "q4t/server/request_limits.h"
#include "q4t/service/guardian_wire.h"
#include "q4t/service/ingress_access_admin.h"
#include "q4t/service/ingress_address.h"
#include "q4t/service/ingress_admin.h"
#include "q4t/service/ingress_cors.h"
#include "q4t/service/ingress_credentials.h"
#include "q4t/service/ingress_transport.h"
#include "q4t/service/ingress_websocket.h"
#include "q4t/server/websocket_protocol.h"
#include "q4t/service/ingress_proxy.h"

namespace q4t::service::ingress {
namespace {
using namespace std::chrono_literals;
std::atomic<bool> reload_credentials{false};

void Require(bool ok) {
  if (!ok) throw std::runtime_error("invalid ingress configuration");
}

uint64_t Number(const io::Json& value, const char* key, uint64_t lower,
                uint64_t upper) {
  uint64_t number = 0;
  Require(wire::GetUnsigned(value, key, &number).ok() && number >= lower &&
          number <= upper);
  return number;
}

std::string Text(const io::Json& value, const char* key, size_t limit) {
  const auto* member = value.Find(key);
  Require(member && member->IsString() && !member->str.empty() &&
          member->str.size() <= limit);
  return member->str;
}

struct Client {
  std::string id;
  std::string key;
};

struct Config {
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

Config Load(const char* path) {
  OwnedFd fd(::open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC));
  struct stat info {};
  Require(fd.Get() >= 0 && ::fstat(fd.Get(), &info) == 0 &&
          S_ISREG(info.st_mode) && info.st_uid == ::geteuid() &&
          !(info.st_mode & 0077) && info.st_size > 0 &&
          info.st_size <= static_cast<off_t>(wire::kMaxFrame));
  std::string raw;
  std::array<char, 4096> buffer{};
  for (;;) {
    const ssize_t n = ::read(fd.Get(), buffer.data(), buffer.size());
    if (n < 0 && errno == EINTR) continue;
    Require(n >= 0);
    if (!n) break;
    raw.append(buffer.data(), static_cast<size_t>(n));
    Require(raw.size() <= wire::kMaxFrame);
  }
  io::Json root;
  Require(wire::Parse(raw, &root).ok());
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
        Require(path->empty() || path->front() == '/');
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

bool HostMatches(std::string_view host, const std::string& expected) {
  size_t colon = host.find(':');
  if (host.starts_with("[")) {
    const auto close = host.find(']');
    if (close == host.npos || close < 2 ||
        Address::Parse(std::string(host.substr(1, close - 1))).family !=
            AF_INET6)
      return false;
    if (close + 1 != host.size() && host[close + 1] != ':') return false;
    colon = close + 1 == host.size() ? host.npos : close + 1;
  }
  if (colon != host.npos) {
    const auto port = host.substr(colon + 1);
    unsigned value = 0;
    const auto result =
        std::from_chars(port.data(), port.data() + port.size(), value);
    if (port.empty() || result.ec != std::errc{} ||
        result.ptr != port.data() + port.size() || value == 0 || value > 65535)
      return false;
    host = host.substr(0, colon);
  }
  if (host.starts_with("[")) host = host.substr(1, host.size() - 2);
  const auto literal = Address::Parse(expected);
  if (literal.family != AF_UNSPEC) {
    const auto parsed = Address::Parse(std::string(host));
    return literal.family == parsed.family && literal.bytes == parsed.bytes;
  }
  if (host.size() != expected.size()) return false;
  for (size_t i = 0; i < host.size(); ++i) {
    char c = host[i];
    if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    if (c != expected[i]) return false;
  }
  return true;
}

struct Usage {
  int active[7] = {};
  double tokens[7] = {};
  Clock::time_point updated[7] = {Clock::now(), Clock::now(), Clock::now(),
                                  Clock::now(), Clock::now(), Clock::now(), Clock::now()};
};

class Capacity {
 public:
  explicit Capacity(const Config& config)
      : config_(config), usage_(kAccessClients) {
    for (auto& used : usage_) {
      used.tokens[0] = config.burst + 1;
      used.tokens[1] = 21;
      used.tokens[2] = used.tokens[3] = used.tokens[4] = used.tokens[5] = used.tokens[6] = 21;
    }
  }
  bool Acquire(size_t client, bool control, bool cancel, bool tunnel_poll,
               bool tunnel_response, bool websocket, bool sideband) {
    std::lock_guard guard(mutex_);
    const size_t lane = sideband ? 6 : websocket       ? 5
                        : tunnel_response ? 4
                        : tunnel_poll   ? 3
                        : cancel        ? 2
                        : control       ? 1
                                        : 0;
    const bool auxiliary = tunnel_poll || tunnel_response || websocket || sideband;
    auto& used = usage_[client];
    const auto now = Clock::now();
    const double elapsed =
        std::chrono::duration<double>(now - used.updated[lane]).count();
    used.updated[lane] = now;
    used.tokens[lane] = std::min<double>(
        control || auxiliary ? 21 : config_.burst + 1,
        used.tokens[lane] +
            elapsed * (control || auxiliary ? 10 : config_.rps));
    if (used.active[lane] >= (sideband ? 2 : websocket         ? 1
                              : tunnel_poll      ? 1
                              : tunnel_response ? 2
                              : cancel          ? 1
                              : control         ? 4
                                                : config_.client_inflight) ||
        active_[lane] >= (auxiliary ? 4
                          : cancel  ? 4
                          : control ? 8
                                    : config_.global_inflight) ||
        used.tokens[lane] < 1)
      return false;
    ++used.active[lane];
    ++active_[lane];
    used.tokens[lane] -= 1;
    return true;
  }
  void Release(size_t client, bool control, bool cancel, bool tunnel_poll,
               bool tunnel_response, bool websocket, bool sideband) {
    std::lock_guard guard(mutex_);
    const auto lane = sideband ? 6 : websocket       ? 5
                      : tunnel_response ? 4
                      : tunnel_poll   ? 3
                      : cancel        ? 2
                      : control       ? 1
                                      : 0;
    --usage_[client].active[lane];
    --active_[lane];
  }

 private:
  const Config& config_;
  std::mutex mutex_;
  std::vector<Usage> usage_;
  int active_[7] = {};
};

struct Lease {
  Capacity& capacity;
  size_t client = 0;
  bool control = false;
  bool cancel = false;
  bool event_submission = false;
  bool acquired = false;
  bool tunnel_poll = false, tunnel_response = false;
  bool websocket = false, sideband = false;
  ~Lease() {
    if (acquired)
      capacity.Release(client, control || event_submission, cancel, tunnel_poll, tunnel_response,
                         websocket, sideband);
  }
};

struct RouteSpec {
  std::string_view method;
  std::string_view path;
  bool control;
};
constexpr RouteSpec kRoutes[] = {
    {"GET", "/v1/responses", false},
    {"GET", "/v1/realtime", false},
    {"GET", "/v1/realtime/translations", false},
    {"POST", "/v1/realtime/translations/client_secrets", false},
    {"GET", "/v1/live/sessions", false},
    {"POST", "/v1/live/sessions", false},
    {"POST", "/v1/realtime/client_secrets", false},
    {"POST", "/v1/realtime/transcription_sessions", false},
    {"POST", "/v1/realtime/sessions", false},
    {"POST", "/v1/realtime/calls", false},
    {"POST", "/v1/realtime/translations/calls", false},
    {"POST", "/v1/audio/speech", false},
    {"POST", "/v1/audio/transcriptions", false},
    {"POST", "/v1/audio/translations", false},
    {"POST", "/v1/moderations", false},
    {"POST", "/v1/decisions", false},
    {"POST", "/v1/embeddings", false},
    {"POST", "/v1/completions", false},
    {"POST", "/v1/chat/completions", false},
    {"POST", "/v1/chat/preflight", false},
    {"POST", "/v1/requests/cancel", true},
    {"GET", "/v1/models", true},
    {"GET", "/v1/capabilities", true},
    {"GET", "/livez", true},
    {"GET", "/readyz", true},
    {"GET", "/healthz", true},
};

bool Route(const std::string& method, const std::string& path, bool* control) {
  if ((method == "GET" && server::IsCallSideband(path)) ||
      ((method == "GET" || method == "POST") &&
       !server::LiveForkId(path).empty())) {
    *control = false;
    return true;
  }
  if (method == "POST" && !server::SipControlId(path, "/accept").empty()) {
    *control = false;
    return true;
  }
  if (server::IsSipReject(method, path) || server::IsSipHangup(method, path) || server::IsSipRefer(method, path)) {
    *control = true;
    return true;
  }
  if ((method == "GET" && !server::LiveRecordingId(path).empty()) ||
      server::RealtimeTraceMethodAllowed(method, path) ||
      server::VoiceMethodAllowed(method, path) ||
      server::ConversationMethodAllowed(method, path) ||
      server::SkillMethodAllowed(method, path) ||
      server::ContainerMethodAllowed(method, path) ||
      server::AssistantMethodAllowed(method, path) ||
      server::ManagedAgentMethodAllowed(method, path) ||
      server::PromptMethodAllowed(method, path) ||
      server::McpTunnelMethodAllowed(method, path) ||
      server::ResponsesMethodAllowed(method, path) ||
      server::FileMethodAllowed(method, path) ||
      server::UploadMethodAllowed(method, path) ||
      server::IsChatKitClient(method, path) ||
      server::VideoCharacterMethodAllowed(method, path) ||
      server::EvalMethodAllowed(method, path) || server::IsSafetyRead(method, path) ||
      server::ChatKitMethodAllowed(method, path) ||
      server::WebhookMethodAllowed(method, path) ||
      server::BatchMethodAllowed(method, path) ||
      server::VectorStoreMethodAllowed(method, path) ||
      server::StoredChatMethodAllowed(method, path)) {
    *control = server::IsApplicationObservation(method, path) ||
               server::IsCancellationRequest(method, path);
    return true;
  }
  if ((method == "GET" || method == "DELETE") &&
      server::IsModelDetailPath(path) &&
      path.find_first_of("?#") == path.npos) {
    *control = true;
    return true;
  }
  for (const auto& route : kRoutes) {
    const bool realtime = route.path == "/v1/realtime" ||
                           route.path == "/v1/realtime/translations" ||
                           route.path == "/v1/live/sessions";
    if (method == route.method &&
        (path == route.path ||
         (realtime && method == "GET" && std::string_view(path).substr(0, path.find('?')) ==
                          route.path))) {
      *control = route.control;
      return true;
    }
  }
  return false;
}

// Some HTTP/1.1 clients finish the upload before reading the response. Give
// an authenticated caller a bounded chance to receive the final 413 before
// TLS close_notify. Discard directly from the connection without forwarding
// or reserving application storage.
void DiscardRejectedUpload(Connection& client, size_t declared,
                           Clock::time_point request_deadline) {
  const auto deadline = std::min(request_deadline, Clock::now() + 500ms);
  size_t remaining = std::min(declared, server::kChatBodyBytes);
  char buffer[16384];
  while (remaining > 0 && Clock::now() < deadline) {
    const auto count = client.Read(buffer, std::min(remaining, sizeof(buffer)),
                                   std::min(deadline, Clock::now() + 50ms));
    if (count <= 0) break;
    remaining -= static_cast<size_t>(count);
  }
}

bool Handle(Connection& client, const Config& config, Capacity& capacity,
            ClientAccess& access, server::HttpBodyBudget& budget,
            server::HttpBodyBudget& cancel_budget,
            server::HttpBodyBudget& tunnel_budget, Address source,
            bool* started, server::HttpRequestState* state,
            bool allow_keep_alive) {
  client.unsafe_request_forwarded = false;
  client.extra_headers.clear();
  client.keep_alive = false;
  std::string method, path, body;
  std::string request_id = RequestId();
  if (request_id.empty()) return false;
  server::HttpRequestHeaders headers;
  server::HttpBodyStream upload;
  server::HttpBodyLease body_lease(budget);
  OwnedFd upstream;
  Lease lease{capacity};
  AccessIdentity identity;
  Decision binding;
  std::string public_origin;
  std::string_view delegated;
  int64_t delegated_expires_at = 0;
  int status = 400;
  bool rejected = false;
  bool preflight = false;
  bool streaming = false;
  bool relay_body = false;
  constexpr size_t block = 64U << 10;
  size_t received = 0;
  bool upstream_early = false;
  std::string websocket_accept, websocket_protocol;
  const auto request_deadline =
      Clock::now() + std::chrono::milliseconds(config.http.request_timeout_ms);
  const auto reject = [&](int code, const char* reason) {
    rejected = true;
    Error(client, code, reason, request_id, started);
    return false;
  };
  const auto authorize = [&] {
    return Authorize(config.address, config.parent.pid, identity.Id(),
                     lease.control,
                     lease.control ? config.operations : config.backend);
  };
  const auto head = [&](const std::string& framing) {
    return method + " " + path +
           " HTTP/1.1\r\nHost: 127.0.0.1\r\n" +
           (lease.websocket
                ? "Connection: Upgrade\r\nUpgrade: websocket\r\n"
                  "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " +
                      headers.websocket_key + "\r\n" +
                      (websocket_protocol.empty()
                           ? "" : "Sec-WebSocket-Protocol: " +
                                      websocket_protocol + "\r\n")
                : "Connection: keep-alive\r\n") +
           public_origin +
           framing + "\r\nX-Request-Id: " + request_id +
           "\r\nX-Q4T-Client-Id: " + std::string(identity.Id()) +
           "\r\nX-Q4T-Gateway-Token: " + binding.token + "\r\n" +
           (!delegated.empty() && server::IsChatKitClient(method, path)
                ? "Authorization: Q4T-ChatKit " + std::string(identity.IssuerDigest()) +
                      " Bearer " + std::string(delegated) + "\r\n"
            : !delegated.empty() ? "Authorization: Bearer " + std::string(delegated) + "\r\n"
             : (server::IsRealtimeCredentialTarget(path) ||
                path == "/v1/chatkit/sessions")
                 ? "Authorization: Q4T-Issuer " + std::string(identity.IssuerDigest()) + "\r\n" : "") +
           ((server::IsSkillTarget(path) || path == "/v1/audio/speech") &&
                    !headers.accept.empty()
                ? "Accept: " + headers.accept + "\r\n" : "") +
           (headers.content_type.empty()
                ? ""
                : "Content-Type: " + headers.content_type + "\r\n") +
           (headers.agent_event_key.empty() ? "" :
                "Idempotency-Key: " + headers.agent_event_key + "\r\n") +
           (headers.stored_write_key.empty() ? "" :
                "Idempotency-Key: " + headers.stored_write_key + "\r\n") +
           (headers.sdk_retry_count &&
                    (server::IsUnreceiptedFileWrite(method, path) ||
                     server::IsUnreceiptedMediaWrite(method, path) ||
                     (method == "POST" &&
                      server::IsChatKitClient(method, path)) ||
                     server::IsVectorStoreWrite(method, path) ||
                     server::IsUnreceiptedApplicationWrite(method, path) ||
                     server::ParseAgentSessionRoute(path).kind !=
                         server::AgentSessionRouteKind::kNone ||
                     server::ParseHostedRoute(path).kind !=
                         server::HostedRouteKind::kNone ||
                     server::IsConversationTarget(path) ||
                     (method == "POST" && server::IsEvalTarget(path) &&
                      !server::IsCancellationRequest(method, path)) ||
                     server::IsFileCreationTarget(path) ||
                     path.substr(0, path.find('?')) == "/v1/batches" ||
                     path.substr(0, path.find('?')) == "/v1/responses" ||
                     server::IsStoredChatTarget(path))
                ? "X-Stainless-Retry-Count: " +
                      std::to_string(headers.sdk_retry_count) + "\r\n"
                : "") +
           (headers.realtime_beta && method == "GET" &&
                    path.substr(0, path.find('?')) == "/v1/realtime"
                ? "OpenAI-Beta: realtime=v1\r\n" : "") +
           (headers.assistants_beta && server::IsAssistantsV2Target(path)
                ? "OpenAI-Beta: assistants=v2\r\n" : "") +
           (headers.chatkit_beta && server::IsChatKitTarget(path)
                ? "OpenAI-Beta: chatkit_beta=v1\r\n" : "") +
           (headers.agents_beta && server::IsManagedAgentTarget(path)
                ? "OpenAI-Beta: agents=v1\r\n" : "") +
           (headers.responses_multi_agent &&
                    (server::IsResponsesTarget(path) ||
                     (method == "POST" && server::IsPromptTarget(path)))
                ? "OpenAI-Beta: responses_multi_agent=v1\r\n" : "") +
           (!headers.legacy_sdk_version.empty() &&
                    (server::IsResponsesTarget(path) ||
                     server::IsVectorBatchResource(method, path))
                ? std::string(headers.sdk_language ==
                                  server::ResponsesSdkLanguage::kJavaScript
                              ? "X-Stainless-Lang: js\r\n"
                              : "X-Stainless-Lang: python\r\n") +
                      "X-Stainless-Package-Version: " +
                      headers.legacy_sdk_version + "\r\n" : "") +
           (!server::IsMcpTunnelTarget(path) || headers.tunnel_instance.empty()
                ? ""
                : "X-Tunnel-Client-Instance-Id: " + headers.tunnel_instance +
                      "\r\n") +
           (!server::IsMcpTunnelTarget(path) ||
                    headers.tunnel_shard_token.empty()
                ? ""
                : "X-Tunnel-Shard-Token: " + headers.tunnel_shard_token +
                      "\r\n") +
           "\r\n";
  };
  const auto upload_binding = [&] {
    // Admission already bound the original credential to its issuer. Recheck
    // that issuer and the ticket deadline before forwarding and finalizing.
    const auto now = std::chrono::system_clock::to_time_t(
        std::chrono::system_clock::now());
    if (!access.StillActive(identity) ||
        (!delegated.empty() && now >= delegated_expires_at)) {
      upload.failure_status = 401;
      upload.failure_code = "gateway_unauthorized";
      return false;
    }
    const auto current = authorize();
    if (!current.port || current != binding) {
      upload.failure_code = current.port ? "service_recovering" : current.error;
      return false;
    }
    return true;
  };
  const auto forward_marker = [&]() -> bool* {
    if (method == "GET" || method == "HEAD" || method == "OPTIONS")
      return nullptr;
    return &client.unsafe_request_forwarded;
  };
  const auto begin_upload = [&](Clock::time_point deadline) {
    if (upstream.Get() >= 0) return true;
    if (!upload_binding()) return false;
    if (Clock::now() >= deadline) {
      upload.failure_status = 408;
      upload.failure_code = "gateway_request_timeout";
      return false;
    }
    upstream = Connect(binding.port, client, deadline);
    if (upstream.Get() < 0) return false;
    std::string framing = "Transfer-Encoding: chunked";
    if (relay_body) {
      if (!headers.chunked)
        framing = "Content-Length: " + std::to_string(headers.content_length);
      if (config.http.request_timeout_ms > 30000)
        framing += "\r\nX-Q4T-Body-Seconds: " +
                   std::to_string(config.http.request_timeout_ms / 1000);
    }
    if (!WriteUpload(upstream.Get(), head(framing), deadline, client,
                     forward_marker())) {
      upstream_early = true;
      return false;
    }
    return true;
  };
  const auto forward_piece = [&](std::string_view bytes,
                                 Clock::time_point deadline) {
    if (!begin_upload(deadline)) return false;
    const bool chunked = streaming || headers.chunked;
    if (chunked) {
      char prefix[32];
      const int n = std::snprintf(prefix, sizeof(prefix), "%zx\r\n",
                                  bytes.size());
      if (n <= 0 || static_cast<size_t>(n) >= sizeof(prefix)) return false;
      if (!WriteUpload(upstream.Get(), std::string_view(prefix, n), deadline,
                       client)) {
        upstream_early = true;
        return false;
      }
    }
    if (!WriteUpload(upstream.Get(), bytes, deadline, client) ||
        (chunked && !WriteUpload(upstream.Get(), "\r\n", deadline, client))) {
      upstream_early = true;
      return false;
    }
    return true;
  };
  const auto admit = [&] {
    if (!headers.request_id.empty()) request_id = headers.request_id;
    if (headers.gateway_body_seconds)
      return reject(400, "invalid_client_header");
    ResolvedRequest resolved;
    if (!config.http.Resolve(headers, source, path, config.tls, &resolved))
      return reject(400, "gateway_invalid_forwarding_or_prefix");
    path = resolved.target;
    const bool source_allowed = std::any_of(
        config.networks.begin(), config.networks.end(),
        [&](const auto& network) { return network.Contains(resolved.source); });
    if (!source_allowed) return reject(403, "gateway_source_denied");
    if (!HostMatches(resolved.host, config.host))
      return reject(400, "gateway_bad_request");
    if (server::IsEvalTarget(path) || (method == "POST" && path == "/v1/chatkit")) {
      public_origin = "X-Forwarded-Host: " + resolved.host +
                        "\r\nX-Forwarded-Proto: " + resolved.scheme + "\r\n";
      if (!config.http.path_prefix.empty())
        public_origin += "X-Forwarded-Prefix: " + config.http.path_prefix + "\r\n";
    }
    if (!config.cors.Response(headers.origin, &client.extra_headers))
      return reject(403, "cors_origin_denied");
    if (method == "OPTIONS") {
      bool control = false;
      if (headers.origin.empty() || headers.cors_method.empty() ||
          (headers.content_length || headers.chunked) || !headers.client_id.empty() ||
          !headers.gateway_token.empty())
        return reject(400, "cors_invalid_preflight");
      if (!Route(headers.cors_method, path, &control) ||
          !config.cors.Preflight(headers.cors_method, headers.cors_headers,
                                 &client.extra_headers))
        return reject(403, "cors_preflight_denied");
      preflight = true;
      return true;  // Consume the empty frame without auth/quota work.
    }
    if (!headers.cors_method.empty() || !headers.cors_headers.empty())
      return reject(400, "cors_invalid_preflight");
    lease.sideband = (method == "GET" && server::IsCallSideband(path)) ||
                     server::IsAgentEventStream(method, path);
    lease.websocket = server::IsWebSocketTarget(method, path);
    // WebSocket browsers do not enforce CORS response headers. An Origin
    // therefore needs explicit server-side permission even with CORS off.
    if (lease.websocket && !headers.origin.empty() && !config.cors.Enabled())
      return reject(403, "cors_origin_denied");
    if (lease.websocket && !WebSocketCredentials(&headers))
      return reject(401, "gateway_unauthorized");
    if (!access.Configured()) return reject(503, "access_policy_unavailable");
    const bool preview =
        !server::ParseChatKitPreview(method, path).file.empty();
    if (preview) {
      const auto mark = path.find('?');
      if (mark == path.npos || !headers.authorization.empty())
        return reject(401, "gateway_unauthorized");
      headers.authorization =
          "Bearer " +
          path.substr(mark + 1 + std::string_view("ticket=").size());
      path.resize(mark);
    }
    identity = access.Authenticate(headers.authorization);
    if (!identity.Allowed()) {
      const auto credential = server::BearerCredential(headers.authorization);
      server::RealtimeClientTicket ticket;
      const auto now = std::chrono::duration_cast<std::chrono::seconds>(
          std::chrono::system_clock::now().time_since_epoch()).count();
      const bool chatkit = server::IsChatKitClient(method, path);
      const auto audience =
          preview ? server::ClientTicketAudience::kChatKitPreview
          : !server::ParseChatKitTransfer(method, path).file.empty()
              ? server::ClientTicketAudience::kChatKitUpload
          : chatkit ? server::ClientTicketAudience::kChatKit
                    : server::ClientTicketAudience::kRealtime;
      if ((!chatkit && !server::RealtimeGrantTarget(method, path)) ||
          !server::ReadRealtimeTicket(credential, &ticket, audience) || ticket.expires_at <= now)
        return reject(401, "gateway_unauthorized");
      binding = Authorize(config.address, config.parent.pid, ticket.owner,
                          false, config.backend);
      if (!binding.port) return reject(503, binding.error.c_str());
      identity = access.AuthenticateRealtime(ticket, binding.token, now);
      if (!identity.Allowed()) return reject(401, "gateway_unauthorized");
      delegated = credential;
      delegated_expires_at = ticket.expires_at;
    }
    if (server::IsChatKitClient(method, path) && delegated.empty())
      return reject(401, "invalid_client_secret");
    lease.client = identity.Index();
    if (!headers.client_id.empty() || !headers.gateway_token.empty())
      return reject(400, "invalid_client_header");
    if (!Route(method, path, &lease.control))
      return reject(404, "gateway_route_not_found");
    if (lease.websocket) {
      const auto upgraded = server::CheckWebSocketUpgrade(
          {method, headers.connection, headers.upgrade,
           headers.websocket_version, headers.websocket_key, headers.http11,
           headers.chunked, headers.content_length}, &websocket_accept);
      if (upgraded != server::WebSocketUpgradeResult::kOk) {
        if (upgraded == server::WebSocketUpgradeResult::kWrongVersion) {
          client.extra_headers += "Sec-WebSocket-Version: 13\r\n";
          return reject(426, "websocket_version_required");
        }
        const bool crypto =
            upgraded == server::WebSocketUpgradeResult::kCryptoUnavailable ||
            upgraded == server::WebSocketUpgradeResult::kCryptoFailure;
        return reject(crypto ? 503 : 400,
                       crypto ? "websocket_handshake_unavailable"
                              : "websocket_upgrade_invalid");
      }
      websocket_protocol =
          server::SelectWebSocketProtocol(path, headers.websocket_protocols);
    }
    streaming = server::IsBinaryUpload(method, path, headers.content_type);
    headers.body_limit = streaming ? config.file_body_bytes : config.body_bytes;
    if (server::IsTranscriptionTarget(path))
      headers.body_limit =
          std::min(headers.body_limit, server::kTranscriptionBodyBytes);
    if (server::IsVoiceTarget(path))
      headers.body_limit =
          std::min(headers.body_limit, server::kVoiceFormBytes);
    if (headers.content_length > headers.body_limit) {
      reject(413, "gateway_body_too_large");
      if (*started && !headers.expect_continue)
        DiscardRejectedUpload(client, headers.content_length, request_deadline);
      return false;
    }
    if (method == "GET" && headers.content_length)
      return reject(400, "gateway_bad_request");
    lease.cancel = server::IsCancellationRequest(method, path);
    lease.tunnel_poll = server::IsMcpTunnelPoll(method, path);
    lease.tunnel_response = server::IsMcpTunnelResponse(method, path);
    if (lease.cancel) body_lease.SelectBudget(cancel_budget);
    if (lease.tunnel_poll || lease.tunnel_response)
      body_lease.SelectBudget(tunnel_budget);
    lease.event_submission = server::IsAgentEventSubmission(method, path);
    lease.acquired = capacity.Acquire(lease.client, lease.control || lease.event_submission, lease.cancel,
                                      lease.tunnel_poll, lease.tunnel_response,
                                      lease.websocket, lease.sideband);
    if (!lease.acquired) return reject(429, "gateway_rate_limit");
    if (path == "/livez") return true;
    if (delegated.empty()) binding = authorize();
    if (!binding.port) return reject(503, binding.error.c_str());
    relay_body = !streaming && method != "GET" && !lease.websocket &&
                 headers.body_limit > block &&
                 (headers.chunked || headers.content_length > block);
    if (streaming || relay_body) {
      upload.max_bytes = headers.body_limit;
      upload.reservation_bytes = block;
      upload.application_relay = relay_body;
      if (streaming) upload.max_metadata_bytes = 16 * 1024 * 1024;
      upload.failure_code = "service_binding_unavailable";
      upload.consume = [&](std::string_view bytes, Clock::time_point deadline) {
        if (streaming) return forward_piece(bytes, deadline);
        // Hold the last block until framing and authority are final. Coalesce
        // tiny input fragments to bound upstream chunk framing overhead.
        received += bytes.size();
        if (body.capacity() < block) body.reserve(block);
        while (!bytes.empty()) {
          if (body.size() == block) {
            if (!forward_piece(body, deadline)) return false;
            body.clear();
          }
          const auto piece = bytes.substr(0, block - body.size());
          body.append(piece);
          bytes.remove_prefix(piece.size());
        }
        return true;
      };
    }
    return true;
  };
  const auto receive = [&](void* data, size_t size,
                           Clock::time_point deadline) -> ssize_t {
    if (upstream.Get() < 0)
      return client.Read(data, size, deadline);
    for (;;) {
      if (Readable(upstream.Get())) {
        upstream_early = true;
        errno = ECANCELED;
        return -1;
      }
      // Retry the same TLS read buffer after a bounded WANT_READ timeout so
      // backend quota/storage errors also interrupt a paused client upload.
      const auto count =
          client.Read(data, size, std::min(deadline, Clock::now() + 100ms));
      if (count >= 0 || errno != ETIMEDOUT || Clock::now() >= deadline)
        return count;
    }
  };
  const auto interim = [&](Clock::time_point deadline) {
    return client.Send("HTTP/1.1 100 Continue\r\n\r\n", deadline);
  };
  if (!server::ReadHttpRequest(client.Fd(), &method, &path, &body,
                               config.http.request_timeout_ms, &body_lease,
                               &status, &headers, admit, receive, state,
                               interim, &upload, config.http.path_prefix)) {
    if (upstream_early && upstream.Get() >= 0) {
      client.keep_alive = false;
      Relay(upstream.Get(), client, std::min(config.idle_seconds, 2),
            request_id, started, true);
      if (relay_body && *started && received < headers.content_length)
        DiscardRejectedUpload(client, headers.content_length - received,
                              request_deadline);
      return false;
    }
    if (!rejected) {
      config.cors.Response(headers.origin, &client.extra_headers);
      if (headers.failure == server::HttpReceiveFailure::kBodyTooLarge)
        status = 413;
      Error(client, status,
            headers.error_code.empty() ? "gateway_bad_request"
                                       : headers.error_code,
            request_id, started);
    }
    return false;
  }
  client.keep_alive = headers.keep_alive && allow_keep_alive;
  client.http11 = headers.http11;
  if (preflight)
    return Reply(client, 204, "", request_id, started) && client.keep_alive;
  if (method == "GET" && !body.empty()) {
    Error(client, 400, "gateway_bad_request", request_id, started);
    return false;
  }
  if (path == "/livez") {
    return Reply(client, 200, "{\"live\":true,\"scope\":\"service_entrypoint\"}",
                 request_id, started) && client.keep_alive;
  }
  // Small chunked requests never opened an upstream socket. They use the
  // original buffered path and its canonical Content-Length below.
  if (streaming || (relay_body && upstream.Get() >= 0)) {
    if (!begin_upload(request_deadline) || !upload_binding()) {
      if (upstream_early && upstream.Get() >= 0)
        Relay(upstream.Get(), client, std::min(config.idle_seconds, 2),
              request_id, started, true);
      else
        Error(client, upload.failure_status, upload.failure_code, request_id,
              started);
      return false;
    }
    if (Clock::now() >= request_deadline) {
      Error(client, 408, "gateway_request_timeout", request_id, started);
      return false;
    }
    // Neither a fixed-length final block nor a chunk terminator is forwarded
    // until the complete client frame and original binding are valid.
    if ((relay_body && !forward_piece(body, request_deadline)) ||
        ((streaming || headers.chunked) &&
         !WriteUpload(upstream.Get(), "0\r\n\r\n", request_deadline, client))) {
      client.keep_alive = false;
      Relay(upstream.Get(), client, std::min(config.idle_seconds, 2),
            request_id, started, true);
      return false;
    }
    return Relay(upstream.Get(), client, config.idle_seconds, request_id,
                 started);
  }
  if ((!delegated.empty() || server::IsRealtimeCredentialTarget(path) ||
       path == "/v1/chatkit/sessions") &&
      !access.StillActive(identity)) {
    Error(client, 401, "gateway_unauthorized", request_id, started);
    return false;
  }
  const auto current = authorize();
  if (!current.port || current != binding) {
    Error(client, 503, current.port ? "service_recovering" : current.error,
          request_id, started);
    return false;
  }
  upstream = Connect(binding.port, client);
  if (upstream.Get() < 0) {
    Error(client, 503, "service_binding_unavailable", request_id, started);
    return false;
  }
  const auto deadline = Clock::now() + 15s;
  if (!Write(upstream.Get(),
             head("Content-Length: " + std::to_string(body.size())), deadline,
             &client, forward_marker())) {
    Error(client, 503, "service_binding_unavailable", request_id, started);
    return false;
  }
  if (!WriteUpload(upstream.Get(), body, deadline, client)) {
    // The core may reject a scoped client from the headers alone. Preserve
    // its final error even when the unsent upload exceeds the socket buffer.
    client.keep_alive = false;
    Relay(upstream.Get(), client, std::min(config.idle_seconds, 2), request_id,
          started, true);
    return false;
  }
  if (lease.websocket) {
    const auto still_authorized = [&] {
      if (!delegated.empty()) return access.StillActive(identity) && authorize() == binding;
      const auto current_identity = access.Authenticate(headers.authorization);
      return current_identity.Allowed() &&
             current_identity.Id() == identity.Id() && authorize() == binding;
    };
    RelayWebSocket(upstream.Get(), client, websocket_accept,
                    websocket_protocol, state->pending, config.idle_seconds,
                    request_id, started, still_authorized);
    return false;
  }
  return Relay(upstream.Get(), client, config.idle_seconds, request_id, started);
}

struct Slot {
  std::thread thread;
  std::atomic<bool> done{true};
  std::mutex mutex;
  int fd = -1;
};

int CheckTls(const Config& config) {
  Require(config.tls);
  Credentials credentials(config.credentials);
  const auto deadline = Clock::now() + 3s;
  do {
    credentials.Step(false);
    if (credentials.FinishedInitial()) break;
    ::poll(nullptr, 0, 10);
  } while (Clock::now() < deadline && !stopped.load());
  std::string status;
  Require(wire::Encode(credentials.Status(), &status).ok());
  std::puts(status.c_str());
  return credentials.Context() ? 0 : 1;
}

int Run(const Config& config) {
  OwnedFd parent;
  Require(::prctl(PR_SET_PDEATHSIG, SIGTERM) == 0 &&
          config.parent.pid == ::getppid() &&
          OpenProcess(config.parent, &parent).ok());
  server::HttpListeners listeners;
  ClientAccess access;
  AccessPolicy initial;
  for (const auto& client : config.clients) {
    const auto digest = AccessKeyDigest(client.key);
    initial.clients.push_back({client.id, {digest}});
    initial.key_owners.emplace(digest, client.id);
  }
  if (!config.access_deferred)
    Require(access.Configure(std::move(initial)).ok());
  IngressAdmin admin;
  Require(admin.Open(config.address + "-admin"));
  AccessAdmin access_admin;
  Require(access_admin.Open(config.address + "-access", config.parent.pid));
  std::unique_ptr<Credentials> credentials;
  if (config.tls) {
    credentials = std::make_unique<Credentials>(config.credentials);
    do {
      credentials->Step(false);
      admin.Step(credentials.get(), &access);
      access_admin.Step(access);
      if (credentials->FinishedInitial()) break;
      pollfd parent_event{parent.Get(), POLLIN, 0};
      if (::poll(&parent_event, 1, 10) > 0) return 1;
    } while (!stopped.load());
    Require(credentials->Context() != nullptr);
  }
  Require(listeners.Open(config.listen, config.port, 0).ok());
  Capacity capacity(config);
  server::HttpBodyBudget tunnel_budget(17U << 20);
  server::HttpBodyBudget budget(server::kAggregateChatBodyBytes);
  server::HttpBodyBudget cancel_budget(server::kCancelBodyBudgetBytes);
  const std::string& unavailable = UnavailableResponse();
  const auto reject_before_handshake = [&](int fd) {
    if (!config.tls)
      ::send(fd, unavailable.data(), unavailable.size(),
             MSG_NOSIGNAL | MSG_DONTWAIT);
  };
  std::array<Slot, 32> slots;
  while (!stopped.load(std::memory_order_relaxed)) {
    if (credentials) credentials->Step(reload_credentials.exchange(false));
    admin.Step(credentials.get(), &access);
    access_admin.Step(access);
    pollfd events[2] = {{listeners.Public(), POLLIN, 0},
                        {parent.Get(), POLLIN, 0}};
    const int ready = ::poll(events, 2, 100);
    if (ready < 0) {
      const int error = errno;
      if (error == EINTR) continue;
      // A lowered descriptor limit can temporarily make even the two
      // existing poll entries invalid. Keep enforcing parent ownership when
      // the pidfd is not pollable. PR_SET_PDEATHSIG remains armed as well.
      rlimit limit{};
      const bool limited = error == EINVAL &&
                           !::getrlimit(RLIMIT_NOFILE, &limit) &&
                           limit.rlim_cur < std::size(events);
      if ((!limited && error != ENOMEM && error != EAGAIN) ||
          ::getppid() != config.parent.pid)
        break;
      std::this_thread::sleep_for(25ms);
      continue;
    }
    if (events[1].revents ||
        (events[0].revents & (POLLERR | POLLHUP | POLLNVAL)))
      break;
    if (!(events[0].revents & POLLIN)) continue;
    sockaddr_storage peer{};
    socklen_t peer_size = sizeof(peer);
    OwnedFd accepted(::accept4(listeners.Public(),
                               reinterpret_cast<sockaddr*>(&peer), &peer_size,
                               SOCK_NONBLOCK | SOCK_CLOEXEC));
    if (accepted.Get() < 0) {
      const int error = errno;
      if (error == EBADF || error == EINVAL || error == ENOTSOCK) break;
      // A pending handshake keeps the listener readable during exhaustion.
      // Allow admin work and stop checks between bounded retries.
      if (error == EMFILE || error == ENFILE || error == ENOMEM ||
          error == ENOBUFS)
        std::this_thread::sleep_for(25ms);
      continue;
    }
    const auto source = Address::Peer(peer, peer_size);
    if (source.family == AF_UNSPEC) continue;
    auto slot = std::find_if(slots.begin(), slots.end(),
                             [](const auto& item) { return item.done.load(); });
    if (slot == slots.end()) {
      reject_before_handshake(accepted.Get());
      continue;
    }
    if (slot->thread.joinable()) slot->thread.join();
    slot->fd = accepted.Release();
    slot->done.store(false);
    const auto context = credentials ? credentials->Context() : nullptr;
    try {
      slot->thread = std::thread([&, slot, source, context] {
        ServeConnection(
            slot->fd, config.tls, context,
            [&](Connection& client, bool& started) {
              server::HttpRequestState state;
              const auto receive = [&](void* data, size_t size,
                                       Clock::time_point deadline) {
                return client.Read(data, size, deadline);
              };
              for (int request = 0; request < config.http.keep_alive_requests &&
                                    !stopped.load(); ++request) {
                if (request && !server::AwaitHttpRequest(client.Fd(), &state,
                      config.http.keep_alive_idle_ms, receive)) break;
                started = false;
                if (!Handle(client, config, capacity, access, budget,
                            cancel_budget, tunnel_budget, source, &started,
                            &state,
                            request + 1 < config.http.keep_alive_requests))
                  break;
              }
            });
        {
          std::lock_guard guard(slot->mutex);
          ::close(slot->fd);
          slot->fd = -1;
        }
        slot->done.store(true);
      });
    } catch (...) {
      reject_before_handshake(slot->fd);
      ::close(slot->fd);
      slot->fd = -1;
      slot->done.store(true);
    }
  }
  stopped.store(true);
  listeners.Close();
  for (auto& slot : slots) {
    std::lock_guard guard(slot.mutex);
    if (slot.fd >= 0) ::shutdown(slot.fd, SHUT_RDWR);
  }
  for (auto& slot : slots)
    if (slot.thread.joinable()) slot.thread.join();
  return 0;
}
}  // namespace
}  // namespace q4t::service::ingress

int main(int argc, char** argv) {
  using namespace q4t::service::ingress;
  ::signal(SIGPIPE, SIG_IGN);
  if (argc == 3 && std::string_view(argv[1]) == "--tls-reader") {
    int parent = 0;
    const std::string_view number(argv[2]);
    const auto parsed =
        std::from_chars(number.data(), number.data() + number.size(), parent);
    if (parsed.ec != std::errc{} ||
        parsed.ptr != number.data() + number.size() || parent < 2)
      return 2;
    return CredentialReader(3, parent);
  }
  if (argc != 3 || (std::string_view(argv[1]) != "--config" &&
                    std::string_view(argv[1]) != "--check-tls")) {
    std::fputs("Usage: q4t-ingress --config FILE | --check-tls FILE\n", stderr);
    return 2;
  }
  struct sigaction action {};
  action.sa_handler = [](int) {
    stopped.store(true, std::memory_order_relaxed);
  };
  ::sigemptyset(&action.sa_mask);
  ::sigaction(SIGTERM, &action, nullptr);
  ::sigaction(SIGINT, &action, nullptr);
  action.sa_handler = [](int) { reload_credentials.store(true); };
  ::sigaction(SIGHUP, &action, nullptr);
  try {
    const auto config = Load(argv[2]);
    return std::string_view(argv[1]) == "--check-tls" ? CheckTls(config)
                                                      : Run(config);
  } catch (...) {
    // Config contains private credentials. Never print its contents/errors.
    std::fputs("q4t-ingress: configuration or startup failed\n", stderr);
    return 1;
  }
}
