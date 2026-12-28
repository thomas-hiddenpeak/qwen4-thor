#include "launch_guard.h"

#include <arpa/inet.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <filesystem>
#include <fstream>

namespace q4t::service::native::managed {
// Seed only the already retired generation in the non-dispatching adapter.
// Full retirement under a real Guardian is covered by probe_contract.py.
struct RetiredProbeFixture {
  static void Seed(Session& session, const std::string& path) {
    session.probe_ = {path, Hash(path)};
    session.fault_ = FaultResult::kRequiresProbe;
    session.generation_ = 1;
  }
};
}  // namespace q4t::service::native::managed

namespace guard_fixture {
namespace {
namespace fs = std::filesystem;
using namespace q4t::service;
using namespace q4t::service::native;

OwnedFd Listen(int port) {
  OwnedFd fd(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0));
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = htons(port);
  Check(fd.Get() >= 3 &&
            !bind(fd.Get(), reinterpret_cast<sockaddr*>(&address),
                  sizeof(address)) &&
            !listen(fd.Get(), 1),
        "conflict setup");
  return fd;
}
}  // namespace

int Observe() {
  const char* path = std::getenv("Q4T_LEASE_PATH");
  const char* fd = std::getenv("Q4T_LEASE_FD");
  if (!path || !fd || !CheckInheritedLease(std::atoi(fd), path).ok()) return 90;
  if (!std::string_view(path).ends_with("/cpu.lock")) return ObserveDevice();
  const auto dir = fs::path(path).parent_path();
  std::string mode;
  std::ifstream(dir / "visibility") >> mode;
  std::ofstream(dir / "queries", std::ios::app) << 'q';
  if (std::getenv("Q4T_CONTROL_FD") || std::getenv("Q4T_SERVICE_ID")) return 91;
  if (mode == "busy") return kBusy;
  if (mode == "fault" || mode == "late-fault") return kDeviceFault;
  if (mode == "hang" || mode == "cancel") raise(SIGSTOP);
  if (mode == "unknown") return kUnknown;
  if (mode == "error") return 9;
  return kIdle;
}

void Run(const std::string& mode, managed::PublishedInputs& inputs,
         managed::Session& session, uint64_t high) {
  const auto& plan = inputs.Plan();
  const auto dir = fs::path(plan.directory);
  const auto queries = dir / "queries";
  const auto marker = dir / "cpu.lock.recovery-required";
  if (mode.starts_with("live-")) {
    if (mode == "live-unknown") {
      const auto proc = dir / "fake-process";
      fs::create_directory(proc);
      fs::create_symlink("/opt/nsys", proc / "exe");
      auto clear = [&](std::initializer_list<const char*> args) {
        std::ofstream file(proc / "cmdline", std::ios::binary);
        for (auto arg : args) file << arg << '\0';
        file.close();
        return managed::ProcessClear(proc.string());
      };
      Check(!clear({"nsys", "launch"}) &&
                !clear({"n", "--option", "profile"}) &&
                clear({"nsys", "stats"}),
            "profiler command");
      fs::remove(proc / "exe");
      fs::create_symlink("/opt/q4t", proc / "exe");
      Check(!clear({"engine", "serve"}) && clear({"engine", "service"}),
            "engine command");
    }
    std::ofstream(dir / "visibility")
        << (mode == "live-close" ? "fault" : mode.substr(5));
    managed::DeviceReader reader(session);
    const auto deadline = Now() + 5'000'000'000;
    if (mode == "live-close") {
      Check(!reader.Poll(), "premature observation");
      siginfo_t info{};
      do {
        usleep(5000);
        Check(Now() < deadline &&
                  !waitid(P_ALL, 0, &info, WEXITED | WNOWAIT | WNOHANG),
              "unobserved device fault");
      } while (!info.si_pid);
      Check(info.si_code == CLD_EXITED && info.si_status == kDeviceFault &&
                reader.Close() && reader.Close() &&
                session.Fault() == managed::FaultResult::kQuarantined &&
                !session.Granted(),
            "lost device fault on close");
      return;
    }
    std::optional<Observation> result;
    while (!(result = reader.Poll())) {
      Check(Now() < deadline, "live observation timeout");
      usleep(10000);
    }
    Check(*result == (mode == "live-fault" ? kDeviceFault
                      : mode == "live-busy" ? kBusy : kUnknown),
          "wrong live observation");
    Check(!reader.Poll() && !session.Granted() && !session.Generation(),
          "live observation spent a grant");
    while (!reader.Close()) {
      Check(Now() < deadline, "live cleanup");
      usleep(5000);
    }
    bool empty = false;
    Check(NoChildren(&empty).ok() && empty, "live reader remains");
    return;
  }
  std::ofstream(dir / "visibility") << mode;
  OwnedFd listener;
  if (mode == "backend") listener = Listen(plan.entry.config.backend);
  if (mode == "operations") listener = Listen(plan.entry.config.operations);
  if (mode == "recovery") std::ofstream(marker) << "pending";
  std::optional<Json> resource;
  if (mode == "resource" || mode == "foreign") {
    std::string bytes;
    std::getline(std::ifstream(dir / "binding"), bytes);
    resource.emplace();
    Check(w::Parse(bytes, &*resource).ok(), "test resource");
  }
  bool allow = mode != "withdrawn";
  const auto authority = [&] {
    if (mode == "barrier" && session.Owner().pid > 0)
      std::ofstream(marker) << "pending";
    return allow;
  };
  const bool probe = mode.starts_with("probe-");
  if (probe) {
    managed::RetiredProbeFixture::Seed(session, dir / "bin/q4t-cuda-probe");
  }
  const auto host = managed::LaunchAttempt::ReadHost();
  const bool pre = mode == "probe-read-before";
  const bool post = mode == "probe-read-after";
  bool delayed = false;
  auto read = [&] {
    if ((pre || post) && !delayed &&
        session.Fault() == managed::FaultResult::kProbeFailed &&
        fs::exists(dir / "attempt") == post) {
      delayed = true;
      usleep(2'100'000);
    }
    return profiles::Sample{host.total, high, Now()};
  };
  if (mode == "foreign") {
    try {
      managed::GuardedLaunch wrong(session, inputs, resource, {}, false,
                                   authority, read);
    } catch (const std::exception&) {
      Check(!fs::exists(queries), "unexpected observer");
      return;
    }
    Check(false, "foreign binding accepted");
  }
  managed::GuardedLaunch guard(session, inputs, resource, {}, false, authority,
                               read);
  // The real observer is a single read within its two-second validity
  // window. Do not retry a failed observation using a later worker.
  const auto single = Now() + 1'900'000'000;
  auto step = [&] {
    Check(mode != "real" || Now() < single, "real observation expired");
    if (probe) {
      Check(!guard.Step({},
                        [&] {
                          return mode != "probe-revoke" ||
                                 !fs::exists(dir / "attempt");
                        }),
            "unexpected recovery exec");
    } else {
      Check(!guard.Step(), "unexpected exec");
    }
  };
  const auto deadline = Now() + 11'000'000'000;
  auto until = [&](auto condition) {
    while (!condition()) {
      Check(Now() < deadline, "launch guard deadline");
      step();
      usleep(5000);
    }
  };
  const auto reason = [&] { return std::string_view(guard.Reason()); };
  const auto denied = [&] {
    Check(!session.Granted() && session.Generation() == 0 &&
              !fs::exists(dir / "model-1/client-policy.json"),
          "premature grant");
  };
  step();
  if (mode == "late" || mode == "late-fault") usleep(1'600'000);
  if (mode == "recovery" || mode == "withdrawn") {
    step();
    denied();
    Check(!fs::exists(queries), "observer started without authority");
    allow = true;
    fs::remove(marker);
  }
  if (listener.Get() >= 0) {
    until([&] { return reason() == "listener_unavailable"; });
    denied();
    listener.Reset();
  }
  const auto fault = [&] {
    return session.Fault() == managed::FaultResult::kQuarantined;
  };
  if (probe) {
    using managed::FaultResult;
    if (mode == "probe-gap" || mode == "probe-change") {
      until([&] { return session.Fault() == FaultResult::kProbeVerified; });
      Check(!session.Authorize([] { return true; }) &&
                !session.Probe([] { return true; }),
            "pending verification bypassed");
      if (mode == "probe-gap") {
        std::ofstream(dir / "visibility") << "unknown";
        until([&] { return reason() == "nvml_unavailable"; });
        Check(session.Fault() == FaultResult::kProbeVerified &&
                  !session.Granted() && fs::file_size(queries) == 3,
              "probe lost during observation gap");
        std::ofstream(dir / "visibility") << "idle";
      } else {
        const auto original = dir / "bin/q4t-cuda-probe";
        fs::copy_file(original, dir / "alternate");
        fs::rename(dir / "alternate", original);
      }
    }
    until([&] {
      return fault() || session.Granted() ||
             session.Fault() == FaultResult::kProbeFailed;
    });
    Check(delayed == (pre || post), "unexercised probe read delay");
    Check(fs::exists(dir / "attempt"), "helper did not run");
    if (mode == "probe-change") {
      Check(fault() && !session.Granted(), "helper replacement accepted");
    } else if (mode == "probe-revoke") {
      Check(session.Fault() == FaultResult::kProbeFailed && !session.Granted(),
            "late probe authority ignored");
    } else {
      Check(session.Fault() == FaultResult::kProbePassed && session.Granted() &&
                session.Generation() == 2,
            "success lost after observation expiry");
      step();
    }
  } else if (mode == "fault" || mode == "late-fault") {
    until(fault);
    denied();
  } else if (mode == "cancel") {
    until([&] { return fs::exists(queries); });
    allow = false;
    step();
    denied();
  } else if (mode == "resource" || mode == "busy" || mode == "late" ||
             mode == "unknown" || mode == "error" || mode == "hang") {
    const auto expected = mode == "resource"
                              ? "resource_observation_unavailable"
                          : mode == "busy" ? "device_busy"
                                           : "nvml_unavailable";
    until([&] { return reason() == expected; });
    denied();
    Check(!fault() && fs::file_size(queries) == 1, "observer classification");
  } else {
    until([&] { return session.Granted(); });
    const auto owner = session.Generation();
    Check(owner == 1 && fs::exists(dir / "model-1/client-policy.json"),
          "missing deferred ticket");
    if (mode == "restore") {
      const auto credential = dir / "model-1/client-policy.json";
      const auto original = Hash(credential);
      std::ofstream(dir / "visibility") << "unknown";
      usleep(2'020'000);
      until([&] { return reason() == "nvml_unavailable"; });
      Check(session.Granted() && !fault() && fs::file_size(queries) == 2,
            "observation loss consumed a ticket");
      std::ofstream(dir / "visibility") << "idle";
      until([&] { return reason() == "launch_preflight"; });
      Check(session.Granted() && session.Generation() == owner &&
                Hash(credential) == original && fs::file_size(queries) == 3,
            "restoration changed the model grant");
    } else if (mode == "after") {
      std::ofstream(dir / "visibility") << "fault";
      usleep(2'020'000);
      until(fault);
      Check(!session.Granted() && session.Generation() == owner,
            "device failure left a usable ticket");
    } else if (mode == "barrier") {
      bool revoked = false;
      try {
        step();
      } catch (const std::exception&) {
        revoked = true;
      }
      const auto pid = session.Owner().pid;
      int status = -1;
      Check(pid > 0 && waitpid(pid, &status, 0) == pid && status == 0 &&
                revoked && fs::exists(marker),
            "late recovery did not withhold exec");
    } else {
      step();
      Check(session.Granted() && session.Generation() == owner,
            "grant changed");
    }
  }
  while (!guard.Close()) {
    Check(Now() < deadline, "guard cleanup");
    usleep(5000);
  }
  bool empty = false;
  Check(NoChildren(&empty).ok() && empty, "observer remains");
}
}  // namespace guard_fixture
