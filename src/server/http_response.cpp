#include "q4t/server/http_response.h"

#include "q4t/server/application_routes.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/http_framing.h"
#include "q4t/server/native_responses_stream.h"
#include "q4t/server/object_store.h"
#include "q4t/server/http_request.h"
#include "q4t/server/serve_fault.h"

#include <sys/socket.h>
#include <sys/random.h>
#include <poll.h>

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <ctime>
#include <stdexcept>

namespace q4t::server::detail {
namespace {
constexpr std::string_view kReplacement = "\xef\xbf\xbd";
thread_local HttpResponseContext* current_response = nullptr;

std::string RequestHeaders(int fd) {
  const auto* context = HttpResponseContext::Current(fd);
  if (!context) return {};
  auto headers = "X-Request-Id: " + context->TraceId() + "\r\n";
  headers += context->Client().RateLimitHeaders(context->RateDomain());
  const auto& usage = context->InputPreparationUsage();
  if (usage.model_steps) {
    headers += "X-Q4T-Preparation-Input-Tokens: " +
               std::to_string(usage.input_tokens) +
               "\r\nX-Q4T-Preparation-Output-Tokens: " +
               std::to_string(usage.output_tokens) +
               "\r\nX-Q4T-Preparation-Model-Steps: " +
               std::to_string(usage.model_steps) + "\r\n";
  }
  return headers;
}
}  // namespace

// HTTP EOF ends the response lifetime, including TCP write-half-close. This
// endpoint deliberately does not support half-close-and-wait clients.
// Do not consume bytes: request parsing remains the sole socket reader.
bool ClientConnectionFailed(int fd) {
  if (fd < 0) return false;  // Explicit native background execution.
  pollfd peer{fd, POLLRDHUP, 0};
  return poll(&peer, 1, 0) > 0 &&
         (peer.revents & (POLLRDHUP | POLLERR | POLLHUP)) != 0;
}

void SendExceptionResponse(int fd, ResponseState state,
                           ExceptionKind kind) noexcept {
  // Fixed storage also works while all C++ heap allocations keep failing.
  // If the transport itself throws, abandon this response without retrying.
  try {
    auto* context = HttpResponseContext::Current(fd);
    if (context && context->Upgraded()) return;
    const bool memory = kind == ExceptionKind::kHostMemory;
    const char* code = memory ? "host_memory_exhausted" : "internal_error";
    const char* type = memory ? "service_unavailable_error" : "server_error";
    if (context) {
      context->ObserveError(memory ? 503 : 500, "request failed", code);
      context->StopHeartbeats();
      state = *context->State();
      std::fprintf(stderr, "[q4t][http] trace_id=%s error=%s\n",
                   context->TraceId().c_str(), code);
    }
    if (state == ResponseState::kHeadersStarted ||
        state == ResponseState::kTerminal ||
        state == ResponseState::kComplete || state == ResponseState::kUpgraded)
      return;
    char body[256];
    const int body_size = std::snprintf(
        body, sizeof(body),
        "{\"error\":{\"message\":\"request failed\",\"type\":\"%s\","
        "\"code\":\"%s\",\"param\":null}}",
        type, code);
    if (body_size <= 0 || static_cast<size_t>(body_size) >= sizeof(body))
      return;
    if (context && (context->CapturesJson() ||
                    (context->CapturesResponses() &&
                     state == ResponseState::kUnsent))) {
      context->BeforeTerminal();
      *context->State() = ResponseState::kTerminal;
      if (context->CaptureJson(memory ? 503 : 500, "application/json",
                               std::string_view(body, body_size)))
        *context->State() = ResponseState::kComplete;
      return;
    }
    char response[1024];
    int size = 0;
    if (state == ResponseState::kStreaming && context &&
        context->ResponsesSequence()) {
      // This path must not call the allocation-using snapshot renderer.
      auto& sequence = *context->ResponsesSequence();
      size = std::snprintf(
          response, sizeof(response),
          "event: error\r\ndata: {\"type\":\"error\",\"code\":\"%s\","
          "\"message\":\"request failed\",\"param\":null,"
          "\"sequence_number\":%lld}\r\n\r\n",
          code, static_cast<long long>(sequence));
      if (sequence < INT64_MAX) ++sequence;
    } else if (state == ResponseState::kStreaming && context &&
               context->ChatKitStream()) {
      // Exceptions can escape while allocating a normal browser event.
      size =
          std::snprintf(response, sizeof(response),
                        "data: {\"type\":\"error\",\"code\":\"stream.error\","
                        "\"allow_retry\":true}\r\n\r\n");
    } else if (state == ResponseState::kStreaming && context &&
               context->TranscriptionStream()) {
      size = std::snprintf(
          response, sizeof(response),
          "event: error\r\ndata: {\"type\":\"error\",\"code\":\"%s\","
          "\"message\":\"request failed\",\"param\":null}\r\n\r\n", code);
    } else {
      size = state == ResponseState::kStreaming
                 ? std::snprintf(response, sizeof(response),
                                 "data: %s\r\n\r\ndata: [DONE]\r\n\r\n", body)
                 : std::snprintf(response, sizeof(response),
                                 "HTTP/1.1 %s\r\n%s%s%s%s"
                                 "Content-Type: application/json\r\n"
                                 "Connection: close\r\n\r\n%s",
                                 memory ? "503 Service Unavailable"
                                        : "500 Internal Server Error",
                                 context ? "X-Request-Id: " : "",
                                 context ? context->TraceId().c_str() : "",
                                 context ? "\r\n" : "",
                                 context && context->NoStore()
                                     ? "Cache-Control: no-store\r\n"
                                     : "",
                                 body);
    }
    if (size <= 0 || static_cast<size_t>(size) >= sizeof(response)) return;
    const WriteOptions terminal{std::chrono::steady_clock::now() +
                                std::chrono::milliseconds(250)};
    if (context) {
      context->BeforeTerminal();
      *context->State() = ResponseState::kTerminal;
    }
    if (WriteAll(fd, response, static_cast<size_t>(size), terminal) &&
        context && state == ResponseState::kStreaming &&
        context->ChatKitStream())
      *context->State() = ResponseState::kComplete;
  } catch (...) {
    // No allocation, second error response, or exception may escape fallback.
  }
}

std::string Utf8Stream::Append(std::string_view bytes,
                               std::vector<Utf8Span>* spans) {
  const size_t base = input_bytes_ - pending_.size();
  input_bytes_ += bytes.size();
  std::string input = std::move(pending_);
  pending_.clear();
  input.append(bytes);
  std::string out;
  out.reserve(input.size());
  const auto record = [&](size_t begin, size_t end, size_t output_begin) {
    if (spans)
      spans->push_back({base + begin, base + end, output_bytes_ + output_begin,
                        output_bytes_ + out.size()});
  };
  size_t i = 0;
  while (i < input.size()) {
    const auto output_begin = out.size();
    const auto lead = static_cast<unsigned char>(input[i]);
    if (lead < 0x80) {
      out += input[i];
      record(i, i + 1, output_begin);
      ++i;
      continue;
    }
    const size_t width = lead >= 0xc2 && lead <= 0xdf   ? 2
                         : lead >= 0xe0 && lead <= 0xef ? 3
                         : lead >= 0xf0 && lead <= 0xf4 ? 4
                                                        : 0;
    if (!width) {
      out += kReplacement;
      record(i, i + 1, output_begin);
      ++i;
      continue;
    }
    size_t n = 1;
    for (; n < width && i + n < input.size(); ++n) {
      const auto c = static_cast<unsigned char>(input[i + n]);
      if (c < 0x80 || c > 0xbf ||
          (n == 1 &&
           ((lead == 0xe0 && c < 0xa0) || (lead == 0xed && c > 0x9f) ||
            (lead == 0xf0 && c < 0x90) || (lead == 0xf4 && c > 0x8f))))
        break;
    }
    if (n == width) {
      out.append(input, i, width);
    } else if (i + n == input.size()) {
      pending_.assign(input, i, n);
      break;
    } else {
      out += kReplacement;
    }
    record(i, i + n, output_begin);
    i += n;
  }
  output_bytes_ += out.size();
  return out;
}

std::string Utf8Stream::Finish(std::vector<Utf8Span>* spans) {
  if (pending_.empty()) return {};
  if (spans)
    spans->push_back({input_bytes_ - pending_.size(), input_bytes_,
                      output_bytes_, output_bytes_ + kReplacement.size()});
  pending_.clear();
  output_bytes_ += kReplacement.size();
  return std::string(kReplacement);
}

std::string NormalizeUtf8(std::string_view bytes) {
  Utf8Stream stream;
  std::string out = stream.Append(bytes);
  out += stream.Finish();
  return out;
}

// Escape a string for embedding inside a JSON string literal.
std::string JsonEscape(const std::string& s) {
  std::string out;
  out.reserve(s.size() + 8);
  for (unsigned char c : s) {
    switch (c) {
      case '"':
        out += "\\\"";
        break;
      case '\\':
        out += "\\\\";
        break;
      case '\n':
        out += "\\n";
        break;
      case '\r':
        out += "\\r";
        break;
      case '\t':
        out += "\\t";
        break;
      case '\b':
        out += "\\b";
        break;
      case '\f':
        out += "\\f";
        break;
      default:
        if (c < 0x20) {
          char buf[8];
          std::snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out += static_cast<char>(c);
        }
    }
  }
  return out;
}

namespace {
HttpWriteFailure CancelWriteReason(const RequestControl& control) {
  const std::string_view reason(control.Reason());
  if (reason == "deadline_exceeded") return HttpWriteFailure::kRequestDeadline;
  if (reason == "explicit_cancel") return HttpWriteFailure::kExplicitCancel;
  if (reason == "client_disconnected") return HttpWriteFailure::kPeerClosed;
  if (reason == "server_shutdown") return HttpWriteFailure::kShutdown;
  return HttpWriteFailure::kRequestFailure;
}

bool MayFinishResponseEvent(const WriteOptions& options,
                            HttpWriteFailure reason) {
  return options.finish_response_event &&
         (reason == HttpWriteFailure::kExplicitCancel ||
          reason == HttpWriteFailure::kRequestDeadline);
}

bool WriteAllImpl(int fd, const char* data, size_t len,
                  const WriteOptions& options, ResponseState* header_state,
                  HttpWriteObservation* observation = nullptr) {
  HttpWriteObservation local;
  if (!observation) observation = &local;
  *observation = {};
  const auto fail = [&](HttpWriteFailure reason, int system_error = 0,
                        short events = 0) {
    observation->reason = reason;
    observation->system_error = system_error;
    observation->poll_events = events;
    return false;
  };
  using Clock = std::chrono::steady_clock;
  const auto deadline =
      options.control ? std::min(options.deadline, options.control->deadline())
                      : options.deadline;
  const auto timeout_reason =
      options.control && options.control->deadline() <= options.deadline
          ? HttpWriteFailure::kRequestDeadline
          : HttpWriteFailure::kWriteDeadline;
  size_t off = 0;
  auto flush_deadline = Clock::time_point::max();
  while (off < len) {
    auto stop = HttpWriteFailure::kNone;
    if (options.control && options.control->Cancelled()) {
      stop = CancelWriteReason(*options.control);
      if (!MayFinishResponseEvent(options, stop)) return fail(stop);
      if (flush_deadline == Clock::time_point::max())
        flush_deadline = std::min(
            options.deadline, Clock::now() + std::chrono::milliseconds(250));
    }
    if (Clock::now() >=
        (stop == HttpWriteFailure::kNone ? deadline : flush_deadline))
      return fail(stop == HttpWriteFailure::kNone ? timeout_reason : stop);
    // A disconnected client must fail this request, not terminate the server.
    // Per-call nonblocking leaves the request reader's fd mode unchanged.
    size_t remaining_bytes = len - off;
#ifdef Q4T_SERVE_FAULT_INJECTION
    const char* fault = std::getenv("Q4T_SERVE_FAULT");
    if (header_state && fault &&
        std::strcmp(fault, "handler.partial_header") == 0)
      remaining_bytes = std::min(remaining_bytes, size_t{8});
#endif
    const ssize_t n =
        ::send(fd, data + off, remaining_bytes, MSG_NOSIGNAL | MSG_DONTWAIT);
    if (n <= 0) {
      if (n < 0 && errno == EINTR) continue;
      if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
        if (stop != HttpWriteFailure::kNone) return fail(stop);
        ServeFaultPoint("write.backpressure");
        const auto remaining =
            std::chrono::duration_cast<std::chrono::milliseconds>(deadline -
                                                                  Clock::now())
                .count();
        if (remaining < 0) return fail(timeout_reason);
        pollfd peer{fd, POLLOUT, 0};
        const int ready = ::poll(
            &peer, 1, static_cast<int>(std::min<int64_t>(remaining + 1, 25)));
        if (ready < 0 && errno != EINTR)
          return fail(HttpWriteFailure::kSocket, errno);
        if (ready > 0 && (peer.revents & (POLLERR | POLLHUP | POLLNVAL))) {
          const auto reason =
              (peer.revents & POLLHUP) && !(peer.revents & POLLNVAL)
                  ? HttpWriteFailure::kPeerClosed
                  : HttpWriteFailure::kSocket;
          return fail(reason, 0, peer.revents);
        }
        continue;
      }
      const int error = n < 0 ? errno : 0;
      const auto reason =
          error == EPIPE || error == ECONNRESET || error == ENOTCONN
              ? HttpWriteFailure::kPeerClosed
              : HttpWriteFailure::kSocket;
      return fail(reason, error);
    }
    off += static_cast<size_t>(n);
    observation->transferred = off;
    if (header_state) {
      *header_state = ResponseState::kHeadersStarted;
      ServeFaultPoint("handler.partial_header");
    }
  }
  return true;
}
}  // namespace

std::string NewRequestId(std::string_view prefix) {
  unsigned char random[16];
  size_t offset = 0;
  while (offset < sizeof(random)) {
    const auto size = ::getrandom(random + offset, sizeof(random) - offset, 0);
    if (size < 0 && errno == EINTR) continue;
    if (size <= 0) throw std::runtime_error("request identity entropy failed");
    offset += static_cast<size_t>(size);
  }
  std::string result(prefix);
  for (unsigned char byte : random) {
    result += "0123456789abcdef"[byte >> 4];
    result += "0123456789abcdef"[byte & 15];
  }
  return result;
}

HttpResponseContext::HttpResponseContext(int fd, HttpTransportMetrics* metrics)
    : fd_(fd),
      previous_(current_response),
      trace_id_(NewRequestId()),
      metrics_(metrics) {
  current_response = this;
}

HttpResponseContext::~HttpResponseContext() {
  StopHeartbeats();
  if (batch_rate_) batch_rate_->Settle();
  // Both reasons are finalized after join and before the socket is closed.
  // A read rejection may also fail to write; these are separate observations.
  if (metrics_ && receive_failure_ != HttpReceiveFailure::kNone) {
    const auto index = static_cast<size_t>(receive_failure_);
    metrics_->receive[index].fetch_add(1, std::memory_order_relaxed);
    std::fprintf(stderr,
                 "[q4t][http-receive] trace_id=%s reason=%s status=%d "
                 "system_error=%d\n",
                 trace_id_.c_str(), kHttpReceiveReasons[index], receive_status_,
                 receive_system_error_);
  }
  if (metrics_ && write_failure_.reason != HttpWriteFailure::kNone) {
    const auto reason = static_cast<size_t>(write_failure_.reason);
    const auto origin = static_cast<size_t>(write_failure_.origin);
    metrics_->write[origin][reason].fetch_add(1, std::memory_order_relaxed);
    std::fprintf(stderr,
                 "[q4t][http-write] trace_id=%s reason=%s origin=%s "
                 "transferred=%zu system_error=%d poll_events=%d\n",
                 trace_id_.c_str(), kHttpWriteReasons[reason],
                 kHttpWriteOrigins[origin], write_failure_.transferred,
                 write_failure_.system_error, write_failure_.poll_events);
  }
  current_response = previous_;
}

HttpResponseContext::HttpResponseContext(Detached detached)
    : HttpResponseContext(detached.borrowed_fd) {
  detached_ = true;
  captured_ = detached.output;
  responses_capture_ = detached.responses;
  if (captured_ && responses_capture_) {
    captured_->Reject();
    responses_capture_->Reject();
  }
}

bool HttpResponseContext::BeginCapturedResponses() {
  if (!responses_capture_ || captured_ || state_ != ResponseState::kUnsent)
    return false;
  if (!responses_capture_->Begin()) return false;
  state_ = ResponseState::kStreaming;
  return true;
}

bool HttpResponseContext::CaptureJson(int status, std::string_view content_type,
                                      std::string_view body) {
  return captured_ ? captured_->Record(status, content_type, body)
                  : responses_capture_ && responses_capture_->RecordError(
                                              status, content_type, body);
}

void HttpResponseContext::RejectCapturedJson() noexcept {
  if (captured_) captured_->Reject();
  if (responses_capture_) responses_capture_->Reject();
}

void HttpResponseContext::RecordReceiveFailure(HttpReceiveFailure reason,
                                               int status, int system_error) {
  const auto index = static_cast<size_t>(reason);
  if (index == 0 || index >= kHttpReceiveReasons.size() ||
      receive_failure_ != HttpReceiveFailure::kNone)
    return;
  receive_failure_ = reason;
  receive_status_ = status;
  receive_system_error_ = system_error;
}

HttpWriteObservation HttpResponseContext::WriteFailure() {
  const std::lock_guard<std::mutex> lock(write_mu_);
  return write_failure_;
}

void HttpResponseContext::RecordWriteFailure(HttpWriteObservation value,
                                             HttpWriteOrigin origin) {
  if (write_failure_.reason != HttpWriteFailure::kNone) return;
  value.origin = origin;
  write_failure_ = value;
}

bool HttpResponseContext::LegacyCacheRetention() {
  return current_response &&
         current_response->responses_view_ ==
             ResponsesSdkView::kStringMcpErrorAndHyphenatedCache;
}

bool HttpResponseContext::LegacyStreamOutputText() {
  return current_response && current_response->stream_output_text_;
}

bool HttpResponseContext::LegacyMcpError() {
  if (!current_response) return false;
  const auto view = current_response->responses_view_;
  return view == ResponsesSdkView::kStringMcpError ||
         view == ResponsesSdkView::kStringMcpErrorAndNamedArguments ||
         view == ResponsesSdkView::kStringMcpErrorAndHyphenatedCache;
}

bool HttpResponseContext::LegacyFunctionArgumentName() {
  if (!current_response) return false;
  const auto view = current_response->responses_view_;
  return view == ResponsesSdkView::kNamedArguments ||
         view == ResponsesSdkView::kStringMcpErrorAndNamedArguments ||
         view == ResponsesSdkView::kStringMcpErrorAndHyphenatedCache;
}

HttpResponseContext* HttpResponseContext::Current(int fd) {
  return current_response && current_response->fd_ == fd ? current_response
                                                         : nullptr;
}

bool HttpResponseContext::SetTraceId(std::string_view id) {
  if (state_ != ResponseState::kUnsent || !ValidHttpRequestId(id)) return false;
  trace_id_ = id;
  return true;
}

bool HttpResponseContext::WritePayload(
    const char* data, size_t size, const WriteOptions& options,
    ResponseState* header_state, HttpWriteObservation* observation) {
  if (!chunked_ || header_state)
    return WriteAllImpl(fd_, data, size, options, header_state, observation);
  if (!size) return true;  // Only FinishResponse may write the zero chunk.
  char prefix[32];
  const int count = std::snprintf(prefix, sizeof(prefix), "%zx\r\n", size);
  if (count <= 0 || static_cast<size_t>(count) >= sizeof(prefix)) return false;
  size_t transferred = 0;
  const auto part = [&](const char* bytes, size_t length) {
    HttpWriteObservation current;
    const bool ok = WriteAllImpl(fd_, bytes, length, options, nullptr, &current);
    transferred += current.transferred;
    *observation = current;
    observation->transferred = transferred;
    return ok;
  };
  return part(prefix, count) && part(data, size) && part("\r\n", 2);
}

bool HttpResponseContext::FinishResponse() {
  StopHeartbeats();
  const std::lock_guard<std::mutex> lock(write_mu_);
  if (websocket_ || framing_finished_ ||
      write_failure_.reason != HttpWriteFailure::kNone ||
      (state_ != ResponseState::kComplete &&
       !(state_ == ResponseState::kTerminal && terminal_written_)))
    return false;
  if (!chunked_ && !length_response_) return false;
  if (chunked_) {
    HttpWriteObservation observation;
    if (!WriteAllImpl(fd_, "0\r\n\r\n", 5,
                      {std::chrono::steady_clock::now() +
                       std::chrono::seconds(1)}, nullptr, &observation)) {
      RecordWriteFailure(observation, HttpWriteOrigin::kHandler);
      return false;
    }
  }
  framing_finished_ = true;
  return keep_alive_;
}

bool HttpResponseContext::BeginWebSocket(std::string_view accept,
                                         std::string_view protocol,
                                         const WriteOptions& options) {
  if (detached_ || websocket_ || !http11_ || state_ != ResponseState::kUnsent ||
      chunked_ || heartbeat_.joinable() || accept.size() != 28 ||
      accept.back() != '=' ||
      (!protocol.empty() && protocol != "realtime" && protocol != "live"))
    return false;
  for (const char c : accept.substr(0, 27))
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
          (c >= '0' && c <= '9') || c == '+' || c == '/'))
      return false;
  SetKeepAlive(false);
  const auto head =
      std::string("HTTP/1.1 101 Switching Protocols\r\n") +
      "Upgrade: websocket\r\nConnection: Upgrade\r\n" +
      "Sec-WebSocket-Accept: " + std::string(accept) + "\r\n" +
      (protocol.empty()
           ? ""
           : "Sec-WebSocket-Protocol: " + std::string(protocol) + "\r\n") +
      "X-Request-Id: " + trace_id_ + "\r\n\r\n";
  if (!Write(head.data(), head.size(), options, &state_)) return false;
  websocket_ = true;
  state_ = ResponseState::kUpgraded;
  return true;
}

bool HttpResponseContext::Write(const char* data, size_t size,
                                const WriteOptions& options,
                                ResponseState* header_state) {
  const std::lock_guard<std::mutex> lock(write_mu_);
  if (websocket_) return false;
  if (detached_) {
    if (responses_capture_) {
      if (captured_ ||
          (state_ != ResponseState::kStreaming &&
           state_ != ResponseState::kTerminal) ||
          std::chrono::steady_clock::now() >= options.deadline ||
          (options.control && options.control->Cancelled() &&
           !MayFinishResponseEvent(options,
                                   CancelWriteReason(*options.control)))) {
        responses_capture_->Reject();
        return false;
      }
      return responses_capture_->Append(std::string_view(data, size));
    }
    // Captured executions must use a typed finite response. Raw/SSE/binary
    // writes cannot silently succeed and manufacture an incomplete result.
    if (captured_) {
      captured_->Reject();
      return false;
    }
    if (header_state) *header_state = ResponseState::kHeadersStarted;
    return !options.control || !options.control->Cancelled();
  }
  if (write_failure_.reason != HttpWriteFailure::kNone) return false;
  HttpWriteObservation observation;
  try {
    if (!WritePayload(data, size, options, header_state, &observation)) {
      RecordWriteFailure(observation, HttpWriteOrigin::kHandler);
      return false;
    }
  } catch (...) {
    observation.reason = HttpWriteFailure::kException;
    RecordWriteFailure(observation, HttpWriteOrigin::kHandler);
    throw;
  }
  // A buffered tool delta can produce no bytes for the subscriber.
  if (size != 0) {
    if (state_ == ResponseState::kTerminal) terminal_written_ = true;
    last_write_ = std::chrono::steady_clock::now();
    wake_.notify_all();
  }
  return true;
}

void HttpResponseContext::StartHeartbeats(
    std::shared_ptr<RequestControl> control,
    std::chrono::milliseconds interval) {
  if (detached_) return;
  if (websocket_ || state_ != ResponseState::kStreaming ||
      heartbeat_.joinable() || interval.count() <= 0)
    throw std::logic_error("invalid heartbeat state");
  control_ = std::move(control);
  interval_ = interval;
  heartbeat_ = std::thread([this] {
    try {
      HeartbeatLoop();
    } catch (...) {
      const std::lock_guard<std::mutex> lock(write_mu_);
      RecordWriteFailure({.reason = HttpWriteFailure::kException},
                         HttpWriteOrigin::kHeartbeat);
      control_->Cancel(RequestControl::State::kFailure);
    }
  });
}

void HttpResponseContext::StopHeartbeats() {
  {
    const std::lock_guard<std::mutex> lock(write_mu_);
    stop_ = true;
    wake_.notify_all();
  }
  if (heartbeat_.joinable()) heartbeat_.join();
}

void HttpResponseContext::HeartbeatLoop() {
  std::unique_lock<std::mutex> lock(write_mu_);
  while (!stop_ && write_failure_.reason == HttpWriteFailure::kNone) {
    const auto due = last_write_ + interval_;
    wake_.wait_until(lock, due);
    if (stop_ || write_failure_.reason != HttpWriteFailure::kNone ||
        control_->Cancelled())
      return;
    if (std::chrono::steady_clock::now() < last_write_ + interval_) continue;
    constexpr char comment[] = ": keep-alive\r\n\r\n";
    // A heartbeat cannot pin the handler for the normal 30 second write
    // window. Partial failed frames close the stream; never append a terminal.
    const WriteOptions options{
        std::chrono::steady_clock::now() + std::chrono::seconds(1),
        control_.get()};
    HttpWriteObservation observation;
    try {
      if (!WritePayload(comment, sizeof(comment) - 1, options, nullptr,
                        &observation)) {
        RecordWriteFailure(observation, HttpWriteOrigin::kHeartbeat);
        control_->Cancel(RequestControl::State::kDisconnect);
        return;
      }
    } catch (...) {
      observation.reason = HttpWriteFailure::kException;
      RecordWriteFailure(observation, HttpWriteOrigin::kHeartbeat);
      throw;
    }
    last_write_ = std::chrono::steady_clock::now();
  }
}

bool WriteAll(int fd, const char* data, size_t len,
              const WriteOptions& options) {
  if (auto* context = HttpResponseContext::Current(fd))
    return context->Write(data, len, options);
  return WriteAllImpl(fd, data, len, options, nullptr);
}

namespace {
std::string ChatHistoryHeader(std::string_view id) {
  return id.empty() ? "" : "X-Q4T-Chat-History: " + std::string(id) + "\r\n";
}

bool StartStream(int fd, ResponseState* state, const WriteOptions& options,
                 StreamStatus status, std::string_view history_id) {
  if (!history_id.empty() && !http::ValidChatHistoryId(history_id))
    return false;
  auto* context = HttpResponseContext::Current(fd);
  if (context && context->CapturesResponses()) {
    if (state != context->State() ||
        std::chrono::steady_clock::now() >= options.deadline ||
        (options.control && options.control->Cancelled())) {
      context->RejectCapturedJson();
      return false;
    }
    return context->BeginCapturedResponses();
  }
  if (context && context->CapturesJson()) {
    context->RejectCapturedJson();
    return false;
  }
  if (context && !context->Http11()) context->SetKeepAlive(false, false);
  const bool persistent = context && context->KeepAlive();
  const std::string status_line = status == StreamStatus::kCreated
                                      ? "HTTP/1.1 201 Created\r\n"
                                      : "HTTP/1.1 200 OK\r\n";
  const std::string header = status_line +
      "Content-Type: text/event-stream\r\n"
      "Cache-Control: no-cache\r\nX-Accel-Buffering: no\r\n" +
      ChatHistoryHeader(history_id) + RequestHeaders(fd) +
      (context ? context->ResponsesSdkVaryHeader() : "") +
      (persistent ? "Connection: keep-alive\r\nTransfer-Encoding: chunked\r\n\r\n"
                  : "Connection: close\r\n\r\n");
  ServeFaultPoint("handler.before_header");
  const bool written =
      context ? context->Write(header.data(), header.size(), options, state)
              : WriteAllImpl(fd, header.data(), header.size(), options, state);
  if (!written) return false;
  *state = ResponseState::kStreaming;
  if (context) context->StartChunkedBody();
  ServeFaultPoint("handler.after_header");
  return true;
}
}  // namespace

bool BeginStreamingResponse(int fd, ResponseState* state,
                            const WriteOptions& options, StreamStatus status) {
  return StartStream(fd, state, options, status, {});
}

bool BeginChatStream(int fd, ResponseState* state, const WriteOptions& options,
                     std::string_view history_id) {
  return StartStream(fd, state, options, StreamStatus::kOk, history_id);
}

bool WriteAll(int fd, const std::string& s, const WriteOptions& options) {
  return WriteAll(fd, s.data(), s.size(), options);
}

bool BeginBinaryStreamResponse(int fd, std::string_view content_type,
                               const WriteOptions& options) {
  auto* context = HttpResponseContext::Current(fd);
  if (!context || !context->Http11() || context->CapturesJson() ||
      *context->State() != ResponseState::kUnsent)
    return false;
  if (content_type != "audio/mpeg" && content_type != "audio/aac" &&
      content_type != "audio/ogg" && content_type != "audio/opus" &&
      content_type != "audio/flac" &&
      content_type != "audio/wav" && content_type != "audio/pcm" &&
      content_type != "application/octet-stream")
    return false;
  const std::string header =
      "HTTP/1.1 200 OK\r\nContent-Type: " + std::string(content_type) +
      "\r\nTransfer-Encoding: chunked\r\nCache-Control: no-store\r\n" +
      RequestHeaders(fd) +
      (context->KeepAlive() ? "Connection: keep-alive\r\n\r\n"
                            : "Connection: close\r\n\r\n");
  ServeFaultPoint("handler.before_header");
  *context->State() = ResponseState::kHeadersStarted;
  if (!context->Write(header.data(), header.size(), options, context->State()))
    return false;
  context->StartBinaryChunkedBody();
  ServeFaultPoint("handler.after_header");
  return true;
}

namespace {
bool SendFixedResponse(int fd, int code, const char* status,
                       const std::string& body, const std::string& content_type,
                       const WriteOptions& options, std::string_view allow,
                       std::string_view location, bool no_store,
                       bool suppress_retry, std::string_view history_id = {}) {
  if (!history_id.empty() && !http::ValidChatHistoryId(history_id))
    return false;
  if (!location.empty() &&
      (code != 201 || !SipControlId(location, {}).starts_with("rtc_")))
    return false;
  auto* context = HttpResponseContext::Current(fd);
  if (context && context->Upgraded()) return false;
  if (context && (context->CapturesJson() || context->CapturesResponses())) {
    context->LengthResponse();
    context->BeforeTerminal();
    *context->State() = ResponseState::kTerminal;
    if (std::chrono::steady_clock::now() >= options.deadline ||
        (options.control && options.control->Cancelled())) {
      context->RejectCapturedJson();
      return false;
    }
    const bool received = context->CaptureJson(code, content_type, body);
    if (received) *context->State() = ResponseState::kComplete;
    return received;
  }
  const bool persistent = context && context->KeepAlive();
  std::string retry_header;
  if (suppress_retry) {
    retry_header = "X-Should-Retry: false\r\n";
  } else if (code == 503 && options.retry_after.count() > 0) {
    retry_header =
        "Retry-After: " + std::to_string(options.retry_after.count()) + "\r\n";
  }
  if (context) {
    context->LengthResponse();
    context->BeforeTerminal();
  }
  std::string resp =
      "HTTP/1.1 " + std::to_string(code) + " " + status +
      "\r\nContent-Type: " + content_type +
      "\r\nContent-Length: " + std::to_string(body.size()) + "\r\n" +
      RequestHeaders(fd) +
      (context ? context->ResponsesSdkVaryHeader() : "") +
      (no_store || (context && context->NoStore())
           ? "Cache-Control: no-store\r\n"
           : "") +
      ChatHistoryHeader(history_id) +
      (code == 401 ? "WWW-Authenticate: Bearer realm=\"q4t\"\r\n" : "") +
      retry_header +
      (allow.empty() ? "" : "Allow: " + std::string(allow) + "\r\n") +
      (location.empty() ? "" : "Location: " + std::string(location) + "\r\n") +
      (persistent ? "Connection: keep-alive\r\n\r\n"
                  : "Connection: close\r\n\r\n") + body;
  if (context) *context->State() = ResponseState::kTerminal;
  const bool written = WriteAll(fd, resp, options);
  if (context && written) *context->State() = ResponseState::kComplete;
  return written;
}
}  // namespace

bool SendStoredChatPage(int fd, const std::string& body,
                        const StateAccess& access, std::string_view history_id) {
  return !history_id.empty() &&
         SendChatJson(fd, body, {access.deadline}, history_id);
}

bool SendChatJson(int fd, const std::string& body, const WriteOptions& options,
                  std::string_view history_id, bool replay) {
  const bool no_store = replay || !history_id.empty();
  return SendFixedResponse(fd, 200, "OK", body, "application/json", options, {},
                           {}, no_store, false, history_id);
}

bool SendSimple(int fd, int code, const char* status, const std::string& body,
                const std::string& content_type, const WriteOptions& options,
                std::string_view allow, std::string_view location,
                bool no_store) {
  return SendFixedResponse(fd, code, status, body, content_type, options, allow,
                           location, no_store, false);
}

bool SendBinaryResponse(int fd, uint64_t length,
                         const std::function<bool(std::string*)>& next,
                         const WriteOptions& options,
                         std::string_view content_type) {
  if (auto* context = HttpResponseContext::Current(fd);
      context && context->CapturesJson()) {
    context->RejectCapturedJson();
    return false;
  }
  if (content_type != "application/octet-stream" && content_type != "application/zip" &&
      content_type != "application/json" && content_type != "audio/wav")
    return false;
  auto* context = HttpResponseContext::Current(fd);
  if (context && *context->State() != ResponseState::kUnsent) return false;
  const bool persistent = context && context->KeepAlive();
  const std::string header =
      "HTTP/1.1 200 OK\r\nContent-Type: " + std::string(content_type) +
      "\r\nContent-Length: " + std::to_string(length) + "\r\n" +
      (content_type == "audio/wav" ? "Cache-Control: no-store\r\n" : "") +
      RequestHeaders(fd) +
      (persistent ? "Connection: keep-alive\r\n\r\n"
                  : "Connection: close\r\n\r\n");
  if (context) {
    context->LengthResponse();
    // Until all declared bytes succeed, exception handling must close without
    // adding a second response or text/event-stream error to binary content.
    *context->State() = ResponseState::kHeadersStarted;
  }
  if (!WriteAll(fd, header, options)) return false;
  std::string chunk;
  while (length) {
    chunk.clear();
    if (!next(&chunk) || chunk.empty() ||
        chunk.size() > (1ULL << 20) || chunk.size() > length)
      return false;
    if (!WriteAll(fd, chunk, options)) return false;
    length -= chunk.size();
  }
  if (context) {
    context->BeforeTerminal();
    *context->State() = ResponseState::kComplete;
  }
  return true;
}

namespace {
struct ErrorInfo {
  const char* reason;
  const char* type;
  const char* code;
};

ErrorInfo ErrorForStatus(int status) {
  switch (status) {
    case 400:
      return {"Bad Request", "invalid_request_error", "invalid_request"};
    case 401:
      return {"Unauthorized", "authentication_error", "unauthorized"};
    case 403:
      return {"Forbidden", "permission_error", "forbidden"};
    case 404:
      return {"Not Found", "invalid_request_error", "not_found"};
    case 405:
      return {"Method Not Allowed", "invalid_request_error",
              "method_not_allowed"};
    case 406:
      return {"Not Acceptable", "invalid_request_error", "not_acceptable"};
    case 415:
      return {"Unsupported Media Type", "invalid_request_error",
              "unsupported_media_type"};
    case 417:
      return {"Expectation Failed", "invalid_request_error", "expectation_failed"};
    case 408:
      return {"Request Timeout", "timeout_error", "request_timeout"};
    case 409:
      return {"Conflict", "conflict_error", "request_conflict"};
    case 413:
      return {"Content Too Large", "invalid_request_error", "body_too_large"};
    case 429:
      return {"Too Many Requests", "rate_limit_error", "capacity_exhausted"};
    case 502:
      return {"Bad Gateway", "server_error", "upstream_error"};
    case 503:
      return {"Service Unavailable", "service_unavailable_error",
              "service_unavailable"};
    case 504:
      return {"Gateway Timeout", "server_error", "gateway_timeout"};
    default:
      return {"Internal Server Error", "server_error", "internal_error"};
  }
}
}  // namespace

bool HasUnknownOutcome(std::string_view error_code) noexcept {
  return error_code.ends_with("_commit_unknown") ||
         error_code.ends_with("_outcome_unknown");
}

std::string ErrorJson(int status, const std::string& message,
                      std::string_view error_code, std::string_view param) {
  const auto info = ErrorForStatus(status);
  return "{\"error\":{\"message\":\"" + JsonEscape(message) + "\",\"type\":\"" +
         info.type + "\",\"code\":\"" +
         JsonEscape(std::string(error_code.empty() ? info.code : error_code)) +
         "\",\"param\":" +
         (param.empty() ? "null"
                        : "\"" + JsonEscape(std::string(param)) + "\"") +
         "}}";
}

std::string HttpResponseContext::StreamError(int status,
                                             const std::string& message,
                                             std::string_view code,
                                             std::string_view param) {
  if (ChatKitStream()) {
    const bool retry = !HasUnknownOutcome(code) &&
                       (status >= 500 || status == 409 || status == 429);
    return "data: {\"type\":\"error\",\"code\":\"custom\",\"message\":\"" +
           JsonEscape(message) +
           "\",\"allow_retry\":" + (retry ? "true" : "false") + "}\r\n\r\n";
  }
  if (TranscriptionStream())
    return "event: error\r\ndata: {\"type\":\"error\",\"code\":\"" +
        JsonEscape(std::string(code)) + "\",\"message\":\"" +
        JsonEscape(message) + "\",\"param\":" +
        (param.empty() ? "null" : '"' + JsonEscape(std::string(param)) + '"') +
        "}\r\n\r\n";
  if (stream_error_renderer_)
    return stream_error_renderer_(stream_error_owner_, status, message, code,
                                  param);
  return "data: " + ErrorJson(status, message, code, param) +
         "\r\n\r\ndata: [DONE]\r\n\r\n";
}

void SendError(int fd, const ObjectReply& reply) {
  WriteOptions options;
  options.suppress_automatic_retry =
      reply.value.GetBool("suppress_automatic_retry");
  SendError(fd, reply.http_status, reply.ClientMessage(), options,
            reply.ClientCode(), reply.value.GetString("param"));
}

void SendError(int fd, int code, const std::string& message,
               const WriteOptions& options, std::string_view error_code,
               std::string_view param, std::string_view allow) {
  SendError(fd, code, message, options, error_code, param, allow, false);
}

void SendError(int fd, int code, const std::string& message,
               const WriteOptions& options, std::string_view error_code,
               std::string_view param, std::string_view allow, bool no_store) {
  if (error_code.empty()) error_code = ErrorForStatus(code).code;
  if (auto* context = HttpResponseContext::Current(fd)) {
    context->ObserveError(code, message, error_code);
    context->StopHeartbeats();
    std::fprintf(stderr, "[q4t][http] trace_id=%s status=%d error=%.*s\n",
                 context->TraceId().c_str(), code,
                 static_cast<int>(error_code.size()), error_code.data());
    if (*context->State() == ResponseState::kStreaming) {
      const std::string tail =
          context->StreamError(code, message, error_code, param);
      context->BeforeTerminal();
      *context->State() = ResponseState::kTerminal;
      if (WriteAll(fd, tail, options) && context->ChatKitStream())
        *context->State() = ResponseState::kComplete;
      return;
    }
    if (*context->State() != ResponseState::kUnsent) return;
  }
  SendFixedResponse(fd, code, ErrorForStatus(code).reason,
                    ErrorJson(code, message, error_code, param),
                    "application/json", options, allow, {}, no_store,
                    options.suppress_automatic_retry ||
                        HasUnknownOutcome(error_code));
}

void SendStreamError(int fd, ResponseState* state, int status,
                     const std::string& message, const WriteOptions& options,
                     std::string_view error_code) {
  if (auto* context = HttpResponseContext::Current(fd)) {
    context->ObserveError(status, message, error_code);
    context->StopHeartbeats();
  }
  if (*state != ResponseState::kStreaming) return;
  auto* context = HttpResponseContext::Current(fd);
  const std::string tail =
      context ? context->StreamError(status, message, error_code)
              : "data: " + ErrorJson(status, message, error_code) +
                    "\r\n\r\ndata: [DONE]\r\n\r\n";
  if (auto* context = HttpResponseContext::Current(fd))
    context->BeforeTerminal();
  *state = ResponseState::kTerminal;
  WriteAll(fd, tail, options);
}

void SendResponseParseError(int fd, bool stream, ResponseState* state,
                            const std::string& message,
                            const WriteOptions& options, std::string_view code,
                            int http_status) {
  if (*state != (stream ? ResponseState::kStreaming : ResponseState::kUnsent))
    return;
  if (stream) {
    SendStreamError(fd, state, http_status, message, options, code);
  } else {
    SendError(fd, http_status, message, options, code);
    *state = ResponseState::kTerminal;
  }
}

// OpenAI SSE data chunk for a streaming completion.
void AppendStreamObfuscation(std::string* object) {
  const auto random = NewRequestId("");
  const size_t padding = 128 - ((object->size() + 18) % 128) +
                         ((random[0] & 1) ? 128 : 0);
  std::string value;
  while (value.size() < padding) value += NewRequestId("");
  value.resize(padding);
  *object += ",\"obfuscation\":\"" + value + '"';
}

std::string SseChunk(const std::string& id, const std::string& model,
                     const std::string& delta_role, const std::string& content,
                     const std::string& finish_reason, int index,
                     int64_t created, bool include_usage, bool obfuscate) {
  std::string delta = "{";
  if (!delta_role.empty()) {
    delta += "\"role\":\"" + JsonEscape(delta_role) + "\",";
  }
  delta += "\"content\":\"" + JsonEscape(content) + "\"}";
  return SseDeltaChunk(id, model, delta, finish_reason, index, created,
                       include_usage, "null", obfuscate);
}

std::string SseDeltaChunk(const std::string& id, const std::string& model,
                          const std::string& delta_json,
                          const std::string& finish_reason, int index,
                          int64_t created, bool include_usage,
                          std::string_view logprobs_json, bool obfuscate,
                          bool omit_finish_reason) {
  std::string choice =
      "{\"index\":" + std::to_string(index) + ",\"delta\":" + delta_json;
  if (!finish_reason.empty()) {
    choice += ",\"finish_reason\":\"" + finish_reason + "\"";
  } else if (!omit_finish_reason) {
    choice += ",\"finish_reason\":null";
  }
  choice += ",\"logprobs\":" + std::string(logprobs_json) + '}';
  std::string obj = "{\"id\":\"" + JsonEscape(id) +
                    "\",\"object\":\"chat.completion.chunk\","
                    "\"created\":" +
                    std::to_string(created ? created : std::time(nullptr)) +
                    ",\"model\":\"" + JsonEscape(model) + "\",\"choices\":[" +
                    choice + "],\"service_tier\":\"default\"" +
                    (include_usage ? ",\"usage\":null" : "");
  if (obfuscate) AppendStreamObfuscation(&obj);
  obj += '}';
  return "data: " + obj + "\r\n\r\n";
}

std::string SseUsageChunk(const std::string& id, const std::string& model,
                          int64_t created, std::string_view usage_json) {
  return "data: {\"id\":\"" + JsonEscape(id) +
         "\",\"object\":\"chat.completion.chunk\",\"created\":" +
         std::to_string(created) + ",\"model\":\"" + JsonEscape(model) +
         "\",\"service_tier\":\"default\",\"choices\":[],\"usage\":" +
         std::string(usage_json) + "}\r\n\r\n";
}

}  // namespace q4t::server::detail
