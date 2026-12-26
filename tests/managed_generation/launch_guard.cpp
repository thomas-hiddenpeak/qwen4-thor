#include "launch_guard.h"

#include <arpa/inet.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <filesystem>
#include <fstream>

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
  const auto host = managed::LaunchAttempt::ReadHost();
  auto read = [&] { return profiles::Sample{host.total, high, Now()}; };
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
    Check(!guard.Step(), "unexpected exec");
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
  if (mode == "fault" || mode == "late-fault") {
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
