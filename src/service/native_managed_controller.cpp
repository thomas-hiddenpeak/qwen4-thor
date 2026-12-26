// Managed controller scheduler. All grants, cooldowns, fault fingerprints and
// circuit breakers are owned by the Guardian and its durable journals.
#include "native_managed_owner.h"

#include <dirent.h>
#include <fcntl.h>
#include <signal.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstring>
#include <memory>

#include "native_managed_guard.h"
#include "native_recovery.h"

namespace q4t::service::native::managed {
namespace {
constexpr uint64_t kSecond = 1'000'000'000;
constexpr auto kInvalid = "invalid managed controller launch";
volatile sig_atomic_t interrupted = 0;
void Interrupt(int) { interrupted = 1; }
bool Stopping() { return interrupted != 0; }

// The lease excludes cooperating launches, NVML checks active contexts. Also
// withhold grants for known conflicting tools before their first CUDA call.
bool Clear() {
  if (Stopping()) return false;
  auto close = [](DIR* dir) { closedir(dir); };
  std::unique_ptr<DIR, decltype(close)> entries(opendir("/proc"), close);
  if (!entries) return false;
  for (;;) {
    errno = 0;
    auto* row = readdir(entries.get());
    if (!row) return errno == 0 && !Stopping();
    if (row->d_name[0] < '0' || row->d_name[0] > '9') continue;
    const auto base = std::string("/proc/") + row->d_name;
    std::array<char, 4096> bytes;
    const auto n =
        readlink((base + "/exe").c_str(), bytes.data(), bytes.size());
    if (n < 0) {
      if (errno == ENOENT || errno == ESRCH || errno == EACCES) continue;
      return false;
    }
    if (n == ssize_t(bytes.size())) return false;
    std::string_view exe(bytes.data(), n);
    exe.remove_prefix(exe.rfind('/') + 1);
    if (!exe.starts_with("q4t") && exe != "nsys") continue;
    if (exe.starts_with("q4t") && exe.contains("test")) return false;
    OwnedFd file(open((base + "/cmdline").c_str(), O_CLOEXEC | O_RDONLY));
    if (file.Get() < 0) {
      if (errno == ENOENT || errno == ESRCH) continue;
      return false;
    }
    const auto length = read(file.Get(), bytes.data(), bytes.size());
    if (length <= 0 || length == ssize_t(bytes.size())) return false;
    auto args = std::string_view(bytes.data(), length);
    for (int i = 0; !args.empty(); ++i) {
      const auto delimiter = args.find('\0');
      if (delimiter == args.npos) return false;
      const auto arg = args.substr(0, delimiter);
      if (exe == "nsys" ? (i && i <= 2 && (arg == "launch" || arg == "profile"))
                        : arg == "serve")
        return false;
      args.remove_prefix(delimiter + 1);
    }
  }
}

template <typename Worker>
void Close(Worker& worker) {
  const auto until = Now() + 5 * kSecond;
  while (!worker.Close()) {
    Check(Now() < until, "managed helper cleanup unconfirmed");
    usleep(10000);
  }
}

bool LaunchOne(Session& session, PublishedInputs& inputs, bool pressure) {
  // The published allocation threshold is measured after CUDA and tokenizer
  // bootstrap. Reserve an additional GiB here, including the post-grant
  // checks. The engine still applies its independent full allocation gate.
  const profiles::Floors floors{.bootstrap = 1ULL << 30};
  GuardedLaunch launch(session, inputs, std::nullopt, floors, pressure, Clear);
  uint64_t report = 0;
  bool started = false;
  while (!Stopping()) {
    if (launch.Step({}, Clear)) {
      started = true;
      break;
    }
    if (Now() >= report) {
      session.Report("WAIT_DEPENDENCY", launch.Reason(), false);
      report = Now() + kSecond;
    }
    const auto fault = session.Fault();
    if (fault == FaultResult::kQuarantined ||
        fault == FaultResult::kProbeFailed ||
        fault == FaultResult::kUnconfirmed)
      break;
    usleep(50000);
  }
  Close(launch);
  return started;
}

class Watch {
 public:
  explicit Watch(Session& session) : session_(session), device_(session) {}
  bool Step() {
    if (auto result = device_.Poll()) {
      if (*result == kDeviceFault) return false;
      visible_ = *result != kUnknown;
      next_ = 0;
    }
    if (Now() >= next_) {
      session_.Report(!session_.Committed() ? "STARTING"
                      : session_.Ready()    ? "READY"
                                            : "WAIT_DEPENDENCY",
                      !visible_          ? "nvml_unavailable"
                      : session_.Ready() ? "none"
                                         : "readiness_pending",
                      visible_);
      next_ = Now() + kSecond;
    }
    return true;
  }
  bool Close() { return device_.Close(); }

 private:
  Session& session_;
  DeviceReader device_;
  bool visible_ = true;
  uint64_t next_ = 0;
};

bool Activate(Session& session, const gateway::Plan& plan, Watch& watch) {
  const auto deadline = Now() + 300 * kSecond;
  CoreMonitor startup;
  while (!Stopping()) {
    session.Heartbeat();
    if (!watch.Step()) return false;
    if (session.Exited()) {
      Close(watch);
      return session.HandleExit();
    }
    Check(Now() < deadline, "managed model startup not confirmed");
    startup.Step(session.Owner(), plan.entry.config.operations);
    if (startup.Status() == CoreStatus::kReady && session.BeginCheck()) break;
    usleep(25000);
  }
  startup.Cancel();
  while (!Stopping() && !session.Committed()) {
    if (!watch.Step()) return false;
    if (session.Exited()) {
      Close(watch);
      return session.HandleExit();
    }
    Check(Now() < deadline, "managed activation not confirmed");
    session.Tick();
    usleep(10000);
  }
  return false;
}

bool Serve(Session& session, const PublishedInputs& inputs, Watch& watch) {
  const auto& plan = inputs.Plan();
  profiles::Runtime runtime(
      {plan.state, plan.service, inputs.Profiles(), plan.root.Get()},
      SystemId("boot_id"));
  profiles::Monitor monitor(runtime, std::nullopt);
  bool replace = false;
  while (!Stopping()) {
    if (!watch.Step()) {
      Close(runtime);
      return false;
    }
    if (session.Exited()) {
      Close(watch);
      Close(runtime);
      return session.HandleExit();
    }
    session.Tick();
    if (session.Fault() != FaultResult::kNone) {
      replace = session.Fault() == FaultResult::kRecorded ||
                session.Fault() == FaultResult::kRequiresProbe;
      break;
    }
    const auto host = LaunchAttempt::ReadHost();
    if (monitor.Tick(Now(), {session.Generation(), session.Capacity(),
                             session.Ready(), host, nullptr}) ==
        profiles::Action::kDrain) {
      replace = true;
      break;
    }
    usleep(25000);
  }
  session.CloseAdmission();
  Close(watch);
  Close(runtime);
  const bool sealed = session.Drain(Now() + 5 * kSecond);
  if (Stopping() || !replace) return false;
  Check(sealed, "managed usage seal unconfirmed");
  session.Retire();
  return true;
}
}  // namespace

int Control(int argc, char** argv) {
  Check(argc == 12, kInvalid);
  struct sigaction action {};
  action.sa_handler = Interrupt;
  sigemptyset(&action.sa_mask);
  for (auto sig : {SIGTERM, SIGINT, SIGHUP})
    Check(!sigaction(sig, &action, nullptr), kInvalid);
  ProcessRecord self, parent;
  Check(ReadProcess(getpid(), &self).ok() &&
            ReadProcess(getppid(), &parent).ok() &&
            std::getenv("Q4T_CONTROL_FD"),
        kInvalid);
  CheckPeer(Number(std::getenv("Q4T_CONTROL_FD"), 1'000'000), parent.identity);
  auto root = recovery::StateRoot(argv[6]);
  auto run = recovery::StateRoot(argv[7]);
  const Source source{argv[2], argv[3], argv[4],    argv[5],
                      argv[6], argv[7], root.Get(), run.Get()};
  const PublishedBinding binding{argv[9], argv[8], Number(argv[10], UINT64_MAX),
                                 Number(argv[11], UINT64_MAX)};
  auto inputs = PublishedInputs::Prepare(source, self.identity, 1, binding);
  Session session(inputs.Plan(), Stopping);
  bool pressure = false;
  while (!Stopping()) {
    if (!LaunchOne(session, inputs, pressure)) break;
    Watch watch(session);
    pressure = Activate(session, inputs.Plan(), watch);
    if (pressure) continue;
    if (!session.Committed() || !Serve(session, inputs, watch)) break;
  }
  return Stopping() ? 0 : 1;
}
}  // namespace q4t::service::native::managed
