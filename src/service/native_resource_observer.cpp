#include "native_resource_observer.h"

#include <signal.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstring>
#include <stdexcept>

#include "native_access.h"

namespace q4t::service::native::resources {
namespace {
constexpr uint64_t kSecond = 1'000'000'000;
constexpr uint64_t kDeadline = 2 * kSecond;
constexpr auto kFailure = "resource_observation_unavailable";
constexpr auto kTimeout = "resource_observation_timeout";

OwnedFd Claim(const std::string& service) {
  // Both sides hold the same claim. Even a child stuck in a kernel read
  // outliving its owner continues to occupy the single service slot.
  OwnedFd fd(socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0));
  const auto name =
      "q4t-resource-io-" + std::to_string(geteuid()) + "-" + service;
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  Check(fd.Get() >= 0 && name.size() < sizeof(address.sun_path), kFailure);
  std::memcpy(address.sun_path + 1, name.data(), name.size());
  Check(bind(fd.Get(), reinterpret_cast<sockaddr*>(&address),
             offsetof(sockaddr_un, sun_path) + 1 + name.size()) == 0,
        "resource reader busy");
  return fd;
}

void Isolate(int fd, int claim, pid_t parent) {
  if (fd > claim) std::swap(fd, claim);
  if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent ||
      prctl(PR_SET_DUMPABLE, 0) || prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) ||
      (fd && close_range(0, fd - 1, 0)) ||
      (fd + 1 < claim && close_range(fd + 1, claim - 1, 0)) ||
      close_range(claim + 1, ~0u, 0))
    _exit(1);
}
}  // namespace

Observer::Observer(std::string directory, std::string service,
                   std::string digest)
    : directory_(std::move(directory)),
      service_(std::move(service)),
      digest_(std::move(digest)) {
  Check(AccessUuid(service_) && !directory_.empty() &&
            directory_.size() <= 4096 &&
            (digest_.empty() || AccessHash(digest_)),
        "invalid resource observer");
}
Observer::~Observer() { Close(); }

void Observer::Start(uint64_t now) {
  struct sigaction action {};
  Check(sigaction(SIGCHLD, nullptr, &action) == 0 &&
            action.sa_handler == SIG_DFL && !(action.sa_flags & SA_NOCLDWAIT),
        kFailure);
  auto claim = Claim(service_);
  int pair[2];
  Check(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
        kFailure);
  OwnedFd input(pair[0]), output(pair[1]);
  const auto owner = getpid();
  const auto pid = fork();
  if (pid == 0) {
    Isolate(output.Get(), claim.Get(), owner);
    try {
      const auto result = Inspect(directory_, service_, digest_);
      Check(getppid() == owner && Encode(result).size() <= 16384, kFailure);
      Send(output.Get(), result);
      _exit(0);
    } catch (...) {
      _exit(1);
    }
  }
  Check(pid > 0, kFailure);
  child_ = pid;
  channel_ = std::move(input);
  claim_ = std::move(claim);
  start_ = now;
  discard_ = signalled_ = false;
}

bool Observer::Reap(int* status) noexcept {
  if (child_ < 0) return true;
  const auto p = waitpid(child_, status, WNOHANG);
  if (p == child_) {
    child_ = -1;
    claim_.Reset();
    return true;
  }
  if (p < 0 && errno != EINTR) {
    // Unknown ownership is never permission to signal a recycled PID.
    discard_ = signalled_ = true;
    valid_until_ = 0;
    reason_ = "resource_reap_pending";
  }
  return false;
}

void Observer::Stop(const char* reason) noexcept {
  reason_ = reason;
  valid_until_ = 0;
  channel_.Reset();
  discard_ = true;
  // This owner is the sole waiter and SIGCHLD must remain at its default.
  if (child_ >= 0 && !signalled_ &&
      (kill(child_, SIGKILL) == 0 || errno == ESRCH))
    signalled_ = true;
}

void Observer::Complete(uint64_t now, int status) {
  OwnedFd input = std::move(channel_);
  Check(WIFEXITED(status) && WEXITSTATUS(status) == 0, kFailure);
  auto value = Receive(input.Get(), 0);
  Check(Encode(value).size() <= 16384, kFailure);
  uint64_t sampled = start_;
  if (digest_.empty()) {
    Check(
        w::HasKeys(value, {"format", "binding_sha256", "revision",
                           "kernel_verified", "outer_empty", "service_empty",
                           "physical_ram_limit", "high_bytes", "max_bytes",
                           "pids_max", "model_actions", "device_authorized"}) &&
            Text(value, "format") == "q4t-resource-verification-v1" &&
            value.GetBool("kernel_verified") && Integer(value, "pids_max") &&
            Integer(value, "high_bytes") &&
            Integer(value, "high_bytes") <= Integer(value, "max_bytes") &&
            AccessHash(Text(value, "binding_sha256")),
        kFailure);
    Integer(value, "revision");
    for (auto name : {"kernel_verified", "outer_empty", "service_empty"})
      Check(profiles::Member(value, name).IsBool(), kFailure);
    for (auto name :
         {"physical_ram_limit", "model_actions", "device_authorized"})
      Check(profiles::Member(value, name).IsBool() && !value.GetBool(name),
            kFailure);
  } else {
    profiles::Monitor::CheckSample(value, now, digest_);
    sampled = Integer(value, "sampled_monotonic_ns");
    Check(sampled >= start_, kFailure);
  }
  Check(Now() - start_ < kDeadline, kTimeout);
  result_ = std::move(value);
  valid_until_ = sampled + kDeadline;
  reason_ = "";
  next_ = now + kSecond;
}

void Observer::Step(bool allow_start) noexcept {
  if (closed_) return;
  const auto now = Now();
  try {
    if (Busy()) {
      int status = 0;
      const bool done = Reap(&status);
      if (!discard_ && now - start_ >= kDeadline) Stop(kTimeout);
      if (!done) return;
      next_ = now + 5 * kSecond;
      if (!discard_) Complete(now, status);
    } else if (allow_start && now >= next_) {
      Start(now);
    }
    if (valid_until_ && now >= valid_until_) {
      valid_until_ = 0;
      reason_ = "resource_observation_expired";
    }
  } catch (...) {
    Stop(kFailure);
    next_ = now + 5 * kSecond;
  }
}

const Json* Observer::Snapshot() const {
  return !closed_ && valid_until_ && Now() < valid_until_ ? &result_ : nullptr;
}

bool Observer::Close() noexcept {
  closed_ = true;
  int status = 0;
  const bool done = Reap(&status);
  Stop("resource_observation_closed");
  return done;
}

BoundMonitor::BoundMonitor(profiles::Runtime& runtime, const Json& binding)
    : domain_(Validate(binding)),
      observer_(Text(binding, "directory"), runtime.Service(),
                domain_.binding_sha256),
      monitor_(runtime, domain_) {
  Check(Text(profiles::Member(binding, "publication"), "service_id") ==
            runtime.Service(),
        "resource service differs");
}

profiles::Action BoundMonitor::Tick(uint64_t generation,
                                    const std::string& capacity, bool ready,
                                    std::optional<profiles::Sample> host) {
  if (closed_) return profiles::Action::kHold;
  observer_.Step();
  return monitor_.Tick(
      Now(), {generation, capacity, ready, host, observer_.Snapshot()});
}

Json ReadOnce(const std::string& directory, const std::string& service,
              const std::string& digest) {
  Observer reader(directory, service, digest);
  const auto start = Now();
  reader.Step();
  while (reader.Busy() && Now() - start < kDeadline) {
    usleep(2000);
    reader.Step(false);
  }
  const auto* value = reader.Snapshot();
  if (value && !reader.Busy() && Now() - start < kDeadline) return *value;
  const auto* reason =
      reader.Busy() || !*reader.Reason() ? kTimeout : reader.Reason();
  // A pending kernel read retains the claim after a bounded CLI exit.
  const auto end = Now() + 200'000'000;
  while (!reader.Close() && Now() < end) usleep(2000);
  throw std::runtime_error(reason);
}
}  // namespace q4t::service::native::resources
