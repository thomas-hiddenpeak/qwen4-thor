#include "q4t/service/service_cli.h"

#include <fcntl.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <map>
#include <memory>

#include "native_access.h"
#include "native_approval.h"
#include "native_deployment.h"
#include "native_limits.h"
#include "native_managed_control.h"
#include "native_managed_model.h"
#include "native_managed_access.h"
#include "native_managed_limits.h"
#include "native_managed_usage.h"
#include "native_managed_version.h"
#include "native_guardian_pin.h"
#ifdef Q4T_PINNED_INGRESS
#include "native_ingress_pin.h"
#endif
#include "native_state.h"
#include "native_selection.h"
#include "native_recovery.h"
#include "native_registration.h"
#include "native_outer.h"
#include "native_resource_observer.h"

namespace q4t::service {
namespace {
using namespace native;
namespace fs = std::filesystem;

constexpr char kHelp[] =
    "q4t service model-identity --model-dir DIR (full content read)\n"
    "q4t service model-binding --state DIR --model-dir DIR "
    "--model-profile-config FILE "
    "(print deployment proposal, no installation)\n"
    "q4t service managed-init|managed-publish|managed-rollback --state DIR "
    "--service-id UUID --request-id UUID --package DIR --manifest-sha256 SHA "
    "--model-dir DIR\n"
    "  publish and rollback also require --root DIR --expected-revision N "
    "--expected-manifest-sha256 SHA and either --release FILE --release-sha256 "
    "SHA (publish) or --generation-sha256 SHA (rollback)\n"
    "  registered transfers also require --version-cycle-id UUID "
    "--target-version-cycle-id UUID\n"
    "q4t service qualify-release --package DIR --manifest-sha256 SHA "
    "--model-dir DIR --release FILE --release-sha256 SHA "
    "--fallback-package DIR --fallback-manifest-sha256 SHA "
    "--fallback-release FILE --fallback-release-sha256 SHA "
    "[--model-profile-config FILE] [--prepare-approval none|rev796|rev798] "
    "(read "
    "only)\n"
    "rev798 retirement only: add --retire-rev798 PREVIOUS_PACKAGE to "
    "managed-deploy or its capacity operators on the new v30 root\n"
    "q4t service managed-register|managed-deploy --state DIR --service-id UUID "
    "--root DIR --expected-revision N --package DIR --manifest-sha256 SHA "
    "--model-dir DIR --request-id NEW_CYCLE_UUID --fallback-package DIR "
    "--fallback-manifest-sha256 SHA --fallback-release FILE "
    "--fallback-release-sha256 SHA\n"
    "  deploy also requires --release FILE --release-sha256 SHA "
    "--expected-manifest-sha256 SHA --version-cycle-id UUID "
    "--expected-version-revision N\n"
    "q4t service managed-deployment-plan|managed-archive|managed-restore "
    "--state DIR --service-id UUID --package DIR --manifest-sha256 SHA "
    "--model-dir DIR --root DIR --expected-revision N --version-cycle-id UUID "
    "[--plan-sha256 SHA]\n"
    "q4t service managed-replay-version --state DIR --service-id UUID "
    "--package DIR --manifest-sha256 SHA --model-dir DIR --root DIR "
    "--expected-revision N --version-cycle-id UUID\n"
    "q4t service managed-replay --state DIR --service-id UUID --package DIR "
    "--manifest-sha256 SHA (finish staged journal writes only)\n"
    "q4t service managed-reconcile --state DIR --service-id UUID --package DIR "
    "--manifest-sha256 SHA --expected-revision N --expected-outer-revision N "
    "(offline prior-boot cleanup)\n"
    "q4t service managed-run|managed-resume [--daemon [--startup-timeout-ms "
    "N]] --state DIR --service-id UUID "
    "--package DIR "
    "--manifest-sha256 SHA --model-dir DIR --lease FILE "
    "[--version-cycle-id UUID] --expected-revision N --expected-outer-revision "
    "N "
    "(foreground by default, "
    "use q4t-resource-enter for bound domains)\n"
    "q4t service managed-status|managed-stop --state DIR --service-id UUID "
    "--package DIR --manifest-sha256 SHA (published managed service)\n"
    "q4t service verify-versions --state DIR --service-id UUID --package DIR "
    "--manifest-sha256 SHA --model-dir DIR (read only)\n"
    "q4t service verify-access --state DIR --service-id UUID "
    "(read only, managed credential journal)\n"
    "q4t service verify-limits --state DIR --service-id UUID "
    "(read only, managed client limits journal)\n"
    "q4t service verify-usage --state DIR --service-id UUID "
    "(read only, managed client usage journal)\n"
    "q4t service verify-recovery --state DIR --service-id UUID [--outer "
    "required] "
    "(read only, managed restart journal)\n"
    "q4t service verify-resources --resource-directory DIR --service-id UUID "
    "[--sample-binding-sha256 SHA] (read only, sample inside service only)\n"
    "q4t service verify-profiles --package DIR --manifest-sha256 SHA "
    "--model-dir DIR [--model-profile-config FILE | --selection-state DIR "
    "--service-id UUID] "
    "[--deployment required] (read only, pinned managed recovery evidence)\n"
#ifndef Q4T_MANAGED_ONLY
    "q4t service rebind-model --state DIR --expected-selection SHA "
    "--model-dir DIR [--model-profile-config FILE] (stopped only)\n"
    "q4t service init --state NEW_DIR --model-dir DIR --port PORT --lease "
    "FILE [--capacity-config JSON_FILE] [--client-policy-file FILE] "
    "[--ingress-config FILE] [--application-state-config FILE] "
    "[--model-profile-config FILE] [--resource-directory DIR --service-id "
    "UUID --resource-binding-sha256 SHA]\n"
    "Use q4t-resource-enter for resource-bound starts.\n"
    "q4t service check|status|start|run|stop|version-status --state DIR\n"
    "q4t service usage-status --state DIR\n"
    "q4t service limits-status --state DIR [--request-id UUID]\n"
    "q4t service limits-propose --state DIR --limits FILE --proposal NEW_FILE "
    "[--request-id UUID]\n"
    "q4t service limits-apply --state DIR --proposal FILE [--wait-seconds N]\n"
    "q4t service access-status --state DIR [--request-id UUID]\n"
    "q4t service access-propose --state DIR --keys FILE --proposal NEW_FILE "
    "[--request-id UUID]\n"
    "q4t service access-apply --state DIR --proposal FILE [--wait-seconds N]\n"
    "q4t service upgrade --state DIR --expected-selection ID "
    "--engine-sha256 SHA --guardian-sha256 SHA [--ingress-sha256 SHA]\n"
    "q4t service rollback --state DIR --expected-selection ID\n"
    "Run upgrade with the new q4t. Stop before switching. The engine and "
    "Guardian must be installed together in a separate directory.\n"
#endif
    "Loopback backend. Remote ingress requires TLS. Use the same GPU lock "
    "for all instances. Keep q4t-guardian next to q4t. Use the pinned "
    "manager to start and upgrade registered packages.\n";

Json Message(const Settings& settings, const std::string& op) {
  return w::Object({{"service_id", w::String(settings.id)},
                    {"version", w::Unsigned(1)},
                    {"op", w::String(op)}});
}

Json Reply(int fd, const Settings& settings, ProcessIdentity owner, int ms) {
  auto reply = Receive(fd, ms);
  Check(
      Text(reply, "service_id") == settings.id &&
          Integer(reply, "version") == 1 &&
          Integer(reply, "guardian_pid") == static_cast<uint64_t>(owner.pid) &&
          Integer(reply, "guardian_start_ticks") == owner.start_ticks,
      "wrong Guardian reply");
  return reply;
}
void Idle(const Json& state) {
  for (const auto& slot : state.Find("active")->object)
    Check(slot.second.IsNull(), "unfinished grant requires reconciliation");
  Check(Text(state, "desired") == "STOPPED",
        "unfinished run requires reconciliation");
}
Json Offline(const Settings& settings, bool stopping = false) {
  auto instance = LockInstance(settings, stopping ? InstanceAction::kStop
                                                 : InstanceAction::kObserve);
  auto writer = Lock(settings, "writer.lock", true);
  const auto state = ReadState(settings);
  Idle(state);
  return w::Object({{"service_id", w::String(settings.id)},
                    {"state", w::String("STOPPED")},
                    {"desired", w::String("STOPPED")},
                    {"live_control", w::Boolean(false)},
                    {"stop_durable", w::Boolean(true)},
                    {"cleanup_confirmed", w::Boolean(true)},
                    {"business_ready", w::Boolean(false)},
                    {"generations", *state.Find("generations")},
                    {"revision", *state.Find("revision")},
                    {"quarantine", *state.Find("quarantine")}});
}
Json Control(const Settings& settings, const std::string& op) {
  const auto name = "q4t-" + std::to_string(geteuid()) + "-" + settings.id;
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  Check(name.size() + 1 < sizeof(address.sun_path), "control name too long");
  std::memcpy(address.sun_path + 1, name.data(), name.size());
  OwnedFd fd(socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  Check(fd.Get() >= 0, "control socket unavailable");
  if (connect(fd.Get(), reinterpret_cast<sockaddr*>(&address),
              offsetof(sockaddr_un, sun_path) + 1 + name.size()) != 0) {
    Check(errno == ECONNREFUSED, "control unavailable");
    return Offline(settings, op == "stop");
  }
  ucred peer{};
  socklen_t size = sizeof(peer);
  ProcessRecord record;
  OwnedFd pidfd;
  Check(getsockopt(fd.Get(), SOL_SOCKET, SO_PEERCRED, &peer, &size) == 0 &&
            peer.uid == geteuid() && ReadProcess(peer.pid, &record).ok() &&
            OpenProcess(record.identity, &pidfd).ok() &&
            Hash("/proc/" + std::to_string(peer.pid) + "/exe") ==
                settings.guardian_hash,
        "unknown control peer");
  auto request = Message(settings, op);
  if (!settings.resource.IsNull())
    request.object.emplace_back("instance", w::String(ControlIdentity(settings)));
  Send(fd.Get(), request);
  auto reply =
      Reply(fd.Get(), settings, record.identity, op == "stop" ? 55'000 : 3'000);
  if (op == "stop") {
    Check(reply.GetBool("stop_durable") && reply.GetBool("cleanup_confirmed") &&
              reply.GetString("state") == "STOPPED",
          "stop unconfirmed");
    bool exited = false;
    for (int i = 0; i < 200 && !exited; ++i) {
      Check(ProcessExited(pidfd.Get(), &exited).ok(), "Guardian exit unknown");
      if (!exited) usleep(10'000);
    }
    Check(exited, "Guardian still running");
    return Offline(settings, true);
  }
  auto state = ReadState(settings);
  reply.object.emplace_back("desired", *state.Find("desired"));
  reply.object.emplace_back("live_control", w::Boolean(true));
  return reply;
}

// Only a status observation is accepted over this socket. A credential
// update is committed separately and installed by the gateway's own reader.
Json ObserveAccess(const Settings& s) {
  const auto status = Control(s, "status");
  if (!status.GetBool("live_control")) return {};
  const auto generation = Integer(status, "gateway_generation");
  const auto pid = Integer(status, "gateway_pid");
  Check(generation && pid >= 2 && pid <= INT32_MAX &&
            status.GetBool("gateway_ready"),
        "access gateway unavailable");
  const auto name = "q4t-ingress-" + std::to_string(geteuid()) + "-" + s.id +
                    "-" + std::to_string(generation) + "-access";
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  Check(name.size() < sizeof(address.sun_path), "invalid access address");
  std::memcpy(address.sun_path + 1, name.data(), name.size());
  OwnedFd fd(socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  Check(fd.Get() >= 0 &&
            connect(fd.Get(), reinterpret_cast<sockaddr*>(&address),
                    offsetof(sockaddr_un, sun_path) + name.size() + 1) == 0,
        "access unavailable");
  const ProcessIdentity identity{pid_t(pid),
                                 Integer(status, "gateway_start_ticks")};
  ucred peer{};
  socklen_t length = sizeof(peer);
  OwnedFd process;
  ProcessRecord record;
  Check(getsockopt(fd.Get(), SOL_SOCKET, SO_PEERCRED, &peer, &length) == 0 &&
            length == sizeof(peer) && peer.uid == geteuid() &&
            peer.pid == identity.pid && OpenProcess(identity, &process).ok() &&
            ReadProcess(peer.pid, &record).ok() &&
            record.identity == identity &&
            uint64_t(record.parent) == Integer(status, "guardian_pid") &&
            Hash("/proc/" + std::to_string(pid) + "/exe") == s.GatewayHash(),
        "unknown access gateway");
  Send(fd.Get(), w::Object({{"op", w::String("status")}}));
  auto reply = Receive(fd.Get(), 800);
  const auto* state = reply.Find("status");
  bool exited = false;
  Check(reply.GetBool("ok") && state && state->GetBool("configured") &&
            state->GetBool("credential_values_redacted") &&
            ProcessExited(process.Get(), &exited).ok() && !exited,
        "access status unavailable");
  const auto confirm = Control(s, "status");
  Check(Integer(confirm, "gateway_pid") == pid &&
            Integer(confirm, "gateway_generation") == generation &&
            Integer(confirm, "gateway_start_ticks") == identity.start_ticks &&
            confirm.GetBool("gateway_ready"),
        "access gateway changed");
  auto live = *state;
  live.object.emplace_back("entrypoint_pid", w::Unsigned(pid));
  live.object.emplace_back("entrypoint_start_ticks",
                           w::Unsigned(identity.start_ticks));
  live.object.emplace_back("gateway_generation", w::Unsigned(generation));
  return live;
}

Json ModelObservation(const Settings& s, bool usage) {
  const auto before = Control(s, "status");
  if (!before.GetBool("live_control")) return {};
  const auto generation = Integer(before, "model_generation");
  const auto pid = Integer(before, "model_pid");
  Check(generation && pid >= 2 && pid <= INT32_MAX &&
            before.GetBool("model_ready"),
        "model not ready");
  const ProcessIdentity owner{pid_t(pid), Integer(before, "model_start_ticks")};
  OwnedFd process;
  Check(OpenProcess(owner, &process).ok() &&
            Hash("/proc/" + std::to_string(pid) + "/exe") == s.engine_hash,
        "model identity changed");
  auto result = usage ? ObserveUsage(s, owner, generation)
                      : ObserveLimits(s, owner, generation);
  const auto after = Control(s, "status");
  bool exited = false;
  Check(Integer(after, "model_generation") == generation &&
            Integer(after, "model_pid") == pid &&
            Integer(after, "model_start_ticks") == owner.start_ticks &&
            after.GetBool("model_ready") &&
            ProcessExited(process.Get(), &exited).ok() && !exited,
        "model observation changed");
  result.object.emplace_back("model_generation", w::Unsigned(generation));
  result.object.emplace_back("model_pid", w::Unsigned(pid));
  result.object.emplace_back("model_start_ticks",
                             w::Unsigned(owner.start_ticks));
  result.object.emplace_back("quota_wait_ms",
                             w::Unsigned(Integer(after, "quota_wait_ms")));
  return result;
}

Json UsageStatus(const Settings& s) {
  Check(!s.policy_path.empty(), "usage requires a managed policy");
  auto result = DescribeUsage(s, Control(s, "status"));
  Json live;
  std::string mode = "unknown";
  try {
    live = ModelObservation(s, true);
    if (!live.IsNull() && !live.GetBool("frozen")) {
      auto receipt = Text(live, "receipt_sha256");
      if (receipt == Digest("null"))
        mode = "conservative_new_window";
      else if (result.Find("durable")->IsObject()) {
        const auto policy =
            s.managed_limits ? Meter(ReadLimits(s)) : ReadUsagePolicy(s);
        const auto plan =
            PlanUsage(s, policy, Integer(live, "model_generation"),
                      SystemId("boot_id"), Now());
        if (plan.exact && receipt == Digest(plan.payload))
          mode = "same_boot_exact";
      }
    }
  } catch (const std::exception&) {
  }
  result.object.emplace_back("continuity", w::String(mode));
  result.object.emplace_back(
      "live_error", w::String(live.IsNull() ? "usage_live_unknown" : ""));
  result.object.emplace_back("live", std::move(live));
  return result;
}

Json PublicationCommand(const Settings& s, const std::string& op,
                        const std::map<std::string, std::string>& options) {
  const bool limits = op.starts_with("limits-");
  Check(!s.access_id.empty() && (!limits || s.managed_limits),
        "state does not support this publication");
  const bool request = options.contains("--request-id");
  const std::string id = request ? options.at("--request-id") : "";
  if (op == "access-propose" || op == "limits-propose") {
    const auto source = limits ? "--limits" : "--keys";
    Check(options.size() == 3u + request && options.contains(source) &&
              options.contains("--proposal"),
          "invalid proposal options");
    const auto make = limits ? ProposeLimits : ProposeAccess;
    return make(s, options.at(source), options.at("--proposal"),
                request ? id : SystemId("uuid"));
  }
  const bool apply = op == "access-apply" || op == "limits-apply";
  unsigned wait = 0;
  Json result;
  if (apply) {
    const bool timed = options.contains("--wait-seconds");
    Check(options.size() == 2u + timed && options.contains("--proposal"),
          "invalid access-apply options");
    wait = timed ? Number(options.at("--wait-seconds"), 10) : 3;
    result = limits ? ApplyLimits(s, options.at("--proposal"))
                    : ApplyAccess(s, options.at("--proposal"));
  } else {
    Check(options.size() == 1u + request, "invalid access-status options");
    result = limits ? DescribeLimits(s, id) : DescribeAccess(s, id);
  }
  const auto until = Now() + wait * 1'000'000'000ULL;
  Json live;
  bool applied = false;
  do {
    try {
      live = limits ? ModelObservation(s, false) : ObserveAccess(s);
      if (live.IsNull()) break;
      const auto& target = apply ? result : *result.Find("durable");
      applied = !target.IsNull() &&
                Integer(live, "revision") == Integer(target, "revision") &&
                Text(live, limits ? "content_sha256" : "sha256") ==
                    Text(target, apply ? "policy_sha256" : "sha256");
    } catch (const std::exception&) {
      live = {};
    }
    if (applied || Now() >= until) break;
    usleep(50'000);
  } while (Now() < until);
  result.object.emplace_back(
      "live_error",
      w::String(live.IsNull() ? (limits ? "limits_live_unknown"
                                        : "credential_live_unknown")
                              : ""));
  result.object.emplace_back("live", std::move(live));
  result.object.emplace_back("live_applied", w::Boolean(applied));
  result.object.emplace_back("model_actions", w::Boolean(false));
  return result;
}

OwnedFd Lease(const std::string& path) {
  OwnedFd lease;
  if (const auto* value = std::getenv("Q4T_MANAGED_LEASE_FD")) {
    const int supplied = Number(value, 1'000'000);
    Check(CheckInheritedLease(supplied, path).ok(),
          "invalid inherited GPU lease");
    lease.Reset(fcntl(supplied, F_DUPFD_CLOEXEC, 3));
  } else {
    lease.Reset(
        open(path.c_str(), O_CLOEXEC | O_NOFOLLOW | O_RDWR | O_NONBLOCK));
    Check(lease.Get() >= 3 && flock(lease.Get(), LOCK_EX | LOCK_NB) == 0,
          "GPU lease busy");
  }
  Check(CheckInheritedLease(lease.Get(), path).ok(), "GPU lease not held");
  Check(RecoveryClear(path), "GPU lease recovery required");
  return lease;
}

volatile sig_atomic_t interrupted = 0;
void Interrupt(int) { interrupted = 1; }

// The CLI owns exactly one unreaped direct child. Never signal historical
// PIDs, or release their locks on a timeout. A live Guardian retains custody.
void WaitForExit(pid_t child, bool cancel) {
  uint64_t deadline = 0;
  for (;;) {
    int status = 0;
    const pid_t done = waitpid(child, &status, WNOHANG);
    if (done == child) {
      Check(WIFEXITED(status) && WEXITSTATUS(status) == 0,
            "Guardian terminated unexpectedly, check status");
      return;
    }
    Check(done == 0 || (done < 0 && errno == EINTR), "Guardian exit unknown");
    if ((cancel || interrupted) && !deadline) {
      Check(kill(child, SIGTERM) == 0 || errno == ESRCH, "cannot forward stop");
      deadline = Now() + 55'000'000'000ULL;
    }
    Check(!deadline || Now() < deadline, "stop unconfirmed, check status");
    usleep(50'000);
  }
}

Json Launch(const Settings& observed, bool daemon, const std::string& digest) {
  auto instance = LockInstance(observed, InstanceAction::kLaunch);
  const auto settings = Load(observed.directory);
  Check(settings.id == observed.id && settings.guardian_hash == kGuardianSha256,
        "use the selected native release");
#ifndef Q4T_ENABLE_XGRAMMAR
  Check(settings.capacity.IsNull(),
        "explicit capacity requires a structured engine");
#endif
  {
    auto writer = Lock(settings, "writer.lock");
    auto state = ReadState(settings);
    Idle(state);
    Check(state.Find("quarantine")->IsNull(), "persistent quarantine");
  }
  settings.Verify();
  if (!settings.access_id.empty()) ReadAccess(settings);
  if (settings.managed_limits) ReadLimits(settings);
  Check(fs::equivalent("/proc/self/exe", settings.engine),
        "use the pinned engine");
  Check(settings.resource.IsNull() == digest.empty(),
        "use the matching resource entry program for bound state");
  resources::Admission(settings, digest);
  auto lease = Lease(settings.lease);
  ProcessRecord self;
  Check(ReadProcess(getpid(), &self).ok(), "cannot identify launcher");
  int pair[2];
  Check(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
        "startup channel unavailable");
  OwnedFd parent(pair[0]), child(pair[1]);
  const auto lease_fd = std::to_string(lease.Get());
  const auto instance_fd = std::to_string(instance.Get());
  const auto channel = std::to_string(daemon ? child.Get() : 0);
  const auto pid = std::to_string(self.identity.pid);
  const auto ticks = std::to_string(self.identity.start_ticks);
  struct sigaction stop {};
  stop.sa_handler = Interrupt;
  sigemptyset(&stop.sa_mask);
  for (int signal : {SIGTERM, SIGHUP, SIGINT})
    Check(sigaction(signal, &stop, nullptr) == 0, "cannot capture stop signal");
  const auto guardian = fork();
  Check(guardian >= 0, "Guardian launch failed");
  if (!guardian) {
    if (setsid() < 0 || prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 ||
        close_range(3, ~0U, CLOSE_RANGE_CLOEXEC) != 0 ||
        fcntl(lease.Get(), F_SETFD, 0) != 0 ||
        fcntl(instance.Get(), F_SETFD, 0) != 0)
      _exit(125);
    if (daemon) {
      if (fcntl(child.Get(), F_SETFD, 0) != 0) _exit(125);
      int null = open("/dev/null", O_RDWR | O_CLOEXEC);
      if (null < 3) _exit(125);
      for (int fd = 0; fd < 3; ++fd)
        if (dup2(null, fd) < 0) _exit(125);
    }
    char* env[] = {nullptr};
    execle(settings.guardian.c_str(), "q4t-guardian", "--native-service",
           settings.directory.c_str(), lease_fd.c_str(), instance_fd.c_str(),
           channel.c_str(), pid.c_str(), ticks.c_str(), digest.c_str(),
           nullptr, env);
    _exit(126);
  }
  child.Reset();
  lease.Reset();
  instance.Reset();
  if (!daemon) {
    WaitForExit(guardian, false);
    return Offline(settings);
  }
  ProcessRecord record;
  try {
    Check(ReadProcess(guardian, &record).ok(),
          "Guardian exited during startup");
    Check(!interrupted, "startup cancelled");
    const auto ready = Reply(parent.Get(), settings, record.identity, 305'000);
    Check(ready.GetBool("business_ready") &&
              !ready.GetBool("daemon_detached") && !interrupted,
          "Guardian not ready or startup cancelled");
    Send(parent.Get(), Message(settings, "detach"));
  } catch (...) {
    parent.Reset();
    WaitForExit(guardian, true);
    Offline(settings);
    throw;
  }
  // After the commit was sent the daemon may already belong to the operator.
  try {
    auto result = Reply(parent.Get(), settings, record.identity, 3000);
    Check(result.GetBool("business_ready") && result.GetBool("daemon_detached"),
          "startup acknowledgement mismatch");
    return result;
  } catch (...) {
    throw std::runtime_error("startup commit unknown, check status");
  }
}

Json Dispatch(int argc, char** argv) {
  std::map<std::string, std::string> options;
  const std::string op = argv[2];
  const bool launch = op == "managed-run" || op == "managed-resume";
  const bool daemon =
      launch && argc > 3 && std::string_view(argv[3]) == "--daemon";
  for (int i = daemon ? 4 : 3; i < argc; i += 2)
    Check(i + 1 < argc && *argv[i + 1] &&
              options.emplace(argv[i], argv[i + 1]).second,
          "missing or duplicate argument");
  // Offline verification and durable STOP remain available from a separate
  // trusted operator. A v29 writer must itself be the approved dispatcher.
  if (op.starts_with("managed-") && op != "managed-status" &&
      op != "managed-stop" && options.contains("--package") &&
      options.contains("--manifest-sha256"))
    ManagedProfiles::ProcessLease(options.at("--package"),
                                  options.at("--manifest-sha256"),
                                  ManagedProfiles::Actor::kDispatcher);
  const auto with_models = options.contains("--model-profile-config");
  const auto read_models = [&] {
    return with_models ? NormalizeModels(ReadNativeProfile(
                             options.at("--model-profile-config")))
                       : Json{};
  };
  if (op == "model-binding") {
    Check(options.size() == 3u && with_models && options.contains("--state") &&
              options.contains("--model-dir"),
          "model-binding requires --state, --model-dir and "
          "--model-profile-config");
    return registration::ModelBinding(options.at("--state"),
                                      options.at("--model-dir"), read_models());
  }
  if (op == "model-identity") {
    Check(options.size() == 1 && options.contains("--model-dir"),
          "model-identity requires --model-dir");
    return MeasureModel(options.at("--model-dir")).content;
  }
  if (op == "qualify-release") return registration::QualifyRelease(options);
  if (op == "managed-init" || op == "managed-publish" ||
      op == "managed-rollback" || op == "managed-register" ||
      op == "managed-deploy" || op == "managed-deployment-plan" ||
      op == "managed-archive" || op == "managed-restore" ||
      op == "managed-replay-version") {
    auto lease = Lease(ManagedProfiles::ProcessLease(
        options.at("--package"), options.at("--manifest-sha256")));
    return registration::Execute(op, options, lease.Get());
  }
  if (op == "verify-versions") {
    Check(options.size() == 5, "expected published version identity");
    const auto& state = options.at("--state");
    const auto& id = options.at("--service-id");
    const auto& package = options.at("--package");
    const auto& manifest = options.at("--manifest-sha256");
    auto root = recovery::StateRoot(state);
    deployment::View view(state, root.Get(), id, package, manifest,
                          deployment::Mode::kPublished);
    versions::Gate gate(root.Get(), state, id, package, manifest,
                        options.at("--model-dir"));
    view.Verify();
    return gate.Inspect();
  }
  const bool replay = op == "managed-replay";
  const bool offline = replay || op == "managed-reconcile";
  if (launch || offline) {
    uint64_t wait = 360'000;
    if (daemon && options.contains("--startup-timeout-ms")) {
      wait = Number(options.at("--startup-timeout-ms"), 600'000);
      Check(wait, "positive startup timeout required");
      options.erase("--startup-timeout-ms");
    }
    const bool domain = !replay && options.contains("--resource-directory") &&
                        options.contains("--resource-binding-sha256");
    const bool cycle = launch && options.contains("--version-cycle-id");
    const auto required = replay ? 4u : offline ? 6u : 8u;
    Check(options.size() == required + (domain ? 2u : 0u) + cycle &&
              !std::getenv("Q4T_RESOURCE_DIRECTORY") &&
              !std::getenv("Q4T_RESOURCE_ENTRY_FD"),
          "expected published host-managed service");
    const auto path =
        fs::canonical("/proc/self/exe").parent_path() / "q4t-guardian";
    OwnedFd image(open(path.c_str(), O_NOFOLLOW | O_RDONLY | O_CLOEXEC |
                                        O_NONBLOCK));
    struct stat st {};
    Check(image.Get() >= 3 && !fstat(image.Get(), &st) &&
              S_ISREG(st.st_mode) && (st.st_mode & 0022) == 0 &&
              (st.st_uid == geteuid() || st.st_uid == 0) &&
              Hash("/proc/self/fd/" + std::to_string(image.Get())) ==
                  kGuardianSha256,
          "use the matching native Guardian");
    OwnedFd lease;
    std::vector<std::string> command{
        path, op == "managed-run" ? "--managed-supervisor" : "--" + op,
        options.at("--state"), options.at("--service-id"),
        options.at("--package"), options.at("--manifest-sha256")};
    if (!offline) {
      lease = Lease(options.at("--lease"));
      command.insert(command.end(), {options.at("--model-dir"),
                                     options.at("--lease"),
                                     std::to_string(lease.Get())});
    }
    if (domain) {
      command.push_back(options.at("--resource-directory"));
      command.push_back(options.at("--resource-binding-sha256"));
    }
    if (!replay) {
      command.push_back(options.at("--expected-revision"));
      command.push_back(options.at("--expected-outer-revision"));
    }
    if (cycle) {
      const auto& id = options.at("--version-cycle-id");
      Check(AccessUuid(id), "invalid managed version cycle");
      command.push_back(id);
    }
    if (daemon) {
      command[1] = op == "managed-run" ? "--managed-daemon"
                                       : "--managed-resume-daemon";
      command.push_back(std::to_string(wait));
    }
    std::vector<char*> arguments;
    for (auto& item : command) arguments.push_back(item.data());
    arguments.push_back(nullptr);
    char* clean[] = {nullptr};
    Check(!close_range(3, ~0U, CLOSE_RANGE_CLOEXEC) &&
              (offline || !fcntl(lease.Get(), F_SETFD, 0)),
          "cannot isolate native supervisor");
    fexecve(image.Get(), arguments.data(), clean);
    throw std::runtime_error("native supervisor exec failed");
  }
  if (op == "managed-status" || op == "managed-stop") {
    Check(options.size() == 4 && options.contains("--state") &&
              options.contains("--service-id") && options.contains("--package") &&
              options.contains("--manifest-sha256"),
          "published service identity required");
    return ManagedControl(options.at("--state"), options.at("--service-id"),
                          options.at("--package"),
                          options.at("--manifest-sha256"),
                          op == "managed-stop");
  }
  if (op == "verify-usage" || op == "verify-limits" || op == "verify-access") {
    Check(options.size() == 2 && options.contains("--state") &&
              options.contains("--service-id"),
          "invalid managed journal input");
    if (op == "verify-access")
      return managed_access::Inspect(options.at("--state"),
                                     options.at("--service-id"));
    if (op == "verify-limits")
      return managed_limits::Inspect(options.at("--state"),
                                     options.at("--service-id"));
    return managed_usage::Inspect(options.at("--state"),
                                  options.at("--service-id"));
  }
  if (op == "verify-recovery") {
    const bool combined = options.contains("--outer");
    Check(options.size() == (combined ? 3u : 2u) &&
              (!combined || options.at("--outer") == "required") &&
              options.contains("--state") && options.contains("--service-id"),
          "invalid verify-recovery input");
    if (combined)
      return outer::Inspect(options.at("--state"), options.at("--service-id"));
    return recovery::Inspect(options.at("--state"), options.at("--service-id"));
  }
  if (op == "verify-resources") {
    const bool sample = options.contains("--sample-binding-sha256");
    Check(options.size() == (sample ? 3u : 2u) &&
              options.contains("--resource-directory") &&
              options.contains("--service-id"),
          "invalid verify-resources input");
    return resources::ReadOnce(
        options.at("--resource-directory"), options.at("--service-id"),
        sample ? options.at("--sample-binding-sha256") : "");
  }
  if (op == "verify-profiles") {
    const bool inspect = options.contains("--selection-state");
    const bool installed = options.contains("--deployment");
    Check(options.size() == (inspect ? 5u : 3u) + installed + with_models &&
              !(inspect && with_models) &&
              (!installed ||
               (inspect && options.at("--deployment") == "required")) &&
              options.contains("--service-id") == inspect &&
              options.contains("--package") &&
              options.contains("--manifest-sha256") &&
              options.contains("--model-dir"),
          "invalid verify-profiles input or incomplete selection binding");
    OwnedFd pinned;
    if (inspect) pinned = profiles::Directory(options.at("--selection-state"));
    std::unique_ptr<deployment::View> view;
    if (installed)
      view = std::make_unique<deployment::View>(
          options.at("--selection-state"), pinned.Get(),
          options.at("--service-id"), options.at("--package"),
          options.at("--manifest-sha256"), deployment::Mode::kPublished);
    auto verified =
        ManagedProfiles::Read(
            options.at("--package"), options.at("--manifest-sha256"),
            options.at("--model-dir"),
            inspect ? options.at("--selection-state") : "", read_models())
            .bindings;
    if (inspect) {
      auto selection = profiles::Inspect({options.at("--selection-state"),
                                          options.at("--service-id"), verified,
                                          pinned.Get()});
      verified.object.emplace_back("selection", std::move(selection));
    }
    if (view) {
      auto report = view->Verify();
      Check(Text(report, "engine_sha256") == Text(verified, "engine_sha256"),
            "deployed engine differs from qualified profile");
      verified.object.emplace_back("deployment", std::move(report));
    }
    return verified;
  }
#ifdef Q4T_MANAGED_ONLY
  throw std::runtime_error("use an inference build for local operations");
#endif
  Check(options.contains("--state"), "--state required");
  const auto directory =
      fs::absolute(options.at("--state")).lexically_normal().string();
  if (op == "init") {
    Json binding;
    const bool resource = options.contains("--resource-directory");
    if (resource) {
      Check(options.contains("--service-id") &&
                options.contains("--resource-binding-sha256"),
            "resource service identity and binding digest required");
      binding = resources::Bind(options.at("--resource-directory"),
                                options.at("--service-id"),
                                options.at("--resource-binding-sha256"));
    }
    const bool models = options.contains("--model-profile-config");
    Check(!models || !options.at("--model-profile-config").empty(),
          "empty model profile path");
    const bool application = options.contains("--application-state-config");
    Check(!application || !options.at("--application-state-config").empty(),
          "empty application state path");
    const bool custom = options.contains("--capacity-config");
#ifndef Q4T_ENABLE_XGRAMMAR
    Check(!custom, "explicit capacity requires a structured engine");
#endif
    const bool policy = options.contains("--client-policy-file");
    const bool ingress = options.contains("--ingress-config");
    IngressBuild build;
#ifdef Q4T_PINNED_INGRESS
    build = {kIngressSha256, Q4T_PINNED_INGRESS_TLS};
#endif
    Check(!ingress || policy, "ingress requires a private client policy");
    Check(options.size() ==
                  4u + custom + policy + ingress + application + models +
                  3u * resource &&
              options.contains("--model-dir") && options.contains("--port") &&
              options.contains("--lease"),
          "init requires --model-dir, --lease and --port");
    return Offline(Initialize(
        directory, options.at("--model-dir"), options.at("--lease"),
        Number(options.at("--port"), 65535), kGuardianSha256,
        custom ? ReadCapacity(options.at("--capacity-config")) : Json{},
        policy ? options.at("--client-policy-file") : std::string{},
        ingress ? options.at("--ingress-config") : std::string{},
        application ? options.at("--application-state-config") : std::string{},
        models ? options.at("--model-profile-config") : std::string{}, build,
        binding));
  }
  if (op == "rebind-model") {
    Check(options.size() == 3u + with_models &&
              options.contains("--expected-selection") &&
              options.contains("--model-dir"),
          "invalid rebind-model arguments");
    return DescribeSelection(
        RebindModel(directory, options.at("--expected-selection"),
                    options.at("--model-dir"), read_models()));
  }
  if (op == "upgrade" || op == "rollback") {
    const bool rollback = op == "rollback";
    const bool ingress = options.contains("--ingress-sha256");
    Check(options.contains("--expected-selection") &&
              (rollback ? options.size() == 2
                        : options.size() == 4u + ingress &&
                              options.contains("--engine-sha256") &&
                              options.contains("--guardian-sha256")),
          "invalid version switch arguments");
    bool supports_tls = false;
    if (ingress) {
#ifdef Q4T_PINNED_INGRESS
      Check(options.at("--ingress-sha256") == kIngressSha256,
            "native gateway does not match this engine");
      supports_tls = Q4T_PINNED_INGRESS_TLS;
#else
      Check(false, "native gateway was not built with this engine");
#endif
    }
    if (!rollback)
      Check(options.at("--guardian-sha256") == kGuardianSha256,
            "native Guardian does not match this engine");
#ifndef Q4T_ENABLE_XGRAMMAR
    if (!rollback) {
      // Bind this preflight to the selection checked again under both locks.
      // A doomed upgrade must never persist a quarantine across rollback.
      const auto current = ReadSelection(directory);
      Check(current.id == options.at("--expected-selection"),
            "stale native selection, read version-status");
      Check(current.active.capacity.IsNull(),
            "explicit capacity requires a structured engine");
    }
#endif
    return DescribeSelection(SwitchSelection(
        directory, options.at("--expected-selection"),
        rollback ? "" : options.at("--engine-sha256"),
        rollback ? "" : options.at("--guardian-sha256"), rollback,
        ingress ? options.at("--ingress-sha256") : "", supports_tls));
  }
  if (op == "access-propose" || op == "access-status" || op == "access-apply" ||
      op == "limits-propose" || op == "limits-status" || op == "limits-apply")
    return PublicationCommand(Load(directory), op, options);
  const bool admitted = options.contains("--resource-binding-sha256");
  Check(options.size() == 1u + admitted &&
            (!admitted || op == "check" || op == "start" || op == "run"),
        "unexpected option");
  const auto digest = admitted ? options.at("--resource-binding-sha256") : "";
  if (op == "version-status")
    return DescribeSelection(ReadSelection(directory));
  auto settings = Load(directory);
  if (op == "usage-status") return UsageStatus(settings);
  if (op == "start" || op == "run") return Launch(settings, op == "start", digest);
  Check(op == "check" || op == "status" || op == "stop",
        "unknown service command");
  if (op == "check") {
    Check(settings.resource.IsNull() == !admitted,
          "use the matching resource entry program for bound state");
    resources::Admission(settings, digest);
    if (admitted)
      Check(fs::equivalent("/proc/self/exe", settings.engine),
            "use the pinned resource entry program");
    settings.Verify();
    if (!settings.access_id.empty()) ReadAccess(settings);
    if (settings.managed_limits) ReadLimits(settings);
  }
  auto result = Control(settings, op == "stop" ? "stop" : "status");
  if (admitted)
    result.object.emplace_back("resource_binding_sha256", w::String(digest));
  return result;
}
}  // namespace

int RunService(int argc, char** argv) {
  if (argc < 3 || (argc == 3 && std::string(argv[2]) == "--help")) {
    std::fputs(kHelp, stdout);
    return argc == 3 ? 0 : 2;
  }
  try {
    auto reply = Dispatch(argc, argv);
    if (std::string_view(argv[2]) == "model-binding" ||
        (std::string_view(argv[2]) == "qualify-release" &&
         reply.Has("stopped_v28"))) {
      const auto data = native::profiles::Canonical(reply) + "\n";
      return std::fwrite(data.data(), 1, data.size(), stdout) == data.size() &&
                     !std::fflush(stdout)
                 ? 0
                 : 1;
    }
    std::puts(native::Encode(reply).c_str());
    if (std::string_view(argv[2]) == "managed-stop")
      return reply.GetBool("stop_durable") && reply.GetBool("cleanup_confirmed")
                 ? 0
                 : 1;
    if (std::string_view(argv[2]) == "managed-status")
      return reply.GetString("state") == "UNKNOWN" ? 1 : 0;
    return reply.GetString("durable_error").empty() ? 0 : 1;
  } catch (const std::exception& error) {
    const std::string operation = argv[2];
    if (operation == "managed-status" || operation == "managed-stop") {
      std::puts(R"({"state":"UNKNOWN","business_ready":false,)"
                R"("stop_durable":false,"cleanup_confirmed":false,)"
                R"("code":"managed_control_unconfirmed"})");
      return 1;
    }
    if (operation == "limits-propose" || operation == "limits-apply" ||
        operation == "limits-status" || operation == "usage-status") {
      const std::string_view reason = error.what();
      const char* code = operation == "usage-status" ? "usage_state_rejected"
                                                     : "limits_policy_rejected";
      if (reason == "limits publication pending")
        code = "limits_publication_pending";
      if (reason == "limits revision conflict")
        code = "limits_revision_conflict";
      if (reason == "limits idempotency conflict")
        code = "limits_idempotency_conflict";
      if (reason == "service busy or transitioning")
        code = "limits_writer_busy";
      if (reason == "client limits exceed fair capacity")
        code = "limits_capacity_exceeded";
      std::printf(
          R"({"status":"FAILED","code":"%s","commit_state":"UNKNOWN","live_applied":false,"model_actions":false})"
          "\n",
          code);
      return 1;
    }
    if (operation == "access-propose" || operation == "access-apply" ||
        operation == "access-status") {
      std::string_view reason = error.what();
      const char* code = "credential_policy_rejected";
      if (reason == "credential revision conflict")
        code = "credential_revision_conflict";
      if (reason == "credential idempotency conflict")
        code = "credential_idempotency_conflict";
      if (reason == "service busy or transitioning")
        code = "credential_writer_busy";
      if (reason == "credential key or ownership rejected")
        code = "credential_owner_conflict";
      std::printf(
          R"({"status":"FAILED","code":"%s","commit_state":"UNKNOWN","live_applied":false,"model_actions":false})"
          "\n",
          code);
      return 1;
    }
    std::fprintf(stderr, "Native service command failed. %s\n", error.what());
    return 1;
  }
}
}  // namespace q4t::service
