// Managed controller scheduler. All grants, cooldowns, fault fingerprints and
// circuit breakers are owned by the Guardian and its durable journals.
#include "native_managed_owner.h"

#include <dirent.h>
#include <signal.h>
#include <unistd.h>

#include <cerrno>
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
    if (!ProcessClear(std::string("/proc/") + row->d_name)) return false;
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

bool LaunchOne(Session& session, PublishedInputs& inputs, bool pressure,
               const std::optional<Json>& domain) {
  // The published allocation threshold is measured after CUDA and tokenizer
  // bootstrap. Reserve an additional GiB here, including the post-grant
  // checks. The engine still applies its independent full allocation gate.
  const profiles::Floors floors{.bootstrap = 1ULL << 30};
  GuardedLaunch launch(session, inputs, domain, floors, pressure, Clear);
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
  bool Step(bool resource = true) {
    if (auto result = device_.Poll()) {
      if (*result == kDeviceFault) return false;
      visible_ = *result != kUnknown;
      next_ = 0;
    }
    if (Now() >= next_) {
      const bool progress = !session_.Committed() || session_.Observed();
      session_.Report(!session_.Committed() ? "STARTING"
                      : session_.Ready()    ? "READY"
                                            : "WAIT_DEPENDENCY",
                      !visible_          ? "nvml_unavailable"
                      : !progress        ? "progress_observation_unavailable"
                      : !resource        ? "resource_observation_unavailable"
                      : session_.Ready() ? "none"
                                         : "readiness_pending",
                      visible_ && progress && resource);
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

bool Activate(Session& session, Watch& watch) {
  const auto deadline = Now() + 300 * kSecond;
  while (!Stopping()) {
    session.Heartbeat();
    if (!watch.Step()) return false;
    if (session.Exited()) {
      Close(watch);
      if (session.Fault() == FaultResult::kQuarantined) return false;
      return session.HandleExit();
    }
    Check(Now() < deadline, "managed model startup not confirmed");
    if (session.StartupReady() && session.BeginCheck()) break;
    if (session.Fault() != FaultResult::kNone) {
      Close(watch);
      return false;
    }
    usleep(25000);
  }
  while (!Stopping() && !session.Committed()) {
    if (!watch.Step()) return false;
    if (session.Exited()) {
      Close(watch);
      if (session.Fault() == FaultResult::kQuarantined) return false;
      return session.HandleExit();
    }
    Check(Now() < deadline, "managed activation not confirmed");
    session.Tick();
    usleep(10000);
  }
  return false;
}

bool Serve(Session& session, const PublishedInputs& inputs, Watch& watch,
           const std::optional<Json>& domain) {
  const auto& plan = inputs.Plan();
  profiles::Runtime runtime(
      {plan.state, plan.service, inputs.Profiles(), plan.root.Get()},
      SystemId("boot_id"));
  std::optional<profiles::Monitor> host_only;
  std::optional<resources::BoundMonitor> bound;
  if (domain)
    bound.emplace(runtime, *domain);
  else
    host_only.emplace(runtime, std::nullopt);
  auto close = [&] {
    if (bound) Close(*bound);
    Close(runtime);
  };
  bool replace = false;
  while (!Stopping()) {
    if (!watch.Step(!bound || bound->Snapshot())) {
      close();
      return false;
    }
    if (session.Exited()) {
      Close(watch);
      close();
      if (session.Fault() == FaultResult::kQuarantined) return false;
      return session.HandleExit();
    }
    session.Tick();
    if (session.Fault() != FaultResult::kNone) {
      replace = session.Fault() == FaultResult::kRecorded ||
                session.Fault() == FaultResult::kRequiresProbe;
      break;
    }
    const auto host = LaunchAttempt::ReadHost();
    const auto generation = session.Generation();
    const auto& capacity = session.Capacity();
    const auto action =
        bound ? bound->Tick(generation, capacity, session.Ready(), host)
              : host_only->Tick(Now(), {generation, capacity, session.Ready(),
                                        host, nullptr});
    if (action == profiles::Action::kDrain) {
      replace = true;
      break;
    }
    usleep(25000);
  }
  session.CloseAdmission();
  Close(watch);
  close();
  const bool sealed = session.Drain(Now() + 5 * kSecond);
  if (Stopping() || !replace || session.Fault() == FaultResult::kQuarantined)
    return false;
  Check(sealed, "managed usage seal unconfirmed");
  session.Retire();
  return true;
}
}  // namespace

int Control(int argc, char** argv) {
  std::optional<RootPin> pin;
  if (argc == 16 || argc == 18) {
    argc -= 4;
    Check(std::string_view(argv[argc]) == "--version-payload", kInvalid);
    pin = RootPin{argv[argc + 1], argv[argc + 2], argv[argc + 3]};
  }
  Check(argc == 12 || argc == 14, kInvalid);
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
  std::optional<Json> domain;
  if (argc == 14) {
    domain = resources::Bind(argv[12], argv[5], argv[13]);
    resources::Service(*domain, argv[5]);
  }
  auto root = recovery::StateRoot(argv[6]);
  auto run = recovery::StateRoot(argv[7]);
  const Source source{argv[2], argv[3], argv[4],    argv[5],
                      argv[6], argv[7], root.Get(), run.Get()};
  const PublishedBinding binding{argv[9], argv[8], Number(argv[10], UINT64_MAX),
                                 Number(argv[11], UINT64_MAX)};
  auto inputs =
      PublishedInputs::Prepare(source, self.identity, 1, binding, pin);
  Session session(inputs.Plan(), Stopping);
  bool pressure = false;
  while (!Stopping()) {
    if (!LaunchOne(session, inputs, pressure, domain)) break;
    Watch watch(session);
    pressure = Activate(session, watch);
    if (Stopping() && !session.Committed()) break;
    if (pressure) continue;
    if (session.Fault() == FaultResult::kRecorded ||
        session.Fault() == FaultResult::kRequiresProbe) {
      session.Retire();
      continue;
    }
    if (!session.Committed() || !Serve(session, inputs, watch, domain)) break;
  }
  return Stopping() ? 0 : 1;
}
}  // namespace q4t::service::native::managed
