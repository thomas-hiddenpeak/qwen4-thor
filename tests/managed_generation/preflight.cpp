// No model dispatcher. The same-image parent emulates only a grant and a
// memory check. Only a non-dispatching barrier can run as a child.
#include <fcntl.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <filesystem>
#include <iostream>

#include "launch_guard.h"
#include "native_recovery.h"

namespace {
namespace fs = std::filesystem;
using namespace q4t::service;
using namespace q4t::service::native;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;

bool Barrier(const std::string& mode) {
  return mode == "guard-barrier" || mode == "barrier" || mode == "withdraw" ||
         mode == "rename";
}

void Controller(char** argv) {
  const std::string mode = argv[7];
  auto root = recovery::StateRoot(argv[5]);
  auto run = recovery::StateRoot(argv[6]);
  managed::Source source{argv[1], argv[2], argv[3],    argv[4],
                         argv[5], argv[6], root.Get(), run.Get()};
  ProcessRecord self;
  Check(ReadProcess(getpid(), &self).ok(), "controller identity");
  auto inputs = managed::PublishedInputs::Prepare(source, self.identity, 1);
  const auto& plan = inputs.Plan();
  const auto floor = [&](const char* name) {
    return Integer(Member(Member(inputs.Profiles(), name), "qualification"),
                   "startup_required_bytes");
  };
  const auto high = floor("primary"), low = floor("light");
  const auto actual = managed::LaunchAttempt::ReadHost();
  Check(actual.total && actual.ns && actual.available, "missing host memory");
  profiles::Sample sample{actual.total, mode == "light" ? low : high, 0};
  bool stop = false;
  managed::Session session(plan, [&] { return stop; });
  if (mode.starts_with("guard-"))
    return guard_fixture::Run(mode.substr(6), inputs, session, high);
  bool stale = false, allow = true, revoked = false;
  bool initial = mode == "early";
  auto read = [&] {
    if (mode == "host") return managed::LaunchAttempt::ReadHost();
    if (initial) {
      initial = false;
      allow = false;
    }
    if (mode == "rename" && session.Owner().pid > 0 && !revoked) {
      fs::rename(fs::path(source.directory) / "gateway.json",
                 fs::path(source.directory) / "changed");
      revoked = true;
    }
    if (mode == "withdraw" && session.Owner().pid > 0) {
      revoked = true;
      allow = false;
    }
    sample.ns = stale ? 1 : Now();
    return sample;
  };
  managed::LaunchAttempt attempt(inputs, 0, {}, mode == "pressure", read);
  const auto live = [&] {
    if (mode == "barrier" && session.Owner().pid > 0) revoked = true;
    return allow && (!revoked || mode == "rename");
  };
  const auto path = fs::path(source.directory) / "model-1/client-policy.json";
  const auto step = [&] {
    Check(!attempt.Step(session, live) && session.Owner().pid < 0,
          "unexpected model action");
  };
  const auto end = Now() + 12'000'000'000;
  if (mode == "early") {
    step();
    bool empty = false;
    Check(!allow && NoChildren(&empty).ok() && empty && !session.Granted(),
          "worker started after initial withdrawal");
    allow = true;
  }
  if (mode == "host" && actual.available < low) {
    for (int i = 0; i < 40; ++i) {
      Check(read().available < low, "host crossed measured floor");
      step();
      usleep(5000);
    }
    Check(!session.Granted() && !fs::exists(path), "below both real floors");
    while (!attempt.Close()) {
      Check(Now() < end, "reader did not close");
      usleep(5000);
    }
    std::cout << "host_wait" << std::endl;
    return;
  }
  if (mode == "stale" || mode == "blocked" || mode == "insufficient") {
    if (mode == "blocked") {
      // Lose eligibility while the initial profile read is outstanding.
      step();
      std::vector<ProcessRecord> children;
      OwnedFd reader;
      Check(OwnDescendants(&children).ok() && children.size() == 1 &&
                children[0].parent == getpid() &&
                OpenProcess(children[0].identity, &reader).ok() &&
                SignalProcess(reader.Get(), SIGSTOP).ok(),
            "test reader");
      allow = false;
      const auto limit = Now() + 3'500'000'000;
      bool empty = false;
      do {
        step();
        usleep(10000);
        Check(NoChildren(&empty).ok(), "worker ownership");
      } while (!empty && Now() < limit);
      Check(empty, "blocked preflight left a stalled profile worker");
    }
    stale = mode == "stale";
    allow = mode != "blocked";
    if (mode == "insufficient") sample.available = low - 1;
    for (int i = 0; i < 40; ++i) {
      step();
      usleep(5000);
    }
    Check(!session.Granted() && !fs::exists(path), "premature grant");
    stale = false;
    allow = true;
    sample.available = high;
  }
  while (!session.Granted()) {
    step();
    Check(Now() < end, "preflight deadline");
    usleep(5000);
  }
  Check(session.Generation() == 1 && fs::exists(path), "deferred launch");
  const auto digest = Hash(path);
  if (mode == "alter") {
    fs::rename(fs::path(source.directory) / "gateway.json",
               fs::path(source.directory) / "changed");
    bool denied = false;
    try {
      step();
    } catch (const std::exception&) {
      denied = true;
    }
    Check(denied && session.Granted(), "changed publication accepted");
  } else if (mode == "stop") {
    stop = true;
    bool denied = false;
    try {
      step();
    } catch (const std::exception&) {
      denied = true;
    }
    Check(denied && session.Granted(), "late stop");
  } else {
    allow = false;
    step();
    allow = true;
    if (mode != "host") {
      stale = true;
      step();
      stale = false;
      const auto available = sample.available;
      sample.available = low - 1;
      step();
      sample.available = available;
    }
    const bool light = mode == "pressure" || mode == "light" ||
                       (mode == "host" && actual.available < high);
    Check(attempt.Target() == (light ? "light" : "primary"), "changed target");
    if (Barrier(mode)) {
      bool denied = false;
      try {
        attempt.Step(session, live);
      } catch (const std::exception&) {
        denied = true;
      }
      const auto child = session.Owner().pid;
      int status = -1;
      Check(child > 0 && waitpid(child, &status, 0) == child && status == 0 &&
                denied && revoked,
            "barrier received execution authority");
    } else {
      step();
      Check(session.Granted(), "lost grant");
    }
    Check(session.Generation() == 1 && Hash(path) == digest,
          "changed deferred input");
  }
  while (!attempt.Close()) {
    Check(Now() < end, "reader did not close");
    usleep(5000);
  }
  bool empty = false;
  Check(NoChildren(&empty).ok() && empty, "profile child remains");
}

void Parent(int channel, const std::string& mode, const std::string& service) {
  const auto probe = mode.starts_with("guard-probe-");
  const unsigned generation = probe ? 2 : 1;
  unsigned permits = 0;
  size_t grants = 0, rechecks = 0, registered = 0, quarantines = 0;
  const std::string ticket = "00000000-0000-4000-9000-000000000001";
  uint64_t seq = 0;
  while (true) {
    std::string bytes(w::kMaxFrame + 1, '\0');
    const auto count = recv(channel, bytes.data(), bytes.size(), 0);
    if (!count) break;
    Check(count > 0 && size_t(count) <= w::kMaxFrame, "controller message");
    bytes.resize(count);
    Json request;
    Check(w::Parse(bytes, &request).ok() &&
              Integer(request, "sequence") == ++seq &&
              Integer(request, "generation") == 1 &&
              Text(request, "service_id") == service,
          "invalid controller");
    const auto event = Text(request, "event");
    if (event == "ready" || event == "heartbeat") continue;
    const auto& body = Member(request, "transaction");
    const auto operation = Text(body, "operation");
    const auto& args = Member(body, "args");
    Json result;
    if (operation == "probe") {
      Check(probe && ++permits == 1 && !grants, "repeated probe permit");
      if (mode == "guard-probe-permit") usleep(2'100'000);
      result =
          Object({{"allowed", Boolean(true)}, {"generation", Unsigned(2)}});
    } else if (operation == "quarantine") {
      const auto expected =
          mode == "guard-probe-change" ? "identity_invalid" : "device_failure";
      Check(++quarantines == 1 && Text(args, "reason") == expected,
            "invalid quarantine");
      result = Object({{"quarantine", String(expected)}});
    } else if (operation == (probe ? "authorize_after_probe" : "authorize")) {
      Check(++grants == 1 && Text(args, "role") == "model", "repeated grant");
      for (const auto& [key, value] : Member(args, "proof").object)
        Check(value.IsBool() && value.boolean, "negative proof");
      auto grant = Object({{"generation", Unsigned(generation)},
                           {"ticket", String(ticket)},
                           {"phase", String("authorized")},
                           {"owner", Json{}},
                           {"ready_at", Json{}},
                           {"controller_generation", Unsigned(1)}});
      result = Object({{"allowed", Boolean(true)},
                       {"role", String("model")},
                       {"grant", std::move(grant)},
                       {"quota_not_before_monotonic_ns", Unsigned(0)}});
    } else if (operation == "spawned") {
      Check(Barrier(mode) && rechecks == 2 && ++registered == 1 &&
                Text(args, "ticket") == ticket &&
                Integer(Member(args, "owner"), "pid"),
            "unexpected child");
      result = Object({{"recorded", Boolean(true)}});
    } else {
      Check(operation == "launch_memory" && grants == 1 && ++rechecks <= 2 &&
                Text(args, "ticket") == ticket &&
                Integer(args, "generation") == generation,
            "unexpected launch operation");
      result = Object({{"allowed", Boolean(Barrier(mode) && rechecks == 2)}});
    }
    Send(channel, Object({{"version", Unsigned(1)},
                          {"service_id", String(service)},
                          {"generation", Unsigned(1)},
                          {"reply_to", Unsigned(seq)},
                          {"ok", Boolean(true)},
                          {"result", std::move(result)}}));
  }
  Check(registered == unsigned(Barrier(mode)), "barrier count");
  Check(permits == unsigned(probe), "probe permit count");
  if (mode.starts_with("guard-")) {
    std::cout << grants << ' ' << rechecks << ' ' << quarantines << ' '
              << registered << std::endl;
    return;
  }
  if (mode == "host" && !grants) return;
  Check(
      grants == 1 && rechecks == (mode == "alter" || mode == "stop" ? 1u : 2u),
      "incorrect request counts");
}

void Set(const char* key, const std::string& value) {
  Check(!setenv(key, value.c_str(), 1), "test descriptor");
}

int Fixture(char** argv) {
  ProcessRecord self;
  int fds[2];
  Check(ReadProcess(getpid(), &self).ok() &&
            !socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, fds),
        "test parent");
  OwnedFd channel(fds[0]), child(fds[1]);
  std::string path = std::string(argv[6]) + "/cpu.lock";
  OwnedFd lease;
  if (std::string_view(argv[7]) == "guard-real") {
    const auto* inherited = std::getenv("Q4T_MANAGED_LEASE_FD");
    Check(inherited, "missing exclusive lease");
    lease.Reset(dup(Number(inherited, 1'000'000)));
    path = fs::read_symlink("/proc/self/fd/" + std::to_string(lease.Get()));
    Check(path.ends_with("/.q4t-work/gpu-exclusive.lock") &&
              CheckInheritedLease(lease.Get(), path).ok(),
          "device lease");
  } else {
    lease.Reset(
        open(path.c_str(), O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC, 0600));
    Check(lease.Get() >= 3 && !flock(lease.Get(), LOCK_EX | LOCK_NB),
          "test lease");
  }
  const auto pid = fork();
  Check(pid >= 0, "test fork");
  if (!pid) {
    alarm(22);
    channel.Reset();
    Set("Q4T_SERVICE_ID", argv[4]);
    Set("Q4T_CONTROLLER_GENERATION", "1");
    Set("Q4T_LEASE_PATH", path);
    Set("Q4T_LEASE_FD", std::to_string(lease.Get()));
    Set("Q4T_CONTROL_FD", std::to_string(child.Get()));
    Set("Q4T_GUARDIAN_PID", std::to_string(self.identity.pid));
    Set("Q4T_GUARDIAN_START", std::to_string(self.identity.start_ticks));
    Controller(argv);
    return 0;
  }
  child.Reset();
  try {
    Parent(channel.Get(), argv[7], argv[4]);
  } catch (...) {
    channel.Reset();
    waitpid(pid, nullptr, 0);
    throw;
  }
  int status;
  Check(waitpid(pid, &status, 0) == pid && status == 0, "controller failed");
  return 0;
}
}  // namespace

int main(int argc, char** argv) {
  if (argc == 2 && std::string_view(argv[1]) == "--native-observe")
    return guard_fixture::Observe();
  if (argc == 8 && std::string_view(argv[1]) == "--managed-exec") {
    // EOF is mandatory. Even a faulty controller cannot execute the engine.
    alarm(4);
    char byte;
    return recv(std::atoi(argv[2]), &byte, 1, 0) == 0 ? 0 : 3;
  }
  if (argc != 8 || argv[1][0] != '/') return 2;
  try {
    return Fixture(argv);
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
