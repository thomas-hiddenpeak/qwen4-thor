// Bounded HTTP/1.x request reader shared by the runner and native ingress.
#pragma once

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/http_connection.h"
#include "q4t/server/http_observation.h"
#include "q4t/server/request_limits.h"

namespace q4t::server {

inline bool ValidHttpRequestId(std::string_view id) {
  if (id.empty() || id.size() > 128) return false;
  for (unsigned char c : id)
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
          (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' ||
          c == ':'))
      return false;
  return true;
}

enum class ResponsesSdkLanguage : unsigned char { kOther, kPython, kJavaScript };

enum class ResponsesSdkView : unsigned char {
  kCurrent,
  kStringMcpError,
  kStringMcpErrorAndNamedArguments,
  kStringMcpErrorAndHyphenatedCache,
  kNamedArguments,
};
struct ResponsesSdkProfile {
  ResponsesSdkView view = ResponsesSdkView::kCurrent;
  bool stream_output_text = false;
};
ResponsesSdkProfile ClassifyResponsesClient(ResponsesSdkLanguage language,
                                           std::string_view version);
bool UsesPluralVectorBatch(ResponsesSdkLanguage language,
                           std::string_view version);
inline ResponsesSdkView ClassifyResponsesVersion(ResponsesSdkLanguage language,
                                                 std::string_view version) {
  return ClassifyResponsesClient(language, version).view;
}

struct HttpRequestHeaders {
  std::string request_id;
  std::string host;
  std::string authorization;
  std::string content_type;
  std::string accept;
  bool responses_multi_agent = false;
  bool assistants_beta = false;
  bool agents_beta = false;
  bool chatkit_beta = false;
  // Derived from the request target, including on header validation failure.
  bool response_no_store = false;
  bool realtime_beta = false;
  ResponsesSdkLanguage sdk_language = ResponsesSdkLanguage::kOther;
  // Untrusted POST retry hint. It can prevent a second mutation, never
  // authorize a request or prove that an earlier request committed.
  unsigned sdk_retry_count = 0;
  std::string stored_write_key;
  std::string agent_event_key;
  std::string client_id;
  std::string gateway_token;
  // Parsed as untrusted input. Only authenticated backend admission can
  // accept the native gateway's longer body-receive window.
  int gateway_body_seconds = 0;
  bool gateway_body_authorized = false;
  // Set only after the gateway attestation and issuing key have been verified.
  std::string chatkit_issuer;
  std::string tunnel_instance;
  std::string tunnel_shard_token;
  std::string origin;
  std::string cors_method;
  std::string cors_headers;
  // Validated HTTP metadata, not an authorization or an accepted upgrade.
  // Protocol tokens retain case (browser credentials can be carried in one).
  std::string connection;
  std::string upgrade;
  std::string websocket_key;
  std::string websocket_version;
  std::vector<std::string> websocket_protocols;
  // Untrusted until an explicit ingress proxy policy validates the TCP peer.
  std::string forwarded;
  std::string forwarded_for;
  std::string forwarded_host;
  std::string forwarded_proto;
  std::string forwarded_prefix;
  std::string error_code;
  std::string error_param;
  size_t content_length = 0;
  // Unknown decoded length during admission. content_length becomes the actual
  // decoded length on success. Admission may lower body_limit before reads.
  bool chunked = false;
  bool expect_continue = false;
  bool keep_alive = false;
  bool http11 = false;
  size_t body_limit = kChatBodyBytes;
  // Separate from routing/auth/framing. These never override header fields.
  std::vector<std::pair<std::string, std::string>> trailers;
  HttpReceiveFailure failure = HttpReceiveFailure::kNone;
  int system_error = 0;
  // Validated presentation hint. Never used for identity or cache policy.
  std::string legacy_sdk_version;
  ResponsesSdkProfile ResponsesProfile() const {
    return ClassifyResponsesClient(sdk_language, legacy_sdk_version);
  }
  ResponsesSdkView ResponsesView() const { return ResponsesProfile().view; }
};

// Reservation spans reading, parsing, queueing and response completion.
class HttpBodyBudget {
 public:
  enum class Policy { kExact, kApplication };
  explicit HttpBodyBudget(size_t limit) : limit_(limit) {}
  HttpBodyBudget(size_t limit, OptionalMemoryBudget& shared,
                 Policy policy = Policy::kExact)
      : limit_(limit), shared_(&shared), policy_(policy) {}
  bool Acquire(size_t bytes) { return Reserve(bytes, bytes); }
  void Release(size_t bytes) { Return(bytes, bytes); }
  size_t Used() const { return used_.load(); }
  // The caller already owns the wire buffer. A WebSocket frame also needs
  // a temporary string when passed to the JSON parser.
  bool ReserveJsonWorkspace(std::string_view body, size_t max_values,
                            std::optional<OptionalMemoryLease>& workspace,
                            bool copy_input = false) const;

 private:
  friend class HttpBodyLease;
  static constexpr size_t kSmall = 64U << 10;

  // Small application requests retain their original byte limit even when
  // optional memory observation is unavailable. Once a lease crosses 64 KiB,
  // cover its entire body. Round up to avoid procfs reads for every small
  // chunk. The local aggregate always counts the exact reservation.
  size_t Charge(size_t bytes) const {
    if (!shared_ || policy_ == Policy::kExact) return bytes;
    if (bytes <= kSmall) return 0;
    constexpr size_t block = 1U << 20;
    const size_t extra = (block - bytes % block) % block;
    return bytes + std::min(extra, limit_ - bytes);
  }

  bool Reserve(size_t bytes, size_t charge) {
    if (bytes == 0) return true;
    size_t old = used_.load();
    do {
      if (bytes > limit_ || old > limit_ - bytes) return false;
    } while (!used_.compare_exchange_weak(old, old + bytes));
    if (shared_ && charge && !shared_->Admit(charge, true)) {
      used_.fetch_sub(bytes);
      return false;
    }
    return true;
  }
  void Return(size_t bytes, size_t charge) {
    if (shared_ && charge) shared_->Release(charge, true);
    used_.fetch_sub(bytes);
  }

  const size_t limit_;
  OptionalMemoryBudget* const shared_ = nullptr;
  const Policy policy_ = Policy::kExact;
  std::atomic<size_t> used_{0};
};

class HttpBodyLease {
 public:
  explicit HttpBodyLease(HttpBodyBudget& budget) : budget_(&budget) {}
  ~HttpBodyLease() { budget_->Return(bytes_, charged_); }
  HttpBodyLease(const HttpBodyLease&) = delete;
  HttpBodyLease& operator=(const HttpBodyLease&) = delete;
  // Trusted route admission selects a reserved partition before any body work.
  bool SelectBudget(HttpBodyBudget& budget) {
    if (bytes_) return false;
    budget_ = &budget;
    return true;
  }
  bool Acquire(size_t bytes) { return !bytes_ && GrowTo(bytes); }
  bool GrowTo(size_t bytes) {
    if (bytes < bytes_ || bytes > budget_->limit_) return false;
    const size_t charge = std::max(charged_, budget_->Charge(bytes));
    if (!budget_->Reserve(bytes - bytes_, charge - charged_)) return false;
    bytes_ = bytes;
    charged_ = charge;
    return true;
  }
  // For buffered application requests, reserve the decoded length locally
  // and cover both allocations during a buffer replacement in shared memory.
  bool PrepareBuffer(size_t bytes, size_t limit, bool chunked,
                     std::string* body);
  // After the last byte and trailers, before dispatch to the JSON parser.
  // The wire quota continues to count only the decoded HTTP body.
  bool ReserveJson(std::string_view path, std::string_view body);
  // JSONL validation parses an envelope with its own value limit.
  bool ReserveJsonTree(std::string_view body, size_t max_values);

 private:
  HttpBodyBudget* budget_;
  size_t bytes_ = 0;
  size_t charged_ = 0;
  std::optional<OptionalMemoryLease> json_;
};

struct HttpRequestState {
  // Only the current request reader may mutate this buffer. No dispatch until
  // the preceding response and all of its cleanup have finished.
  std::string pending;
};

// Set only by trusted route admission. The sink must honor the supplied
// absolute deadline, consume/copy the view before returning, and stage writes
// privately. Only ReadHttpRequest returning true authorizes final publication:
// the sink can receive all payload bytes before a malformed trailer/EOF.
// Reservation includes the sink's bounded working memory, independent of the
// decoded wire-byte limit. Ordinary buffered requests retain their limits.
struct HttpBodyStream {
  size_t max_bytes = 0;
  size_t reservation_bytes = 0;
  size_t max_metadata_bytes = 64 * 1024;
  std::function<bool(std::string_view,
                     std::chrono::steady_clock::time_point)> consume;
  int failure_status = 503;
  std::string failure_code = "body_consumer_failed";
  // Transport relay of an ordinary application request. Keep the native
  // route, framing and aggregate byte limits even with a small working set.
  bool application_relay = false;
};

// Supports HTTP/1.x origin-form, Content-Length and HTTP/1.1 chunked framing.
// Rejects mixed/duplicate framing, duplicate Host and malformed fields.
// Headers <=64 KiB; application bodies <=96 MiB, control bodies <=4 KiB.
// timeout_ms is an absolute header+body deadline, unaffected by progress.
// An authenticated native relay may select a longer body window measured
// from the same start. The header deadline is never extended.
// A supplied lease reserves bytes before body reads (released by caller).
// Headers expose validated transport metadata. admit runs after headers and
// before body reservation/reads; false rejects without consuming the body.
// Admission may set body_limit and a stream. Buffered chunked reservations
// grow before each chunk; streams reserve their fixed working set once.
// A supplied state preserves bytes belonging to a subsequent request. Without
// it the caller must close. Any failure requires closing, never
// resynchronizing. Interim 100 is sent only after admission and known
// capacity/length checks; it never starts the final response. Custom transports
// must supply its sender. A transport adapter must honor the same absolute
// deadline; ETIMEDOUT denotes a deadline, zero EOF, and other negative results
// a socket failure.
using HttpReceive = std::function<ssize_t(
    void*, size_t, std::chrono::steady_clock::time_point)>;
using HttpContinue =
    std::function<bool(std::chrono::steady_clock::time_point)>;
// Starts a new idle window only after the preceding request fully releases its
// leases. Reads at most one byte; TLS adapters also see already decrypted data.
bool AwaitHttpRequest(int fd, HttpRequestState* state, int idle_ms = 5000,
                      const HttpReceive& receive = {});
// After the final response, half-close writes and discard at most 64 KiB for
// 100 ms. This preserves early HTTP errors against a racing request body/RST.
// Never parses/dispatches the tail; ownership and close(fd) remain with caller.
void DrainHttpClose(int fd) noexcept;
// Only the listener's configured prefix is used for early header rules.
// Admission still receives the original path and verifies forwarding policy.
bool ReadHttpRequest(int fd, std::string* method, std::string* path,
                     std::string* body, int timeout_ms = 30000,
                     HttpBodyLease* lease = nullptr,
                     int* failure_status = nullptr,
                     HttpRequestHeaders* headers = nullptr,
                     const std::function<bool()>& admit = {},
                     const HttpReceive& receive = {},
                     HttpRequestState* state = nullptr,
                     const HttpContinue& send_continue = {},
                     HttpBodyStream* stream = nullptr,
                     std::string_view path_prefix = {});

}  // namespace q4t::server
