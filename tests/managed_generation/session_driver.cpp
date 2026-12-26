// Private fixture. The production library receives the externally approved
// plan and preflight, and owns the grant, barrier and binding sequence.
#include <signal.h>
#include <unistd.h>

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>

#include "native_managed_session.h"

namespace q4t::service::native::managed {
struct StabilityFixture {
  static bool Reported(const Session& session) {
    return session.stable_reported_;
  }
};
}  // namespace q4t::service::native::managed

namespace {
volatile sig_atomic_t stopped = 0;
void Stop(int) { stopped = 1; }
}  // namespace

int SessionChild(int argc, char** argv) {
  using namespace q4t::service;
  using namespace q4t::service::native;
  namespace fs = std::filesystem;
  Check(argc == 7 && getenv("Q4T_SERVICE_ID"), "test child");
  struct sigaction action {};
  action.sa_handler = Stop;
  sigemptyset(&action.sa_mask);
  Check(!sigaction(SIGTERM, &action, nullptr), "stop signal");
  ProcessRecord self;
  Check(ReadProcess(getpid(), &self).ok(), "test controller");
  const auto plan = gateway::ReadPlan(
      argv[2], argv[3], getenv("Q4T_SERVICE_ID"), self.identity, 1);
  const std::string mode = argv[6];
  const bool probe = mode.starts_with("device-");
  const auto root = fs::path(plan.directory);
  const auto mark = [&](const std::string& name) {
    std::ofstream(root / name) << "observed\n";
  };
  // The caller arranges GPU exclusion around the whole real-model run.
  // CPU runs use a disposable lease and the compiled CPU peer.
  int pause_at = 0;
  managed::Session* active = nullptr;
  int reporting = 0;
  managed::Session session(plan, [&] {
    if (mode == "fault-stop" && active &&
        active->Fault() == managed::FaultResult::kUnconfirmed &&
        ++reporting == 2)
      pause_at = 1;
    // The external observer requests a real durable stop after the
    // serving loop's guard, in a selected call to the signal reader.
    if (pause_at && --pause_at == 0) {
      mark("in-stop-check");
      auto end = Now() + 3'000'000'000;
      while (!stopped && Now() < end) usleep(1000);
      Check(stopped, "missing stop signal");
    }
    return stopped != 0;
  });
  active = &session;
  if (mode == "device-replace" &&
      std::string(getenv("Q4T_CONTROLLER_GENERATION")) == "2") {
    // Try from a fresh controller, after the previous model cooldown, with
    // no in-memory fault or previous probe result in this Session.
    const auto end = Now() + 6'000'000'000;
    while (!stopped && Now() < end) {
      session.Heartbeat();
      usleep(20000);
    }
    for (int n = 0; n < 3; ++n)
      Check(!session.Authorize([] { return true; }) && !session.Granted(),
            "new controller bypassed probe");
    mark("blocked");
    while (!stopped) {
      session.Heartbeat();
      usleep(10000);
    }
    return 0;
  }
  if (probe) {
    bool attempted = false;
    Check(!session.Probe([&] { return attempted = true; }) && !attempted,
          "probe without retired generation");
  }
  Check(!session.Authorize([] { return false; }), "no preflight");
  int count = 0;
  for (int round = 1; round <= 2; ++round) {
    const auto preflight = [&] {
      ++count;
      if (count == 3 && mode == "pending") {
        mark("registered");
        while (!stopped && !fs::exists(root / "allow")) usleep(5000);
      }
      return !stopped;
    };
    const auto start = Now();
    while (!session.Granted()) {
      Check(Now() - start < 30'000'000'000, "authorization timeout");
      if (!session.Authorize([] { return true; })) usleep(100000);
    }
    const int history = mode == "unknown-history" ? 2
                        : mode == "full-history"  ? 16
                                                  : 0;
    Check(session.Generation() == uint64_t(round + history),
          "generation budget");
    const auto index = std::to_string(session.Generation());
    Settings settings;
    settings.id = plan.service;
    settings.engine = argv[4];
    settings.model = argv[5];
    settings.capacity = plan.primary;
    settings.port = plan.entry.config.backend;
    settings.operations = plan.entry.config.operations;
    settings.policy_path = root / ("client-" + index + ".json");
    std::ifstream stream(settings.policy_path);
    std::string raw;
    std::getline(stream, raw);
    raw += '\n';
    settings.policy_sha256 = Digest(raw);
    managed::Launch request;
    request.probe = {(root / "bin/q4t-cuda-probe").string(), Digest("unused")};
    if (probe) {
      std::ifstream pin(root / "device-sha256");
      Check(bool(pin >> request.probe.sha256), "fixture probe digest");
    }
    request.faults =
        managed::FaultKeys::From(plan.engine, w::Object({}), w::Object({}));
    request.generation = session.Generation();
    request.args = ModelArguments(settings);
    request.capacity = plan.primary_sha;
    request.policy = raw;
    Check(!session.Start(request, [] { return false; }) && session.Granted(),
          "deferred grant");
    if (mode == "normal" || mode == "pending") {
      // Inconsistent inputs must not spend a grant or start the model.
      for (auto fault : {"--host", "--port", "--max-len", "capacity", "policy",
                         "generation", "wrong-engine", "same-key"}) {
        auto wrong = request;
        if (std::string_view(fault) == "generation")
          ++wrong.generation;
        else if (std::string_view(fault) == "wrong-engine")
          wrong.faults.engine = Digest("another binary");
        else if (std::string_view(fault) == "same-key")
          wrong.faults.ple = wrong.faults.cuda;
        else if (std::string_view(fault) == "capacity")
          wrong.capacity = plan.light_sha;
        else if (std::string_view(fault) == "policy")
          wrong.policy += " ";
        else {
          auto it = std::find(wrong.args.begin(), wrong.args.end(), fault);
          Check(it != wrong.args.end(), "fault injection");
          *++it = std::string_view(fault) == "--host" ? "0.0.0.0" : "1";
        }
        bool rejected = false;
        try {
          session.Start(wrong, [] { return true; });
        } catch (const std::exception&) {
          rejected = true;
        }
        Check(rejected && session.Granted() && session.Owner().pid <= 0,
              "conflicting launch");
      }
    }
    // Stop while the granting parent holds the final pre-exec check.
    count = 1;
    while (!session.Start(request, preflight)) {
      session.Heartbeat();
      Check(Now() - start < 30'000'000'000, "memory timeout");
      count = 1;
      usleep(100000);
    }
    if (fs::exists(root / "startup-fault")) {
      using managed::FaultResult;
      const auto timeout = Now() + 5'000'000'000;
      while (session.Fault() == FaultResult::kNone) {
        session.Heartbeat();
        Check(Now() < timeout && !session.StartupReady() && !session.Ready(),
              "startup fault not fenced");
        usleep(10000);
      }
      const bool cuda = session.Fault() == FaultResult::kRequiresProbe;
      Check(cuda || session.Fault() == FaultResult::kRecorded,
            "unconfirmed startup fault");
      session.Retire();
      if (cuda)
        Check(!session.Authorize([] { return true; }) && !session.Granted(),
              "pre-ready CUDA probe bypass");
      mark(cuda ? "cuda-retired" : "ple-retired");
      while (!stopped) {
        session.Heartbeat();
        usleep(10000);
      }
      return 0;
    }
    if (fs::exists(root / "exit-status")) {
      const auto timeout = Now() + 5'000'000'000;
      while (!session.Exited()) {
        session.Heartbeat();
        Check(Now() < timeout, "fixture exit timeout");
        usleep(10000);
      }
      mark(session.HandleExit() ? "pressure" : "unexpected");
      while (!stopped) {
        session.Heartbeat();
        usleep(10000);
      }
      return 0;
    }
    const auto deadline = Now() + 300'000'000'000;
    while (!session.BeginCheck()) {
      Check(Now() < deadline, "startup deadline");
      usleep(100000);
    }
    while (!session.Committed()) {
      session.Tick();
      Check(Now() < deadline, "activation deadline");
      usleep(10000);
    }
    Check(session.Ready() || stopped, "session admission");
    const auto result = session.Result();
    Check(!result.refusal && !result.id.empty(), "self-check result");
    std::ofstream(root / ("check-" + index))
        << result.prompt << ' ' << result.completion << '\n';
    const bool progress = fs::exists(root / "progress-mode");
    bool reported = false;
    uint64_t next = 0;
    auto prior = managed::CoreStatus::kActivated;
    int changes = 0;
    while (!stopped && !(round == 1 && fs::exists(root / "replace"))) {
      session.Tick();
      if (progress) {
        if (!reported && managed::StabilityFixture::Reported(session)) {
          Check(session.Ready(), "stability report closed admission");
          mark("stability-replied");
          reported = true;
        }
        if (session.Fault() == managed::FaultResult::kRequiresProbe) {
          Check(!session.Ready() && session.Committed(), "deadline not fenced");
          break;
        }
        if (session.Ready() && Now() >= next) {
          const bool live = session.Observed();
          session.Report("READY", live ? "none" : "progress_observation_unavailable",
                         live);
          next = Now() + 100'000'000;
        }
      }
      if (mode == "reply-stop" &&
          session.Fault() == managed::FaultResult::kUnconfirmed) {
        Check(!stopped && session.Committed() && !session.Ready() &&
                  session.Health() == managed::CoreStatus::kPleUnavailable,
              "withdrawal must precede the stop signal");
        session.Tick();
        Check(!session.Ready() && session.Committed() &&
                  session.Fault() == managed::FaultResult::kUnconfirmed,
              "withdrawal must stay closed");
        mark("withdrawn");
        const auto end = Now() + 4'000'000'000;
        while (!stopped && Now() < end) usleep(1000);
        Check(stopped, "missing durable stop");
      }
      if ((mode == "observe" || history || (probe && round == 1)) &&
          session.Health() != prior) {
        prior = session.Health();
        const char* name = nullptr;
        switch (prior) {
          case managed::CoreStatus::kReady:
            name = "open";
            break;
          case managed::CoreStatus::kNotReady:
            name = "closed";
            break;
          case managed::CoreStatus::kUnknown:
            name = "missing";
            break;
          case managed::CoreStatus::kPleUnavailable:
            name = "ple";
            break;
          case managed::CoreStatus::kCudaContext:
            name = "cuda";
            break;
          case managed::CoreStatus::kActivated:
            break;
        }
        Check(name && session.Committed(), "fixture health");
        if (prior == managed::CoreStatus::kPleUnavailable)
          Check(session.Fault() == managed::FaultResult::kRecorded ||
                    session.Fault() == managed::FaultResult::kQuarantined,
                "PLE receipt");
        else if (prior == managed::CoreStatus::kCudaContext)
          Check(session.Fault() == managed::FaultResult::kRequiresProbe,
                "CUDA receipt");
        else
          Check(session.Fault() == managed::FaultResult::kNone,
                "unexpected incident");
        mark("probe-" + std::to_string(++changes) + "-" + name);
        if (session.Fault() == managed::FaultResult::kQuarantined) break;
      }
      usleep(10000);
    }
    if (mode == "stop-tick") {
      pause_at = 1;
      session.Tick();
    }
    if (mode == "stop-close") pause_at = 2;
    if (mode == "fault-stop")
      Check(stopped && reporting >= 2 &&
                session.Fault() == managed::FaultResult::kUnconfirmed,
            "expected a withdrawn fault reply");
    session.CloseAdmission();
    if (mode == "stop-drain") pause_at = 2;
    Check(session.Drain(Now() + 4'000'000'000), "failed usage seal");
    mark("sealed-" + index);
    if (stopped) return 0;
    if (probe)
      Check(!session.Probe([] { return true; }), "probe before retirement");
    session.Retire();
    mark("retired-" + index);
    if (progress) {
      Check(session.Fault() == managed::FaultResult::kRequiresProbe &&
                !session.Authorize([] { return true; }) && !session.Granted(),
            "deadline authorized without a probe");
      mark("probe-required");
      while (!stopped) {
        session.Heartbeat();
        usleep(10000);
      }
      return 0;
    }
    if (probe && round == 1) {
      using managed::FaultResult;
      Check(session.Fault() == FaultResult::kRequiresProbe &&
                !session.Authorize([] { return true; }) &&
                !session.Probe([] { return false; }),
            "missing mandatory preflight");
      int calls = 0;
      const bool passed = session.Probe([&] {
        ++calls;
        if (mode == "device-mutated" && calls == 2)
          fs::rename(root / "alternate", request.probe.path);
        return !(mode == "device-defer" && calls == 2) &&
               !(mode == "device-post" && calls == 3);
      });
      if (stopped) {
        Check(!passed, "stopped probe");
        return 0;
      }
      if (mode == "device-replace") {
        Check(passed && !session.Granted(), "probe before controller loss");
        mark("lost");
        _exit(7);
      }
      const bool success = mode == "device-real" || mode == "device-ok";
      const bool quarantined =
          mode == "device-ecc" || mode == "device-late-ecc" ||
          mode == "device-identity" || mode == "device-mutated";
      Check(passed == success && !session.Probe([] { return true; }) &&
                session.Fault() == (success       ? FaultResult::kProbePassed
                                    : quarantined ? FaultResult::kQuarantined
                                                  : FaultResult::kProbeFailed),
            "inconsistent one-shot probe outcome");
      bool empty = false;
      Check(NoChildren(&empty).ok() && empty && !session.Granted(),
            "probe left a child or grant");
      if (success) {
        Check(calls == 3 && !session.Authorize([] { return false; }),
              "probe bypassed preflight");
        fs::remove(root / "health-mode");
        mark("passed");
        continue;
      }
      Check(!session.Authorize([] { return true; }), "unusable device");
      mark("blocked");
      while (!stopped) {
        session.Heartbeat();
        usleep(10000);
      }
      return 0;
    }
    if (session.Fault() == managed::FaultResult::kQuarantined ||
        session.Fault() == managed::FaultResult::kRequiresProbe) {
      bool called = false;
      Check(!session.Authorize([&] {
        called = true;
        return true;
      }) && !called,
            "generic authorization bypassed recovery gate");
      mark("denied-" + index);
      while (!stopped) {
        session.Heartbeat();
        usleep(10000);
      }
      return 0;
    }
  }
  return 1;
}
