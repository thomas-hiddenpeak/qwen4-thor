#include "q4t/service/ingress_duplex.h"

#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <fstream>
#include <future>
#include <iterator>
#include <stdexcept>
#include <thread>

#include "q4t/test.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::ingress;
using namespace std::chrono_literals;
struct Pair {
  OwnedFd a, b;
  Pair() {
    int fd[2];
    if (::socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0,
                     fd) != 0)
      throw std::runtime_error("socketpair");
    a = OwnedFd(fd[0]); b = OwnedFd(fd[1]);
    const int capacity = 4096;
    for (int endpoint : fd)
      ::setsockopt(endpoint, SOL_SOCKET, SO_SNDBUF, &capacity, sizeof(capacity));
  }
};
bool Put(int fd, std::string_view bytes) {
  const auto deadline = Clock::now() + 2s;
  while (!bytes.empty() && Clock::now() < deadline) {
    const auto n = ::send(fd, bytes.data(), bytes.size(), MSG_NOSIGNAL);
    if (n > 0) bytes.remove_prefix(n);
    else if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
      pollfd event{fd, POLLOUT, 0};
      ::poll(&event, 1, 10);
    } else return false;
  }
  return bytes.empty();
}
std::string Take(int fd, size_t size) {
  std::string output(size, '\0');
  size_t offset = 0;
  const auto deadline = Clock::now() + 2s;
  while (offset < size && Clock::now() < deadline) {
    const auto n = ::recv(fd, output.data() + offset, size - offset, 0);
    if (n > 0) offset += n;
    else if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
      pollfd event{fd, POLLIN, 0};
      ::poll(&event, 1, 10);
    } else break;
  }
  output.resize(offset);
  return output;
}
DuplexLimits Short() { return {1000ms, 500ms, 2000ms, 8ULL << 30}; }
}  // namespace

Q4T_TEST(http_early_error_sent_before_half_close) {
  Pair pair;
  const auto reply = UnavailableResponse();
  ServeConnection(pair.b.Get(), false, nullptr,
                  [](Connection&, bool&) { throw std::runtime_error("peer"); });
  Q4T_CHECK(Take(pair.a.Get(), reply.size() + 1) == reply);
  return true;
}

Q4T_TEST(http_exception_after_forward_does_not_invite_another_write) {
  Pair pair;
  ServeConnection(pair.b.Get(), false, nullptr,
                  [](Connection& client, bool&) {
                    client.unsafe_request_forwarded = true;
                    throw std::runtime_error("peer");
                  });
  const auto reply = Take(pair.a.Get(), 1024);
  Q4T_CHECK(reply.starts_with("HTTP/1.1 503 "));
  Q4T_CHECK(reply.find("X-Should-Retry: false\r\n") != reply.npos);
  Q4T_CHECK(reply.find("Retry-After:") == reply.npos);
  return true;
}

Q4T_TEST(ingress_relays_client_quota_on_success_and_rejection) {
  const std::string fields =
      "x-ratelimit-limit-requests: 60\r\nx-ratelimit-limit-tokens: 500\r\n"
      "x-ratelimit-remaining-requests: 0\r\n"
      "x-ratelimit-remaining-tokens: 483\r\n"
      "x-ratelimit-reset-requests: 38000ms\r\n"
      "x-ratelimit-reset-tokens: 38000ms\r\n";
  for (const auto status : {200, 429}) {
    Pair backend, downstream;
    Connection client(downstream.b.Get());
    client.http11 = true;
    client.keep_alive = true;
    bool started = false;
    const auto raw = "HTTP/1.1 " + std::to_string(status) + " Response\r\n" +
                     fields + "Content-Length: 2\r\n\r\n{}";
    Q4T_CHECK(Relay(backend.a.Get(), client, 1, "quota", &started, false, raw));
    shutdown(downstream.b.Get(), SHUT_WR);
    const auto reply = Take(downstream.a.Get(), 2048);
    Q4T_CHECK(started && reply.starts_with(raw.substr(0, 12)) &&
              reply.ends_with("\r\n\r\n{}"));
    size_t start = 0;
    while (start < fields.size()) {
      const auto end = fields.find("\r\n", start) + 2;
      const auto field = fields.substr(start, end - start);
      Q4T_CHECK(reply.contains(field) &&
                reply.find(field) == reply.rfind(field));
      start = end;
    }
  }
  Pair backend, downstream;
  Connection client(downstream.b.Get());
  client.http11 = true;
  client.keep_alive = true;
  bool started = false;
  const std::string raw =
      "HTTP/1.1 200 OK\r\n" + fields +
      "X-RateLimit-Remaining-Tokens: 482\r\n"
      "Connection: x-ratelimit-reset-requests\r\n"
      "Content-Length: 2\r\n\r\n{}";
  Q4T_CHECK(Relay(backend.a.Get(), client, 1, "quota", &started, false, raw));
  shutdown(downstream.b.Get(), SHUT_WR);
  const auto reply = Take(downstream.a.Get(), 2048);
  Q4T_CHECK(started && reply.ends_with("\r\n\r\n{}") &&
            reply.contains("x-ratelimit-limit-requests: 60\r\n") &&
            !reply.contains("483") && !reply.contains("482") &&
            !reply.contains("x-ratelimit-reset-requests"));
  return true;
}

Q4T_TEST(ingress_requires_one_unambiguous_chat_history_field) {
  const std::string field =
      "X-Q4T-Chat-History: 0123456789abcdef0123456789abcdef\r\n";
  for (const auto& head :
       {"200 OK\r\n" + field, "200 OK\r\n" + field + field,
        "200 OK\r\n" + field + "Connection: x-q4t-chat-history\r\n",
        "200 OK\r\n" + field + "x-q4t-chat-history: invalid\r\n",
        std::string("200 OK\r\nX-Q4T-Chat-History: bad\r\n"),
        "404 Missing\r\n" + field}) {
    Pair backend, downstream;
    Connection client(downstream.b.Get());
    client.http11 = true;
    client.keep_alive = true;
    bool started = false;
    const bool valid = head == "200 OK\r\n" + field;
    const auto raw = "HTTP/1.1 " + head + "Content-Length: 2\r\n\r\n{}";
    Q4T_CHECK(Relay(backend.a.Get(), client, 1, "history-id", &started,
                    false, raw) == valid);
    shutdown(downstream.b.Get(), SHUT_WR);
    const auto wire = Take(downstream.a.Get(), 1024);
    Q4T_CHECK(wire.contains(field) == valid);
    Q4T_CHECK(started);
    if (valid) {
      Q4T_CHECK(wire.starts_with("HTTP/1.1 200 ") && wire.ends_with("\r\n\r\n{}"));
    } else {
      Q4T_CHECK(wire.starts_with("HTTP/1.1 503 ") &&
                wire.contains("service_binding_unavailable"));
    }
  }
  return true;
}

Q4T_TEST(ingress_relays_upstream_no_retry_only_for_errors) {
  struct Case {
    int status;
    const char* headers;
    bool suppress;
    bool delay;
  };
  for (const auto& item :
       {Case{504, "X-Should-Retry: false\r\n", true, false},
        Case{503, "Retry-After: 3\r\n", false, true},
        Case{503, "Retry-After: 3\r\nx-should-retry: false\r\n", true, false},
        Case{504, "X-Should-Retry: false\r\nx-should-retry: false\r\n", true,
             false},
        Case{503, "X-Should-Retry: true\r\n", false, false},
        Case{200, "X-Should-Retry: false\r\n", false, false}}) {
    Pair backend, downstream;
    Connection client(downstream.b.Get());
    client.unsafe_request_forwarded = true;
    client.http11 = true;
    client.keep_alive = true;
    bool started = false;
    const auto raw = "HTTP/1.1 " + std::to_string(item.status) +
                     " Response\r\n" + item.headers +
                     "Content-Length: 2\r\n\r\n{}";
    Q4T_CHECK(Relay(backend.a.Get(), client, 1, "receipt-id", &started,
                    false, raw));
    shutdown(downstream.b.Get(), SHUT_WR);
    const auto reply = Take(downstream.a.Get(), 1024);
    Q4T_CHECK(started && reply.starts_with(raw.substr(0, 12)) &&
              reply.ends_with("\r\n\r\n{}"));
    const std::string no_retry = "X-Should-Retry: false\r\n";
    Q4T_CHECK(reply.contains(no_retry) == item.suppress);
    Q4T_CHECK(reply.find(no_retry) == reply.rfind(no_retry));
    Q4T_CHECK(!reply.contains("X-Should-Retry: true"));
    Q4T_CHECK(reply.contains("Retry-After: 3\r\n") == item.delay);
    Q4T_CHECK(reply.contains("X-Request-Id: receipt-id\r\n"));
  }
  return true;
}

Q4T_TEST(ingress_ambiguous_write_rejects_hop_by_hop_retry_directive) {
  Pair upstream, downstream;
  Connection client(downstream.b.Get());
  client.unsafe_request_forwarded = true;
  bool started = false;
  const auto raw = "HTTP/1.1 504 Response\r\nX-Should-Retry: false\r\n"
                   "Connection: x-should-retry\r\nContent-Length: 2\r\n\r\n{}";
  Q4T_CHECK(!Relay(upstream.a.Get(), client, 1, "write-id", &started, false,
                   raw));
  shutdown(downstream.b.Get(), SHUT_WR);
  const auto reply = Take(downstream.a.Get(), 1024);
  Q4T_CHECK(started && reply.starts_with("HTTP/1.1 503 ") &&
            reply.contains("service_binding_unavailable") &&
            reply.contains("X-Should-Retry: false\r\n"));
  return true;
}

Q4T_TEST(http_started_stream_preserves_its_only_response) {
  Pair pair;
  constexpr std::string_view stream =
      "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\ndata: x\n\n";
  ServeConnection(pair.b.Get(), false, nullptr,
                  [&](Connection& client, bool& started) {
                    client.Send(stream, Clock::now() + 1s, &started);
                    throw std::runtime_error("peer");
                  });
  Q4T_CHECK(Take(pair.a.Get(), stream.size() + 1) == stream);
  return true;
}

Q4T_TEST(http_failed_tls_setup_sends_no_plaintext_response) {
  Pair pair;
  bool dispatched = false;
  ServeConnection(pair.b.Get(), true, nullptr,
                  [&](Connection&, bool&) { dispatched = true; });
  Q4T_CHECK(!dispatched && Take(pair.a.Get(), 1).empty());
  return true;
}

Q4T_TEST(duplex_preserves_upgrade_tails_and_bidirectional_bytes) {
  Pair client, backend;
  Connection connection(client.b.Get());
  auto relay = std::async(std::launch::async, [&] {
    return RelayDuplex(backend.b.Get(), connection, "client-tail", "server-tail",
                       Short());
  });
  Q4T_CHECK(Take(client.a.Get(), 11) == "server-tail");
  Q4T_CHECK(Take(backend.a.Get(), 11) == "client-tail");
  const auto send = [&](int fd, char outgoing, char incoming) {
    for (int i = 0; i < 128; ++i) {
      if (!Put(fd, std::string(4096, outgoing)) ||
          Take(fd, 4096) != std::string(4096, incoming)) return false;
    }
    return true;
  };
  auto upstream = std::async(std::launch::async,
                              [&] { return send(backend.a.Get(), 's', 'c'); });
  Q4T_CHECK(send(client.a.Get(), 'c', 's') && upstream.get());
  ::shutdown(backend.a.Get(), SHUT_WR);
  const auto result = relay.get();
  Q4T_CHECK(result.reason == DuplexEnd::kUpstreamEof);
  Q4T_CHECK(result.client_received == 524299 && result.client_sent == 524299 &&
            result.upstream_received == 524299 && result.upstream_sent == 524299);
  Q4T_CHECK(result.peak_to_client <= kDuplexBufferBytes &&
            result.peak_to_upstream <= kDuplexBufferBytes);
  return true;
}

Q4T_TEST(duplex_final_upstream_bytes_drain_before_eof) {
  Pair client, backend;
  Connection connection(client.b.Get());
  auto relay = std::async(std::launch::async, [&] {
    return RelayDuplex(backend.b.Get(), connection, "", "", Short());
  });
  auto writer = std::async(std::launch::async, [&] {
    const bool ok = Put(backend.a.Get(), std::string(100000, 'x'));
    ::shutdown(backend.a.Get(), SHUT_WR);
    return ok;
  });
  Q4T_CHECK(Take(client.a.Get(), 100000) == std::string(100000, 'x'));
  Q4T_CHECK(writer.get());
  const auto result = relay.get();
  Q4T_CHECK(result.reason == DuplexEnd::kUpstreamEof &&
            result.client_sent == 100000);
  return true;
}

Q4T_TEST(duplex_idle_and_absolute_session_deadlines_are_distinct) {
  for (const bool session : {false, true}) {
    Pair client, backend;
    Connection connection(client.b.Get());
    auto limits = Short();
    if (session) limits.session = 30ms;
    else limits.idle = 30ms;
    const auto begin = Clock::now();
    const auto result = RelayDuplex(backend.b.Get(), connection, "", "", limits);
    Q4T_CHECK(result.reason == (session ? DuplexEnd::kSessionDeadline
                                        : DuplexEnd::kIdleDeadline));
    Q4T_CHECK(Clock::now() - begin >= 30ms && Clock::now() - begin < 300ms);
  }
  return true;
}

Q4T_TEST(duplex_stuck_consumer_does_not_block_other_direction) {
  Pair client, backend;
  Connection connection(client.b.Get());
  auto limits = Short();
  limits.stalled_write = 100ms;
  auto relay = std::async(std::launch::async, [&] {
    return RelayDuplex(backend.b.Get(), connection, "",
                       std::string(kDuplexBufferBytes, 'x'), limits);
  });
  // Client never reads. Its inbound audio can still reach the backend, but
  // that activity must not keep the blocked outbound buffer alive forever.
  Q4T_CHECK(Put(client.a.Get(), "audio") && Take(backend.a.Get(), 5) == "audio");
  const auto result = relay.get();
  Q4T_CHECK(result.reason == DuplexEnd::kWriteDeadline);
  Q4T_CHECK(result.upstream_sent == 5 && result.client_sent < kDuplexBufferBytes);
  return true;
}

Q4T_TEST(duplex_stuck_backend_does_not_block_downstream_delivery) {
  Pair client, backend;
  Connection connection(client.b.Get());
  auto limits = Short();
  limits.stalled_write = 100ms;
  auto relay = std::async(std::launch::async, [&] {
    return RelayDuplex(backend.b.Get(), connection,
                       std::string(kDuplexBufferBytes, 'x'), "", limits);
  });
  Q4T_CHECK(Put(backend.a.Get(), "event") && Take(client.a.Get(), 5) == "event");
  const auto result = relay.get();
  Q4T_CHECK(result.reason == DuplexEnd::kWriteDeadline);
  Q4T_CHECK(result.client_sent == 5 && result.upstream_sent < kDuplexBufferBytes);
  return true;
}

Q4T_TEST(duplex_byte_limit_never_forwards_over_budget_tail) {
  for (const bool input : {false, true}) {
    Pair client, backend;
    Connection connection(client.b.Get());
    auto limits = Short();
    limits.bytes_per_direction = 4;
    Q4T_CHECK(Put(input ? client.a.Get() : backend.a.Get(), "abcde"));
    const auto result = RelayDuplex(backend.b.Get(), connection, "", "", limits);
    Q4T_CHECK(result.reason == DuplexEnd::kByteLimit);
    Q4T_CHECK(result.client_sent == 0 && result.upstream_sent == 0);
  }
  return true;
}

Q4T_TEST(duplex_client_eof_and_shutdown_do_not_replay_or_own_fds) {
  Pair client, backend;
  Connection connection(client.b.Get());
  ::shutdown(client.a.Get(), SHUT_WR);
  Q4T_CHECK(RelayDuplex(backend.b.Get(), connection, "", "", Short()).reason ==
            DuplexEnd::kClientEof);
  stopped = true;
  const auto result = RelayDuplex(backend.b.Get(), connection, "", "", Short());
  stopped = false;
  Q4T_CHECK(result.reason == DuplexEnd::kStopped);
  Q4T_CHECK(Put(backend.b.Get(), "still-owned"));
  Q4T_CHECK(Take(backend.a.Get(), 11) == "still-owned");
  return true;
}

Q4T_TEST(duplex_invalid_limits_do_not_consume_input) {
  Pair client, backend;
  Connection connection(client.b.Get());
  Q4T_CHECK(Put(client.a.Get(), "retained"));
  auto limits = Short();
  limits.session = 3600001ms;
  Q4T_CHECK(RelayDuplex(backend.b.Get(), connection, "", "", limits).reason ==
            DuplexEnd::kInvalidLimits);
  limits = Short();
  Q4T_CHECK(RelayDuplex(backend.b.Get(), connection,
                        std::string(kDuplexBufferBytes + 1, 'x'), "",
                        limits).reason == DuplexEnd::kInvalidLimits);
  Q4T_CHECK(Take(client.b.Get(), 8) == "retained");
  return true;
}

int main(int argc, char** argv) {
  ::signal(SIGPIPE, SIG_IGN);
  if (argc == 1) return q4t::test::RunAllTests();
  // CPU-only TLS peer controlled by the Python test through inherited sockets.
  // No listener, model or HTTP route; fds and certificate paths are test inputs.
  if (argc != 7) return 2;
  const std::string_view mode = argv[1];
  if (mode != "--tls-peer" && mode != "--http-error-peer") return 2;
  const auto file = [](const char* path) {
    std::ifstream stream(path, std::ios::binary);
    if (!stream) throw std::runtime_error("fixture file");
    return std::string(std::istreambuf_iterator<char>(stream), {});
  };
  try {
    std::string error;
    auto tls = TlsContext::Create({file(argv[2]), file(argv[3]), "", ""},
                                   "127.0.0.1", false, &error);
    if (!tls) return 3;
    OwnedFd client(std::stoi(argv[4])), upstream(std::stoi(argv[5]));
    if (mode == "--http-error-peer") {
      bool dispatched = false;
      ServeConnection(client.Get(), true, tls,
                      [&](Connection&, bool&) {
                        dispatched = true;
                        throw std::runtime_error("test handler");
                      });
      if (!dispatched) return 4;
      std::puts("{}");
      return 0;
    }
    Connection connection(client.Get());
    if (!connection.Handshake(tls)) return 4;
    auto limits = Short();
    limits.idle = 2000ms; limits.session = 6000ms;
    limits.stalled_write = std::chrono::milliseconds(std::stoi(argv[6]));
    const auto result = RelayDuplex(upstream.Get(), connection, "", "", limits);
    std::printf("{\"reason\":%d,\"client_sent\":%llu,\"upstream_sent\":%llu,"
                "\"peak_to_client\":%zu,\"peak_to_upstream\":%zu}\n",
                static_cast<int>(result.reason),
                static_cast<unsigned long long>(result.client_sent),
                static_cast<unsigned long long>(result.upstream_sent),
                result.peak_to_client, result.peak_to_upstream);
    return 0;
  } catch (...) { return 5; }
}
