#include "native_managed_health.h"

#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>

#include <algorithm>
#include <array>
#include <cerrno>

#include "native_selection.h"

namespace q4t::service::native::managed {
namespace {
constexpr auto kMissing = "core observation unavailable";
constexpr uint64_t kPeriod = 2'000'000'000;
constexpr uint64_t kTimeout = 1'500'000'000;

bool Again() {
  return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR;
}
}  // namespace

void CoreMonitor::VerifyOwner() const {
  ProcessRecord process;
  Check(Now() < deadline_ && ReadProcess(owner_.pid, &process).ok() &&
            process.identity == owner_ &&
            gateway::OwnsListener(owner_.pid, "127.0.0.1", port_,
                                  std::min(Now() + 200'000'000, deadline_)) &&
            Now() < deadline_,
        kMissing);
}

void CoreMonitor::Begin(bool readiness) {
  readiness_ = readiness;
  response_ = {};
  request_ = readiness ? "GET /readyz HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                         "Connection: close\r\n\r\n"
                       : "GET /healthz HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                         "Connection: close\r\n\r\n";
  peer_.Reset(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = htons(port_);
  Check(peer_.Get() >= 0 &&
            (!connect(peer_.Get(), reinterpret_cast<sockaddr*>(&address),
                      sizeof(address)) ||
             errno == EINPROGRESS),
        kMissing);
}

// At most one nonblocking send or receive per controller tick. Read EOF
// before acting on either a success or an explicit core fault.
bool CoreMonitor::Received() {
  if (!request_.empty()) {
    pollfd fd{peer_.Get(), POLLOUT, 0};
    const auto count = poll(&fd, 1, 0);
    if (!count || (count < 0 && errno == EINTR)) return false;
    Check(count == 1 && (fd.revents & POLLOUT) &&
              !(fd.revents & (POLLERR | POLLHUP | POLLNVAL)),
          kMissing);
    const auto n =
        send(peer_.Get(), request_.data(), request_.size(), MSG_NOSIGNAL);
    if (n < 0 && Again()) return false;
    Check(n > 0, kMissing);
    request_.remove_prefix(n);
    return false;
  }
  std::array<char, 4096> buffer;
  const auto n = recv(peer_.Get(), buffer.data(), buffer.size(), 0);
  if (n < 0 && Again()) return false;
  Check(n >= 0, kMissing);
  if (!n) return true;
  response_.Append(std::string_view(buffer.data(), size_t(n)), 8192, true);
  return false;
}

CoreStatus CoreMonitor::Classify() const {
  const auto value = response_.Parse(true);
  const bool failed = response_.Unavailable();
  const auto status = Text(value, "status");
  if (readiness_) {
    if (!w::HasKeys(value, {"status", "live", "ready"}))
      return CoreStatus::kUnknown;
    const bool ready = profiles::Flag(value, "ready");
    const bool live = profiles::Flag(value, "live");
    if (ready && live && status == "ready" && !failed)
      return CoreStatus::kReady;
    if (!ready && failed &&
        (status == "starting" || status == "draining" ||
         status == "unhealthy" || status == "memory_pressure" ||
         status == "memory_observation_unavailable"))
      return CoreStatus::kNotReady;
  } else {
    const bool gpu = profiles::Flag(value, "gpu_healthy");
    if (!failed && status == "ok" && gpu) return CoreStatus::kReady;
    if (failed && status == "unhealthy")
      return gpu ? CoreStatus::kPleUnavailable : CoreStatus::kCudaContext;
  }
  return CoreStatus::kUnknown;
}

void CoreMonitor::Step(ProcessIdentity owner, int port) noexcept {
  if (result_ == CoreStatus::kPleUnavailable ||
      result_ == CoreStatus::kCudaContext)
    return;
  try {
    const auto now = Now();
    if (peer_.Get() < 0) {
      if (now < next_) return;
      owner_ = owner;
      port_ = port;
      next_ = now + kPeriod;
      deadline_ = now + kTimeout;
      VerifyOwner();
      Begin(false);
      return;
    }
    Check(now < deadline_ && owner == owner_ && port == port_, kMissing);
    if (!Received()) return;
    VerifyOwner();
    const auto observed = Classify();
    if (!readiness_ && observed == CoreStatus::kReady) {
      Begin(true);
      return;
    }
    result_ = observed;
  } catch (...) {
    result_ = CoreStatus::kUnknown;
  }
  Cancel();
}
}  // namespace q4t::service::native::managed
