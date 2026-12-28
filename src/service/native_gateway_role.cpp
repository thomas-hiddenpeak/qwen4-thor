#include "native_gateway_role.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cstdlib>
#include <filesystem>

#include "native_access.h"
#include "native_usage.h"

namespace q4t::service::native::gateway {
namespace {
constexpr auto kBad = "managed gateway unavailable";
constexpr uint64_t kSecond = 1'000'000'000;
volatile sig_atomic_t stopping = 0;
void Stop(int) { stopping = 1; }

std::string Required(const char* name) {
  const auto* value = getenv(name);
  Check(value && *value, kBad);
  return value;
}

void Authenticate(int channel, ProcessIdentity parent, const std::string& sha) {
  ucred peer{};
  int type = 0;
  socklen_t size = sizeof(peer), len = sizeof(type);
  ProcessRecord actual;
  Check(channel >= 3 && parent.pid > 1 && parent.pid == getppid() &&
            !getsockopt(channel, SOL_SOCKET, SO_TYPE, &type, &len) &&
            type == SOCK_SEQPACKET && len == sizeof(type) &&
            !getsockopt(channel, SOL_SOCKET, SO_PEERCRED, &peer, &size) &&
            size == sizeof(peer) && peer.uid == geteuid() &&
            peer.pid == parent.pid && ReadProcess(parent.pid, &actual).ok() &&
            actual.identity == parent && AccessHash(sha) &&
            Hash("/proc/" + std::to_string(parent.pid) + "/exe") == sha &&
            getppid() == parent.pid && fcntl(channel, F_SETFD, FD_CLOEXEC) == 0,
        kBad);
}

class Credentials {
 public:
  bool CheckReady(const ingress::Config& cfg, ProcessIdentity child) {
    if (!cfg.tls) return true;
    const auto now = Now();
    try {
      if (fd_.Get() < 0 && now >= retry_) {
        retry_ = now + kSecond / 2;
        fd_ = OpenPrivateAdmin(cfg.address + "-admin", child);
        Send(fd_.Get(), w::Object({{"op", w::String("status")}}));
        deadline_ = now + kSecond / 2;
      }
      Json result;
      if (fd_.Get() >= 0) {
        Check(now < deadline_, kBad);
        if (ReceiveAdmin(fd_.Get(), result, 4096)) {
          fd_.Reset();
          Check(profiles::Flag(result, "enabled"), kBad);
          ready_ = profiles::Flag(result, "ready");
        }
      }
    } catch (...) {
      // Missing telemetry cannot invalidate an installed credential.
      // Ingress independently checks validity at each handshake.
      fd_.Reset();
    }
    return ready_;
  }

 private:
  OwnedFd fd_;
  uint64_t deadline_ = 0, retry_ = 0;
  bool ready_ = false;
};

class Child {
 public:
  ~Child() {
    if (process_.pidfd.Get() < 0 || done_) return;
    for (const auto sig : {SIGTERM, SIGKILL}) {
      SignalProcess(process_.pidfd.Get(), sig);
      pollfd p{process_.pidfd.Get(), POLLIN, 0};
      poll(&p, 1, sig == SIGTERM ? 2000 : 1000);
      if (ReapProcess(process_.pidfd.Get(), &done_, &code_).ok() && done_)
        return;
    }
    // The Guardian retains custody until actual cleanup.
  }
  void Start(const Plan& plan, uint64_t generation) {
    const auto name = "gateway-" + std::to_string(generation);
    Check(!mkdirat(plan.run.Get(), name.c_str(), 0700), kBad);
    OwnedFd dir(openat(plan.run.Get(), name.c_str(),
                       O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
    OwnedFd data(openat(dir.Get(), "ingress.json",
                        O_CREAT | O_WRONLY | O_EXCL | O_NOFOLLOW | O_CLOEXEC,
                        0600));
    Check(dir.Get() >= 0 && data.Get() >= 0 &&
              write(data.Get(), plan.input.data(), plan.input.size()) ==
                  ssize_t(plan.input.size()),
          kBad);
    data.Reset();
    // Keep both verified descriptors in this process. No control socket,
    // lease, parent environment or arbitrary executable path is inherited.
    const auto proc = "/proc/" + std::to_string(getpid()) + "/fd/";
    const auto path =
        proc + std::to_string(plan.run.Get()) + "/" + name + "/ingress.json";
    const auto binary = proc + std::to_string(plan.executable.Get());
    const auto ticket = "Q4T_MANAGED_CLIENT_TICKET_KEY_FILE=" + plan.state +
                        "/chatkit-signing-" + plan.service + ".key";
    Check(!stopping &&
              SpawnProcess({binary, "--config", path}, {ticket}, {}, &process_)
                  .ok(),
          kBad);
  }
  bool Exited() {
    Check(done_ || ReapProcess(process_.pidfd.Get(), &done_, &code_).ok(),
          kBad);
    return done_;
  }
  int Code() const { return code_; }
  ProcessIdentity Id() const { return process_.identity; }

 private:
  ChildProcess process_;
  bool done_ = false;
  int code_ = 0;
};

int Serve(const Plan& plan, ProcessIdentity parent, ProcessIdentity self,
          uint64_t generation, int channel) {
  const auto& config = plan.entry.config;
  managed_access::Gateway gateway(plan.state, plan.service, plan.root.Get(),
                                  config.address, plan.bootstrap);
  Authority auth(plan, parent, self, generation, channel);
  Credentials tls;
  Child child;
  child.Start(plan, generation);
  const auto owner = child.Id();
  const auto deadline = Now() + 10 * kSecond;
  uint64_t beat = 0, update = 0;
  bool listening = false, open = false;
  while (!stopping && !child.Exited()) {
    const auto now = Now();
    Check(getppid() == parent.pid, kBad);
    if (now >= beat) {
      auth.Event("heartbeat");
      beat = now + kSecond / 4;
    }
    if (!listening) {
      Check(now < deadline, kBad);
      if (OwnsListener(owner.pid, config.listen, config.port)) {
        Check(Hash("/proc/" + std::to_string(owner.pid) + "/exe") ==
                  plan.entry.binary_sha256,
              kBad);
        gateway.Attach(owner);
        listening = true;
        auth.Event("ready");
      }
    }
    if (listening) {
      const bool credentials = tls.CheckReady(config, owner);
      if (now >= update || (open && !credentials)) {
        open = credentials && gateway.Installed();
        auth.Step(open);
        update = Now() + kSecond / 4;
      }
      gateway.Step(Now(), [&](const std::string& client, bool control) {
        if (stopping || !open) return ingress::Decision{};
        return auth.Request(client, control);
      });
    }
    pollfd event{channel, POLLIN, 0};
    const int n = poll(&event, 1, listening ? 4 : 15);
    Check(n == 0 || (n < 0 && errno == EINTR), kBad);
  }
  const auto end = Now() + kSecond;
  while (!gateway.Detach() && Now() < end) usleep(1000);
  return stopping ? 0 : child.Code();
}
}  // namespace

int Run(const std::string& parent_sha, const std::string& digest,
        const std::string& file) {
  int code = 1;
  bool versions = false;
  try {
    umask(0077);
    struct sigaction stop {};
    stop.sa_handler = Stop;
    sigemptyset(&stop.sa_mask);
    Check(!sigaction(SIGTERM, &stop, nullptr) &&
              !sigaction(SIGINT, &stop, nullptr),
          kBad);
    const auto service = Required("Q4T_SERVICE_ID");
    const auto generation =
        Number(Required("Q4T_GATEWAY_GENERATION"), INT64_MAX);
    const int channel = Number(Required("Q4T_CONTROL_FD"), 1000000);
    const ProcessIdentity parent{
        pid_t(Number(Required("Q4T_GUARDIAN_PID"), INT32_MAX)),
        Number(Required("Q4T_GUARDIAN_START"), INT64_MAX)};
    versions = Number(Required("Q4T_VERSION_RECOVERY"), 1) == 1;
    Authenticate(channel, parent, parent_sha);
    ProcessRecord self;
    Check(ReadProcess(getpid(), &self).ok(), kBad);
    const auto plan =
        ReadPlan(file, digest, service, self.identity, generation);
    Authenticate(channel, parent, parent_sha);
    code = Serve(plan, parent, self.identity, generation, channel);
  } catch (...) {
    return stopping ? 0 : 1;
  }
  // Preserve only an observed fatal exit of the owned child, after cleanup.
  if (versions && !stopping &&
      (code == -SIGILL || code == -SIGABRT || code == -SIGSEGV)) {
    signal(-code, SIG_DFL);
    raise(-code);
  }
  return code == 0 && stopping ? 0 : 1;
}
}  // namespace q4t::service::native::gateway
