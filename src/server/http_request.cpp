#include "q4t/server/http_request.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/voice_request.h"
#include "q4t/server/file_video.h"

#include <unistd.h>
#include <poll.h>
#include <sys/socket.h>

#include <cerrno>
#include <chrono>
#include <algorithm>
#include <array>

#include <charconv>
#include <new>
#include <optional>
#include <string_view>

#include "q4t/server/client_identity.h"
#include "q4t/server/completion_plan.h"
#include "q4t/server/embeddings_plan.h"
#include "q4t/server/http_framing.h"
#include "q4t/server/request_json.h"

namespace q4t::server {
namespace {
bool AgentDeleteTarget(std::string_view target) {
  const auto kind = ParseAgentSessionRoute(target).kind;
  return kind == AgentSessionRouteKind::kSession ||
         kind == AgentSessionRouteKind::kArtifact;
}

bool EvalWriteTarget(std::string_view target) {
  const auto kind = ParseEvalRoute(target).kind;
  return kind == EvalRouteKind::kCollection || kind == EvalRouteKind::kEval ||
         kind == EvalRouteKind::kRuns;
}

using http::IsToken;
using http::Trim;

constexpr size_t kMaxHeader = 64 * 1024;

using JsonMember = std::pair<std::string, io::Json>;

// Estimate one live parse tree, including vector/string replacement on the
// supported libstdc++ build. A short array of small token IDs can require
// much more storage than a similarly sized string. Count one root, the
// first child of each container, and each subsequent key/value separator.
// Empty containers overcount. This scan never decides JSON validity.
uint64_t JsonWorkspace(std::string_view body, size_t max_values) {
  uint64_t values = 1, text = 0;
  bool quoted = false, escaped = false;
  for (char c : body) {
    if (quoted) {
      ++text;
      if (escaped)
        escaped = false;
      else if (c == '\\')
        escaped = true;
      else if (c == '"')
        quoted = false;
    } else if (c == '"') {
      quoted = true;
      ++text;
    } else if (c == '[' || c == '{' || c == ',' || c == ':') {
      if (values < max_values) ++values;
    } else if (c != ' ' && c != '\t' && c != '\n' && c != '\r') {
      ++text;
    }
  }
  // Old and doubled storage, plus room for duplicate-key nodes and
  // buckets. Charge encoded bytes for string growth and a second key copy.
  // Parse limits cap values and the transport caps text at kChatBodyBytes.
  return 4 * sizeof(JsonMember) * values + 4 * text;
}

// Match HttpPolicy::Resolve at a complete path segment. A trusted upstream
// can already have removed the prefix. Never derive it from request headers.
std::string_view HeaderTarget(std::string_view target,
                              std::string_view prefix) {
  if (!prefix.empty() && target.starts_with(prefix) &&
      target.substr(prefix.size()).starts_with('/'))
    target.remove_prefix(prefix.size());
  return target;
}

// Keep the existing header budget for ordinary requests. Only the encoded
// query of a metadata-filtered collection can grow beyond its usual 8 KiB.
size_t HeaderBudget(std::string_view bytes, std::string_view prefix) {
  if (!bytes.starts_with("GET ")) return kMaxHeader;
  bytes.remove_prefix(4);
  const auto query = bytes.find_first_of("? \r\n");
  if (query == bytes.npos || bytes[query] != '?') return kMaxHeader;
  const auto path = HeaderTarget(bytes.substr(0, query), prefix);
  const auto vault = ParseVaultRoute(path).kind;
  if (path != "/v1/chat/completions" && path != "/v1/agents/sessions" &&
      vault != VaultRouteKind::kCollection &&
      vault != VaultRouteKind::kCredentials)
    return kMaxHeader;
  bytes.remove_prefix(query + 1);
  const auto end = bytes.find_first_of(" \r\n");
  // A partial request line may still grow. Charge the actual query length
  // once its end is known, before accepting headers or admitting the request.
  if (end <= kApplicationQueryBytes) return kMaxHeader;
  return kMaxHeader +
         std::min(end - kApplicationQueryBytes, kEncodedMetadataFiltersBytes);
}

ResponsesSdkView WireTypes(ResponsesSdkLanguage language, unsigned major,
                           unsigned minor) {
  using View = ResponsesSdkView;
  if (language == ResponsesSdkLanguage::kJavaScript) {
    // Match openai-node's published MCP error, cache and SSE event types.
    if ((major == 4 && minor >= 101) || major == 5)
      return View::kStringMcpError;
    if (major == 6 && minor >= 9 && minor < 35)
      return View::kStringMcpErrorAndHyphenatedCache;
    if (major == 6 || (major == 7 && minor < 5))
      return View::kStringMcpErrorAndNamedArguments;
    if (major == 7 && minor < 11) return View::kNamedArguments;
    return View::kCurrent;
  }
  if (language != ResponsesSdkLanguage::kPython) return View::kCurrent;
  if (major == 2 && minor >= 8 && minor < 33)
    return View::kStringMcpErrorAndHyphenatedCache;
  // MCP arrived in 1.80.0. Structured MCP errors arrived in 3.1.0.
  if (major == 1 && minor >= 80) return View::kStringMcpError;
  if (major == 2 || (major == 3 && minor == 0))
    return View::kStringMcpErrorAndNamedArguments;
  // 2.0.0 through 3.8.x require the function name in arguments.done.
  if (major == 3 && minor < 9) return View::kNamedArguments;
  return View::kCurrent;
}
using SdkVersion = std::array<unsigned, 3>;

std::optional<SdkVersion> ParseSdkVersion(std::string_view version) {
  const auto number = [](std::string_view digits, unsigned* value) {
    if (digits.empty() || (digits.size() > 1 && digits.front() == '0'))
      return false;
    const auto end = digits.data() + digits.size();
    const auto parsed = std::from_chars(digits.data(), end, *value);
    return parsed.ec == std::errc{} && parsed.ptr == end;
  };
  const auto first = version.find('.');
  if (first == version.npos) return {};
  const auto second = version.find('.', first + 1);
  if (second == version.npos) return {};
  SdkVersion result{};
  if (!number(version.substr(0, first), &result[0]) ||
      !number(version.substr(first + 1, second - first - 1), &result[1]) ||
      !number(version.substr(second + 1), &result[2]))
    return {};
  return result;
}
}  // namespace

bool UsesPluralVectorBatch(ResponsesSdkLanguage language,
                           std::string_view version) {
  const auto v = ParseSdkVersion(version);
  if (!v || (*v)[0] == 0) return false;
  // Retain the prior wire spelling through the last verified typed SDKs.
  return (language == ResponsesSdkLanguage::kPython &&
          *v <= SdkVersion{3, 55, 1}) ||
         (language == ResponsesSdkLanguage::kJavaScript &&
          *v <= SdkVersion{7, 47, 0});
}

ResponsesSdkProfile ClassifyResponsesClient(ResponsesSdkLanguage language,
                                           std::string_view version) {
  const auto v = ParseSdkVersion(version);
  if (!v) return {};
  const auto major = (*v)[0], minor = (*v)[1];
  // These openai-node stream helpers pass through the terminal response
  // without aggregating its output_text parts. Version 6.45 adds the getter.
  const bool stream_text = language == ResponsesSdkLanguage::kJavaScript &&
                           ((major == 4 && minor >= 87) || major == 5 ||
                            (major == 6 && minor < 45));
  return {WireTypes(language, major, minor), stream_text};
}

void DrainHttpClose(int fd) noexcept {
  if (fd < 0) return;
  ::shutdown(fd, SHUT_WR);
  const auto deadline = std::chrono::steady_clock::now() +
                        std::chrono::milliseconds(100);
  char tail[4096];
  size_t discarded = 0;
  while (discarded < 65536) {
    const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(
        deadline - std::chrono::steady_clock::now()).count();
    if (left <= 0) return;
    pollfd event{fd, POLLIN, 0};
    const int ready = ::poll(&event, 1, static_cast<int>(left));
    if (ready < 0 && errno == EINTR) continue;
    if (ready <= 0 || (event.revents & POLLNVAL)) return;
    const auto n = ::recv(fd, tail, std::min(sizeof(tail), 65536 - discarded),
                          MSG_DONTWAIT);
    if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
    if (n <= 0) return;
    discarded += static_cast<size_t>(n);
  }
}

bool AwaitHttpRequest(int fd, HttpRequestState* state, int idle_ms,
                      const HttpReceive& receive) {
  if (!state->pending.empty()) return true;
  if (idle_ms <= 0) return false;
  const auto deadline = std::chrono::steady_clock::now() +
                        std::chrono::milliseconds(idle_ms);
  char byte;
  for (;;) {
    const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(
        deadline - std::chrono::steady_clock::now()).count();
    if (left <= 0) return false;
    if (!receive) {
      pollfd event{fd, POLLIN, 0};
      const int ready = ::poll(&event, 1, static_cast<int>(left));
      if (ready < 0 && errno == EINTR) continue;
      if (ready <= 0) return false;
    }
    const ssize_t n = receive ? receive(&byte, 1, deadline)
                             : ::recv(fd, &byte, 1, MSG_DONTWAIT);
    if (n == 1) { state->pending += byte; return true; }
    if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
    return false;
  }
}

bool HttpBodyLease::PrepareBuffer(size_t bytes, size_t limit, bool chunked,
                                  std::string* body) {
  if (budget_->policy_ != HttpBodyBudget::Policy::kApplication)
    return GrowTo(bytes);
  limit = std::min(limit, budget_->limit_);
  if (bytes < bytes_ || bytes > limit) return false;
  // A caller may reuse its string across requests. Discard any large spare
  // capacity from a preceding request before acquiring a new reservation.
  if (!bytes_ && body->empty() && body->capacity() > HttpBodyBudget::kSmall)
    std::string().swap(*body);
  if (bytes <= body->capacity()) return GrowTo(bytes);
  if (bytes == bytes_ || body->size() > bytes_) return false;

  // A fresh string avoids implicit doubling on the known-length path. For
  // chunks, grow geometrically but never past the client's body limit or
  // from an exempt small message into an uncharged large allocation.
  size_t target = bytes;
  if (chunked) {
    if (bytes <= HttpBodyBudget::kSmall)
      limit = std::min(limit, HttpBodyBudget::kSmall);
    const size_t old = body->capacity();
    target = std::max(bytes, old > limit / 2 ? limit : 2 * old);
  }
  const size_t charge = budget_->Charge(target);
  const size_t delta = bytes - bytes_;
  if (!budget_->Reserve(delta, charge)) return false;
  try {
    std::string next;
    next.reserve(target);
    if (next.capacity() > std::max(charge, HttpBodyBudget::kSmall)) {
      budget_->Return(delta, charge);
      return false;
    }
    next.append(*body);
    next.swap(*body);
    // Destroy the previous storage before retiring its shared reservation.
  } catch (const std::bad_alloc&) {
    budget_->Return(delta, charge);
    return false;
  }
  budget_->Return(0, charged_);
  bytes_ = bytes;
  charged_ = charge;
  return true;
}

bool HttpBodyLease::ReserveJson(std::string_view path, std::string_view body) {
  path = path.substr(0, path.find('?'));
  const auto& limits = path == "/v1/completions" ? kCompletionJsonLimits
                       : path == "/v1/embeddings" ? kEmbeddingInputJsonLimits
                                                  : kApplicationJsonLimits;
  return ReserveJsonTree(body, limits.max_values);
}

bool HttpBodyLease::ReserveJsonTree(std::string_view body, size_t max_values) {
  if (budget_->policy_ == HttpBodyBudget::Policy::kApplication &&
      body.size() > HttpBodyBudget::kSmall && body.size() != bytes_)
    return false;
  return budget_->ReserveJsonWorkspace(body, max_values, json_);
}

bool HttpBodyBudget::ReserveJsonWorkspace(
    std::string_view body, size_t max_values,
    std::optional<OptionalMemoryLease>& workspace, bool copy_input) const {
  if (policy_ != Policy::kApplication) return true;
  if (workspace || !max_values || body.size() > kChatBodyBytes) return false;
  // A short array can still expand into several MiB of JSON nodes. Keep
  // the small-body exemption only up to one application accounting block.
  // Tiny requests need no scan: each byte adds at most one node, four
  // bytes of string storage and one byte for a possible input copy.
  constexpr uint64_t kInlineWorkspace = 1U << 20;
  constexpr uint64_t kWorstPerByte = 4 * sizeof(JsonMember) + 5;
  if (body.size() <= kSmall &&
      body.size() + 1 <= kInlineWorkspace / kWorstPerByte)
    return true;
  const uint64_t extra = copy_input ? body.size() + 1 : 0;
  const uint64_t bytes = JsonWorkspace(body, max_values) + extra;
  if (body.size() <= kSmall && bytes <= kInlineWorkspace) return true;
  return workspace.emplace(*shared_).Acquire(bytes);
}

bool ReadHttpRequest(int fd, std::string* method, std::string* path,
                     std::string* body, int timeout_ms, HttpBodyLease* lease,
                     int* failure_status, HttpRequestHeaders* headers,
                     const std::function<bool()>& admit,
                     const HttpReceive& receive, HttpRequestState* state,
                     const HttpContinue& send_continue, HttpBodyStream* stream,
                     std::string_view path_prefix) {
  HttpRequestHeaders local;
  if (!headers) headers = &local;
  *headers = {};
  method->clear();
  path->clear();
  body->clear();
  headers->failure = HttpReceiveFailure::kMalformed;
  if (failure_status) *failure_status = 400;
  if (timeout_ms <= 0) return false;
  const auto start = std::chrono::steady_clock::now();
  auto deadline = start + std::chrono::milliseconds(timeout_ms);
  bool body_phase = false;
  const auto read_deadline = [&] {
    if (failure_status) *failure_status = 408;
    headers->failure = body_phase ? HttpReceiveFailure::kBodyDeadline
                                  : HttpReceiveFailure::kHeaderDeadline;
  };
  const auto read_some = [&](char* data, size_t size) -> ssize_t {
    if (receive) {
      const ssize_t n = receive(data, size, deadline);
      if (n < 0 && errno == ETIMEDOUT) {
        read_deadline();
      } else if (n < 0) {
        headers->failure = HttpReceiveFailure::kSocket;
        headers->system_error = errno;
      } else if (n == 0) {
        headers->failure = body_phase ? HttpReceiveFailure::kBodyEof
                                      : HttpReceiveFailure::kHeaderEof;
      }
      return n;
    }
    for (;;) {
      const auto remaining =
          std::chrono::duration_cast<std::chrono::milliseconds>(
              deadline - std::chrono::steady_clock::now())
              .count();
      if (remaining <= 0) {
        read_deadline();
        return -1;
      }
      pollfd event{fd, POLLIN, 0};
      const int ready = ::poll(&event, 1, static_cast<int>(remaining));
      if (ready < 0 && errno == EINTR) continue;
      if (ready == 0) {
        read_deadline();
        return -1;
      }
      if (ready < 0) {
        headers->failure = HttpReceiveFailure::kSocket;
        headers->system_error = errno;
        return -1;
      }
      const ssize_t n = ::recv(fd, data, size, MSG_DONTWAIT);
      if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR))
        continue;
      if (n < 0) {
        headers->failure = HttpReceiveFailure::kSocket;
        headers->system_error = errno;
      } else if (n == 0) {
        headers->failure = body_phase ? HttpReceiveFailure::kBodyEof
                                      : HttpReceiveFailure::kHeaderEof;
      }
      return n;
    }
  };
  size_t header_limit = kMaxHeader;
  std::string buf = state ? std::move(state->pending) : std::string();
  if (state) state->pending.clear();
  char tmp[4096];
  size_t header_end = std::string::npos;
  size_t search_from = 0;
  while ((header_end = buf.find("\r\n\r\n", search_from)) == buf.npos) {
    search_from = buf.size() > 3 ? buf.size() - 3 : 0;
    if (buf.size() >= header_limit)
      header_limit = HeaderBudget(buf, path_prefix);
    if (buf.size() >= header_limit) {
      headers->failure = HttpReceiveFailure::kHeaderTooLarge;
      return false;
    }
    const auto n =
        read_some(tmp, std::min(sizeof(tmp), header_limit - buf.size()));
    if (n <= 0) return false;
    buf.append(tmp, static_cast<size_t>(n));
  }
  const size_t head_len = header_end + 4;
  if (head_len > kMaxHeader &&
      head_len > HeaderBudget(std::string_view(buf).substr(0, head_len),
                              path_prefix)) {
    headers->failure = HttpReceiveFailure::kHeaderTooLarge;
    return false;
  }
  const std::string_view head(buf.data(), header_end + 2);
  const size_t line_end = head.find("\r\n");
  if (line_end == std::string_view::npos) return false;
  const std::string_view line = head.substr(0, line_end);
  const size_t first = line.find(' ');
  const size_t last = line.rfind(' ');
  if (first == std::string_view::npos || first == 0 || last <= first + 1)
    return false;
  const auto verb = line.substr(0, first);
  const auto raw_target = line.substr(first + 1, last - first - 1);
  const auto target = HeaderTarget(raw_target, path_prefix);
  const auto version = line.substr(last + 1);
  if (version != "HTTP/1.0" && version != "HTTP/1.1") return false;
  headers->http11 = version == "HTTP/1.1";
  for (unsigned char c : verb)
    if (!IsToken(c)) return false;
  if (raw_target.front() != '/') return false;
  for (unsigned char c : raw_target)
    if (c <= 0x20 || c >= 0x7F || c == '#') return false;

  // A session reply can contain a secret or a revocation decision. Identify
  // the target before rejecting headers, independent of the caller's method.
  const auto chatkit = ParseChatKitRoute(target).kind;
  headers->response_no_store = chatkit == ChatKitRouteKind::kSessions ||
                               chatkit == ChatKitRouteKind::kCancel ||
                               chatkit == ChatKitRouteKind::kSessionStatus;

  size_t length = 0;
  bool seen_length = false, seen_host = false;
  bool seen_id = false, seen_type = false;
  bool seen_authorization = false;
  bool seen_retry_count = false;
  std::optional<std::string_view> sdk_language;
  std::optional<std::string_view> sdk_version;
  bool seen_client = false, seen_gateway = false;
  bool seen_origin = false, seen_cors_method = false, seen_cors_headers = false;
  bool seen_transfer = false, seen_expect = false;
  size_t websocket_protocol_bytes = 0;
  std::vector<std::string> connection, declared_trailers;
  size_t pos = line_end + 2;
  while (pos < head.size()) {
    const size_t end = head.find("\r\n", pos);
    if (end == std::string_view::npos) return false;
    const auto field = head.substr(pos, end - pos);
    const size_t colon = field.find(':');
    if (colon == std::string_view::npos || colon == 0) return false;
    std::string name(field.substr(0, colon));
    for (char& c : name) {
      if (!IsToken(static_cast<unsigned char>(c))) return false;
      if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    }
    const auto value = Trim(field.substr(colon + 1));
    for (unsigned char c : value)
      if ((c < 0x20 && c != '\t') || c == 0x7F) return false;
    if (name == "content-length") {
      if (seen_length || value.empty()) return false;
      seen_length = true;
      for (char c : value)
        if (c < '0' || c > '9') return false;
      const auto result =
          std::from_chars(value.data(), value.data() + value.size(), length);
      if (result.ec == std::errc::result_out_of_range) {
        if (failure_status) *failure_status = 413;
        headers->failure = HttpReceiveFailure::kBodyTooLarge;
        return false;
      }
      if (result.ec != std::errc{} || result.ptr != value.data() + value.size())
        return false;
    } else if (name == "transfer-encoding") {
      if (seen_transfer || version != "HTTP/1.1") return false;
      seen_transfer = true;
      if (http::Lower(value) != "chunked") return false;
      headers->chunked = true;
    } else if (name == "expect") {
      if (seen_expect) return false;
      seen_expect = true;
      if (version == "HTTP/1.1") {
        if (http::Lower(value) != "100-continue") {
          if (failure_status) *failure_status = 417;
          headers->error_code = "expectation_failed";
          return false;
        }
        headers->expect_continue = true;
      }
    } else if (name == "connection") {
      if (!http::Tokens(value, &connection)) return false;
    } else if (name == "upgrade" || name == "sec-websocket-key" ||
               name == "sec-websocket-version") {
      auto& destination = name == "upgrade" ? headers->upgrade
                          : name == "sec-websocket-key"
                              ? headers->websocket_key
                              : headers->websocket_version;
      const size_t maximum = name == "upgrade" ? 256
                             : name == "sec-websocket-key" ? 128 : 16;
      if (!destination.empty() || value.empty() || value.size() > maximum) {
        headers->error_code = "invalid_websocket_header";
        headers->error_param = name;
        return false;
      }
      destination = value;
    } else if (name == "sec-websocket-protocol") {
      // RFC6455 permits repeated request protocol fields, but the offered
      // tokens must be unique and case-sensitive. Never lowercase API keys.
      if (value.size() > 4096 - websocket_protocol_bytes) return false;
      websocket_protocol_bytes += value.size();
      auto remaining = value;
      for (;;) {
        const auto comma = remaining.find(',');
        const auto token = Trim(remaining.substr(0, comma));
        auto& protocols = headers->websocket_protocols;
        if (token.empty() || protocols.size() >= 128 ||
            !std::all_of(token.begin(), token.end(), http::IsToken) ||
            std::find(protocols.begin(), protocols.end(), token) !=
                protocols.end()) {
          headers->error_code = "invalid_websocket_header";
          headers->error_param = name;
          return false;
        }
        protocols.emplace_back(token);
        if (token == "openai-beta.realtime-v1") headers->realtime_beta = true;
        if (comma == remaining.npos) break;
        remaining.remove_prefix(comma + 1);
      }
    } else if (name == "trailer") {
      if (!http::Tokens(value, &declared_trailers)) return false;
    } else if (name == "host") {
      if (seen_host || value.empty()) return false;
      seen_host = true;
      headers->host = value;
    } else if (name == "authorization") {
      if (seen_authorization || value.empty()) {
        headers->error_code = "invalid_authorization_header";
        return false;
      }
      seen_authorization = true;
      headers->authorization = value;
    } else if (name == "x-request-id") {
      if (seen_id || !ValidHttpRequestId(value)) {
        headers->request_id.clear();
        headers->error_code = "invalid_request_id_header";
        headers->error_param = "X-Request-Id";
        return false;
      }
      seen_id = true;
      headers->request_id = value;
    } else if (name == "x-tunnel-client-instance-id" ||
               name == "x-tunnel-shard-token") {
      auto& destination = name == "x-tunnel-client-instance-id"
                              ? headers->tunnel_instance
                              : headers->tunnel_shard_token;
      if (!destination.empty() || value.empty() || value.size() > 128 ||
          !std::all_of(value.begin(), value.end(), [](unsigned char c) {
            return c >= 0x21 && c <= 0x7e;
          })) {
        headers->error_code = "invalid_tunnel_header";
        return false;
      }
      destination = value;
    } else if (name == "x-q4t-client-id") {
      if (seen_client || !ValidClientId(value)) {
        headers->error_code = "invalid_client_header";
        return false;
      }
      seen_client = true;
      headers->client_id = value;
    } else if (name == "x-q4t-gateway-token") {
      if (seen_gateway || value.size() != 64) {
        headers->error_code = "invalid_client_header";
        return false;
      }
      for (char c : value) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
          headers->error_code = "invalid_client_header";
          return false;
        }
      }
      seen_gateway = true;
      headers->gateway_token = value;
    } else if (name == "x-q4t-body-seconds") {
      int seconds = 0;
      const auto end = value.data() + value.size();
      const auto parsed = std::from_chars(value.data(), end, seconds);
      if (headers->gateway_body_seconds || value.empty() || value.front() == '0' ||
          parsed.ec != std::errc{} || parsed.ptr != end || seconds <= 30 ||
          seconds > 120) {
        headers->error_code = "invalid_client_header";
        return false;
      }
      headers->gateway_body_seconds = seconds;
    } else if (name == "origin" || name == "access-control-request-method" ||
               name == "access-control-request-headers") {
      bool& seen = name == "origin" ? seen_origin
                   : name == "access-control-request-method"
                       ? seen_cors_method
                       : seen_cors_headers;
      if (seen || value.empty() || value.size() > 2048) return false;
      seen = true;
      auto& destination = name == "origin" ? headers->origin
                          : name == "access-control-request-method"
                              ? headers->cors_method
                              : headers->cors_headers;
      destination = value;
    } else if (name == "forwarded" || name == "x-forwarded-for" ||
               name == "x-forwarded-host" || name == "x-forwarded-proto" ||
               name == "x-forwarded-prefix") {
      auto& field = name == "forwarded" ? headers->forwarded
                    : name == "x-forwarded-for" ? headers->forwarded_for
                    : name == "x-forwarded-host" ? headers->forwarded_host
                    : name == "x-forwarded-proto" ? headers->forwarded_proto
                                                  : headers->forwarded_prefix;
      if (value.empty() || value.size() > 8192 || field.size() > 8192 - value.size())
        return false;
      if (!field.empty()) {
        if ((name != "forwarded" && name != "x-forwarded-for") ||
            field.size() == 8192 - value.size()) return false;
        field += ',';
      }
      field.append(value);
    } else if (name == "idempotency-key" && verb == "POST" &&
               (ConversationMethodAllowed(verb, target) ||
                EvalWriteTarget(target) ||
                IsFileCreationTarget(target) ||
                target.substr(0, target.find('?')) == "/v1/batches" ||
                target == "/v1/chat/completions" ||
                IsStoredChatManagement(verb, target) ||
                target.substr(0, target.find('?')) == "/v1/responses" ||
                ParseAgentSessionRoute(target).kind ==
                    AgentSessionRouteKind::kEvents ||
                target == kHostedEnvironmentsPath)) {
      const bool environment = target == kHostedEnvironmentsPath;
      const bool stored = IsConversationTarget(target) ||
                          EvalWriteTarget(target) ||
                          IsFileCreationTarget(target) ||
                          target.substr(0, target.find('?')) == "/v1/batches" ||
                          IsStoredChatTarget(target) ||
                          IsResponsesTarget(target);
      auto& key = stored ? headers->stored_write_key : headers->agent_event_key;
      if (!key.empty() || value.empty() ||
          value.size() > (environment ? 256u : 255u) ||
          !std::ranges::all_of(value, [environment](unsigned char c) {
            return environment ? c >= 0x20 && c <= 0x7e
                               : c >= 0x21 && c <= 0x7e && c != ',';
          })) {
        headers->error_code = "invalid_idempotency_key";
        headers->error_param = "Idempotency-Key";
        return false;
      }
      key = value;
    } else if (name == "x-stainless-retry-count" &&
               (verb == "POST" ||
                (verb == "DELETE" && (IsStoredChatManagement(verb, target) ||
                                      IsConversationTarget(target) ||
                                      AgentDeleteTarget(target) ||
                                      IsUnreceiptedFileWrite(verb, target) ||
                                      IsUnreceiptedMediaWrite(verb, target) ||
                                      IsVectorStoreWrite(verb, target) ||
                                      IsUnreceiptedApplicationWrite(verb,
                                                                    target))))) {
      const auto* end = value.data() + value.size();
      const auto parsed =
          std::from_chars(value.data(), end, headers->sdk_retry_count);
      if (seen_retry_count || parsed.ec != std::errc{} || parsed.ptr != end) {
        headers->error_code = "invalid_sdk_retry_count";
        headers->error_param = "X-Stainless-Retry-Count";
        return false;
      }
      seen_retry_count = true;
    } else if (name == "x-stainless-lang") {
      sdk_language = sdk_language ? std::string_view{} : value;
    } else if (name == "x-stainless-package-version") {
      sdk_version = sdk_version ? std::string_view{} : value;
    } else if (name == "openai-beta") {
      auto remaining = value;
      for (;;) {
        const auto comma = remaining.find(',');
        const auto beta = Trim(remaining.substr(0, comma));
        if (beta == "realtime=v1") headers->realtime_beta = true;
        if (beta == "assistants=v2") headers->assistants_beta = true;
        if (beta == "chatkit_beta=v1") headers->chatkit_beta = true;
        if (beta == "agents=v1") headers->agents_beta = true;
        if (beta == "responses_multi_agent=v1")
          headers->responses_multi_agent = true;
        if (comma == remaining.npos) break;
        remaining.remove_prefix(comma + 1);
      }
    } else if (name == "accept") {
      if (!headers->accept.empty()) headers->accept += ",";
      headers->accept += value;
    } else if (name == "content-type") {
      if (seen_type) {
        headers->error_code = "duplicate_content_type";
        headers->error_param = "Content-Type";
        return false;
      }
      seen_type = true;
      headers->content_type = value;
    }
    pos = end + 2;
  }
  if (version == "HTTP/1.1" && !seen_host) return false;
  if (sdk_language && sdk_version &&
      std::ranges::find(connection, "x-stainless-lang") == connection.end() &&
      std::ranges::find(connection, "x-stainless-package-version") ==
          connection.end()) {
    auto language = ResponsesSdkLanguage::kOther;
    if (*sdk_language == "python") language = ResponsesSdkLanguage::kPython;
    if (*sdk_language == "js") language = ResponsesSdkLanguage::kJavaScript;
    const auto profile = ClassifyResponsesClient(language, *sdk_version);
    if (profile.view != ResponsesSdkView::kCurrent || profile.stream_output_text ||
        (IsVectorBatchResource(verb, target) &&
         UsesPluralVectorBatch(language, *sdk_version))) {
      headers->sdk_language = language;
      headers->legacy_sdk_version = *sdk_version;
    }
  }
  if (seen_length && seen_transfer) return false;
  for (const auto& option : connection)
    if (http::Protected(option)) return false;
  for (const auto& trailer : declared_trailers)
    if (http::Protected(trailer) || trailer == "connection" ||
        trailer == "keep-alive" || trailer == "upgrade" ||
        std::find(connection.begin(), connection.end(), trailer) !=
            connection.end())
      return false;
  if (!declared_trailers.empty() && !headers->chunked) return false;
  const auto option = [&](const char* token) {
    return std::find(connection.begin(), connection.end(), token) !=
           connection.end();
  };
  for (const auto& token : connection) {
    if (!headers->connection.empty()) headers->connection += ',';
    headers->connection += token;
  }
  headers->keep_alive =
      !option("close") && !option("upgrade") &&
      (version == "HTTP/1.1" || option("keep-alive"));
  *method = verb;
  *path = raw_target;
  headers->content_length = length;
  if (admit) {
    headers->failure = HttpReceiveFailure::kAdmission;
    if (!admit()) return false;
    headers->failure = HttpReceiveFailure::kMalformed;
  }
  // Admission may canonicalize a configured public path prefix. Use the owned
  // admitted path, never a view into buf across append/reallocation.
  const bool streaming = stream && stream->consume;
  const bool upload = streaming && !stream->application_relay;
  if (headers->gateway_body_seconds) {
    if (!headers->gateway_body_authorized) {
      headers->error_code = "invalid_client_header";
      return false;
    }
    deadline = std::max(
        deadline, start + std::chrono::seconds(headers->gateway_body_seconds));
  }
  if (streaming &&
      (!stream->max_bytes || stream->max_bytes > (8ULL << 30) + 65536 ||
       stream->reservation_bytes < 65536 ||
       stream->reservation_bytes > kAggregateChatBodyBytes ||
       stream->max_metadata_bytes < 65536 ||
       stream->max_metadata_bytes > (16ULL << 20))) {
    if (failure_status) *failure_status = 503;
    headers->failure = HttpReceiveFailure::kBodyCapacity;
    headers->error_code = "invalid_body_stream_capacity";
    return false;
  }
  size_t route_limit = 4096;
  bool json_body = false;
  if (upload) {
    route_limit = stream->max_bytes;
  } else if (VideoCharacterMethodAllowed(*method, *path) && *method == "POST") {
    route_limit = FileVideoLimits{}.max_source_bytes + 65536;
  } else if (IsVoiceTarget(*path)) {
    route_limit = kVoiceFormBytes;
  } else if (IsTranscriptionTarget(*path)) {
    route_limit = kTranscriptionBodyBytes;
  } else if (IsMcpTunnelResponse(*method, *path)) {
    route_limit = 4U << 20;
  } else if (IsStoredChatTarget(*path) || *path == "/v1/chat/preflight" ||
             *path == "/v1/completions" || *path == "/v1/moderations" ||
             *path == "/v1/decisions" || *path == "/v1/embeddings" ||
             *path == "/v1/audio/speech" || IsResponsesTarget(*path) ||
             IsConversationTarget(*path) || IsChatKitClient(*method, *path) ||
             IsChatKitTarget(*path) || IsEvalTarget(*path) ||
             IsSafetyTarget(*path) || IsWebhookTarget(*path) ||
             IsAssistantsV2Target(*path) || IsManagedAgentTarget(*path) ||
             IsPromptTarget(*path) || IsSkillTarget(*path) ||
             IsContainerTarget(*path) || IsUploadTarget(*path)) {
    route_limit = kChatBodyBytes;
    json_body = true;
  }
  const size_t body_limit = std::min(
      std::min(route_limit, headers->body_limit),
      streaming ? stream->max_bytes : route_limit);
  const size_t metadata_limit = upload ? stream->max_metadata_bytes : kMaxHeader;
  const auto exhausted = [&] {
    if (failure_status) *failure_status = 503;
    headers->failure = HttpReceiveFailure::kBodyCapacity;
    headers->error_code = "body_capacity_exhausted";
    headers->error_param = "body";
    return false;
  };
  const auto reserve = [&](size_t bytes) {
    if (bytes > body_limit) {
      if (failure_status) *failure_status = 413;
      headers->failure = HttpReceiveFailure::kBodyTooLarge;
      headers->error_code = "body_limit_exceeded";
      return false;
    }
    const auto reservation = upload ? stream->reservation_bytes : bytes;
    if (lease && !(streaming ? lease->GrowTo(reservation)
                             : lease->PrepareBuffer(bytes, body_limit,
                                                    headers->chunked, body)))
      return exhausted();
    return true;
  };
  if (!reserve(length)) return false;
  if (headers->expect_continue && (length || headers->chunked)) {
    bool sent = false;
    if (send_continue) {
      sent = send_continue(deadline);
    } else if (!receive) {
      std::string_view interim = "HTTP/1.1 100 Continue\r\n\r\n";
      while (!interim.empty()) {
        const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(
            deadline - std::chrono::steady_clock::now()).count();
        if (left <= 0) break;
        pollfd event{fd, POLLOUT, 0};
        const int ready = ::poll(&event, 1, static_cast<int>(left));
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0) break;
        const auto n = ::send(fd, interim.data(), interim.size(),
                              MSG_NOSIGNAL | MSG_DONTWAIT);
        if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (n <= 0) break;
        interim.remove_prefix(static_cast<size_t>(n));
      }
      sent = interim.empty();
    }
    if (!sent) {
      headers->failure = HttpReceiveFailure::kSocket;
      headers->error_code = "continue_write_failed";
      return false;
    }
  }
  body_phase = true;
  buf.erase(0, head_len);
  size_t decoded = 0;
  const auto deliver = [&](std::string_view data) {
    if (!streaming) {
      body->append(data);
      decoded += data.size();
      return true;
    }
    while (!data.empty()) {
      if (std::chrono::steady_clock::now() >= deadline) {
        read_deadline();
        return false;
      }
      const auto chunk = data.substr(0, 8192);
      bool accepted = false;
      try {
        accepted = stream->consume(chunk, deadline);
      } catch (...) {
        stream->failure_status = 503;
        stream->failure_code = "body_consumer_exception";
      }
      if (!accepted) {
        if (failure_status)
          *failure_status = std::clamp(stream->failure_status, 400, 599);
        headers->failure = HttpReceiveFailure::kBodyConsumer;
        headers->error_code = stream->failure_code;
        return false;
      }
      if (std::chrono::steady_clock::now() >= deadline) {
        read_deadline();
        return false;
      }
      decoded += chunk.size();
      data.remove_prefix(chunk.size());
    }
    return true;
  };
  const auto consume = [&](size_t bytes) {
    const size_t buffered = std::min(bytes, buf.size());
    if (!deliver(std::string_view(buf).substr(0, buffered))) return false;
    buf.erase(0, buffered);
    bytes -= buffered;
    while (bytes) {
      const ssize_t n = read_some(tmp, std::min(bytes, sizeof(tmp)));
      if (n <= 0) return false;
      if (!deliver({tmp, static_cast<size_t>(n)})) return false;
      bytes -= static_cast<size_t>(n);
    }
    return true;
  };
  if (!headers->chunked) {
    if (!consume(length)) return false;
  } else {
    size_t metadata = 0;
    const auto line = [&](std::string* output) {
      size_t end = 0;
      while ((end = buf.find("\r\n")) == buf.npos) {
        if (buf.size() >= 8192) return false;
        const ssize_t n = read_some(tmp, std::min(sizeof(tmp), 8192 - buf.size()));
        if (n <= 0) return false;
        buf.append(tmp, static_cast<size_t>(n));
      }
      if (end + 2 > 8192 || end + 2 > metadata_limit - metadata) return false;
      metadata += end + 2;
      *output = buf.substr(0, end);
      buf.erase(0, end + 2);
      return true;
    };
    std::string chunk;
    for (;;) {
      size_t bytes = 0;
      if (!line(&chunk) || !http::ChunkSize(chunk, &bytes)) return false;
      if (!bytes) break;
      if (bytes > body_limit - decoded) {
        if (failure_status) *failure_status = 413;
        headers->failure = HttpReceiveFailure::kBodyTooLarge;
        return false;
      }
      if (!reserve(decoded + bytes) || !consume(bytes)) return false;
      if (!line(&chunk) || !chunk.empty()) return false;
    }
    for (;;) {
      if (!line(&chunk)) return false;
      if (chunk.empty()) break;
      std::string name;
      std::string_view value;
      if (headers->trailers.size() >= 128 ||
          !http::Field(chunk, &name, &value) || http::Protected(name) ||
          name == "connection" || name == "keep-alive" || name == "upgrade" ||
          std::find(connection.begin(), connection.end(), name) !=
              connection.end()) return false;
      headers->trailers.emplace_back(name, value);
    }
    headers->content_length = decoded;
  }
  // The large application envelope is JSON. Multipart, binary uploads,
  // reserved control lanes and the ingress relay have their own budgets.
  if (lease && json_body && !streaming && *method == "POST" &&
      !lease->ReserveJson(*path, *body))
    return exhausted();
  if (state) state->pending = std::move(buf);
  headers->failure = HttpReceiveFailure::kNone;
  return true;
}

}  // namespace q4t::server
