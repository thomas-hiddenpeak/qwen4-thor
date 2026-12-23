// Run with the production server library and no model. Only this process's
// soft limits are changed. No new listener may survive a failed service loop.
#include <arpa/inet.h>
#include <poll.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <unistd.h>

#include <atomic>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <future>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>

#include "contract_access.h"
#include "q4t/server/lifetime.h"

namespace {
using namespace std::chrono_literals;
using q4t::server::ChatServer;
using q4t::server::HttpConnectionClass;
using q4t::server::ScopeExit;
using Access = q4t::server::ServeContractAccess;

std::atomic<int> inject{0};
std::atomic<int> failures{0};
std::atomic<int> invalid_polls{0};

void Check(bool good, const char* message) {
  if (!good) throw std::runtime_error(message);
}

class Limit {
 public:
  explicit Limit(int resource, rlim_t value = 0) : resource_(resource) {
    Check(getrlimit(resource, &original_) == 0, "read limit");
    auto limited = original_;
    limited.rlim_cur = value;
    Check(setrlimit(resource, &limited) == 0, "apply limit");
  }
  ~Limit() {
    if (setrlimit(resource_, &original_)) std::terminate();
  }
  Limit(const Limit&) = delete;
  Limit& operator=(const Limit&) = delete;

 private:
  int resource_;
  rlimit original_{};
};

int Client() {
  const int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
  Check(fd >= 0, "socket");
  const timeval timeout{2, 0};
  Check(!setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)),
        "receive timeout");
  return fd;
}

void Connect(int fd, int port) {
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = htons(port);
  Check(!connect(fd, reinterpret_cast<sockaddr*>(&address), sizeof(address)),
        "connect");
}

std::string Live(int fd) {
  constexpr char request[] =
      "GET /livez HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";
  Check(send(fd, request, sizeof(request) - 1, MSG_NOSIGNAL) ==
            sizeof(request) - 1,
        "request");
  std::string response;
  char buffer[1024];
  for (;;) {
    const auto count = recv(fd, buffer, sizeof(buffer), 0);
    if (count == 0) return response;
    Check(count > 0, "incomplete response");
    response.append(buffer, count);
  }
}

void Probe(int error) {
  ChatServer server;
  Access::Configure(server);
  Check(Access::ReserveListeners(server).ok(), "reserve");
  auto run = std::async(std::launch::async, [&] { return server.Run(); });
  ScopeExit stop([&] { server.RequestStop(); });
  const auto deadline = std::chrono::steady_clock::now() + 2s;
  while (Access::Port(server) < 0) {
    Check(std::chrono::steady_clock::now() < deadline, "publish");
    std::this_thread::sleep_for(1ms);
  }
  const int port = Access::Port(server);
  const int fd = Client();
  ScopeExit close_client([&] { close(fd); });
  failures = 0;
  if (error == EAGAIN) {
    Limit limit(RLIMIT_NPROC);
    Connect(fd, port);
    const auto reply = Live(fd);
    Check(reply.starts_with("HTTP/1.1 503 ") &&
              reply.contains("\"code\":\"capacity_exhausted\"") &&
              Access::ConnectionRejected(
                  server, HttpConnectionClass::kUnclassified) == 1,
          "task shortage must reject only the new connection");
  } else {
    {
      // Count real EMFILE failures. Inject the other errors only at accept4.
      std::optional<Limit> limit;
      if (error == EMFILE)
        limit.emplace(RLIMIT_NOFILE, 3);
      else
        inject = error;
      Connect(fd, port);
      while (!failures && std::chrono::steady_clock::now() < deadline)
        std::this_thread::sleep_for(1ms);
      Check(failures > 0, "accept did not fail");
      if (error == EBADF || error == EINVAL) {
        Check(run.wait_for(2s) == std::future_status::ready &&
                  !run.get().ok() && Access::Empty(server),
              "permanent listener failure must still stop");
        return;
      }
      if (error != ECONNABORTED) {
        const auto start = std::chrono::steady_clock::now();
        const int initial = failures.load();
        std::this_thread::sleep_for(125ms);
        const auto elapsed = std::chrono::steady_clock::now() - start;
        Check(failures - initial <= 1 + elapsed / 20ms, "accept busy loop");
      }
      if (error == EMFILE) {
        Limit below_poll_size(RLIMIT_NOFILE);
        const auto start = std::chrono::steady_clock::now();
        std::this_thread::sleep_for(125ms);
        const auto elapsed = std::chrono::steady_clock::now() - start;
        Check(invalid_polls > 0 && invalid_polls <= 1 + elapsed / 20ms,
              "missing or unbounded poll retry");
      }
      inject = 0;
    }
    Check(Live(fd).starts_with("HTTP/1.1 200 "), "pending connection");
  }
  const int next = Client();
  ScopeExit close_next([&] { close(next); });
  Connect(next, port);
  Check(Live(next).starts_with("HTTP/1.1 200 "), "recover");
  stop.Run();
  Check(run.wait_for(3s) == std::future_status::ready && run.get().ok() &&
            Access::Empty(server),
        "drain");
}
}  // namespace

extern "C" int __real_poll(pollfd*, nfds_t, int);
extern "C" int __wrap_poll(pollfd* fds, nfds_t count, int timeout) {
  const int result = __real_poll(fds, count, timeout);
  if (result > 0 && count == 2 && inject == EINVAL) {
    ++failures;
    errno = EINVAL;
    return -1;
  }
  if (result < 0 && count == 2 && errno == EINVAL) ++invalid_polls;
  return result;
}

extern "C" int __real_accept4(int, sockaddr*, socklen_t*, int);
extern "C" int __wrap_accept4(int fd, sockaddr* address, socklen_t* size,
                              int flags) {
  if (const int error = inject.load(); error && error != EINVAL) {
    if (error == ECONNABORTED) inject = 0;
    ++failures;
    errno = error;
    return -1;
  }
  const int result = __real_accept4(fd, address, size, flags);
  if (result < 0 && errno == EMFILE) ++failures;
  return result;
}

int main() {
  if (!getuid()) return 2;
  int failed = 0;
  for (int error :
       {EAGAIN, EMFILE, ENFILE, ENOBUFS, ENOMEM, ECONNABORTED, EBADF, EINVAL}) {
    inject = 0;
    invalid_polls = 0;
    try {
      Probe(error);
      std::printf("PASS errno=%d failures=%d poll_errors=%d\n", error,
                  failures.load(), invalid_polls.load());
    } catch (const std::exception& ex) {
      std::printf("FAIL errno=%d %s\n", error, ex.what());
      ++failed;
    }
  }
  return failed ? 1 : 0;
}
