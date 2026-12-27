#include "native_managed_session.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <sysexits.h>
#include <unistd.h>

#include <cstdlib>

#include "native_access.h"
#include "native_usage.h"
#include "q4t/server/server_options.h"

namespace q4t::service::native::managed {
namespace {
using profiles::Flag;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1'000'000'000;
constexpr auto kBad = "unconfirmed managed model transaction";

std::string Required(const char* name) {
  const char* value = getenv(name);
  Check(value && *value, kBad);
  return value;
}

Json OwnerRecord(ProcessIdentity owner, const std::string& boot) {
  return Object({{"pid", Unsigned(owner.pid)},
                 {"start_ticks", Unsigned(owner.start_ticks)},
                 {"boot_id", String(boot)}});
}

Json Ticket(const std::string& ticket, const char* field, Json value) {
  return Object({{"role", String("model")},
                 {"ticket", String(ticket)},
                 {field, std::move(value)}});
}

}  // namespace

// The deployment owner supplies the qualified paths and application
// options. Reject a conflicting listener, policy or capacity before a
// direct child can bind or allocate. A v28 engine has no digest option.
void CheckArguments(const gateway::Plan& plan, const Launch& launch) {
  const auto& args = launch.args;
  Check(launch.faults.engine == plan.engine && AccessHash(launch.faults.ple) &&
            AccessHash(launch.faults.cuda) && AccessHash(launch.faults.unknown) &&
            AccessHash(launch.faults.deadline) &&
            launch.faults.deadline != launch.faults.cuda &&
            launch.faults.deadline != launch.faults.ple &&
            launch.faults.deadline != launch.faults.unknown &&
            launch.faults.ple != launch.faults.cuda &&
            AccessHash(launch.probe.sha256) &&
            launch.probe.path.starts_with('/') &&
            launch.probe.path.ends_with("/bin/q4t-cuda-probe") &&
            launch.probe.path.size() <= 4096 &&
            !launch.probe.path.contains('\0'),
        kBad);
  Check((launch.capacity == plan.primary_sha ||
         launch.capacity == plan.light_sha) &&
            args.size() >= 4 && args.size() <= 256 && args[1] == "serve",
        kBad);
  const auto& config = plan.entry.config;
  const bool primary = launch.capacity == plan.primary_sha;
  const auto& expected = primary ? plan.primary : plan.light;
  std::vector<std::string_view> flags(args.begin() + 2, args.end());
  server::ServerOptions options;
  Check(server::ParseServerOptions(flags, &options).ok() &&
            options.host == "127.0.0.1" && options.port == config.backend &&
            options.operations_port == config.operations &&
            !options.client_policy_file.empty() &&
            (options.client_policy_sha256.empty() ||
             options.client_policy_sha256 == Digest(launch.policy)) &&
            options.no_mtp != primary && !options.no_budget &&
            options.seq_capacities.empty() &&
            options.allow_media == expected.GetBool("allow_media") &&
            options.require_cuda_mps == expected.GetBool("require_cuda_mps"),
        kBad);
  const auto& quota = Member(expected, "cuda_allocation_limit_mib");
  Check((quota.IsString() && options.cuda_allocation_limit_mib == -1) ||
            (quota.IsNumber() &&
             quota.str == std::to_string(options.cuda_allocation_limit_mib)),
        kBad);
  for (const auto& [key, value] :
       std::initializer_list<std::pair<const char*, int>>{
           {"max_seq", options.max_seq},
           {"max_len", options.max_len},
           {"max_tokens", options.max_tokens},
           {"max_prefill", options.max_prefill},
           {"mtp_k", options.mtp_k},
           {"request_deadline_ms", options.request_deadline_ms},
           {"max_queued_requests", options.max_queued_requests},
           {"max_inflight_requests", options.max_inflight_requests},
           {"cuda_async_pool_limit_mib", options.cuda_async_pool_limit_mib},
           {"min_available_memory_mib", options.min_available_memory_mib},
           {"memory_recovery_margin_mib", options.memory_recovery_margin_mib},
           {"startup_memory_headroom_mib",
            options.startup_memory_headroom_mib}})
    Check(value >= 0 && Integer(expected, key) == uint64_t(value), kBad);
}

Session::Session(const gateway::Plan& plan, Guard stopping)
    : plan_(plan),
      activation_(plan),
      stopping_(std::move(stopping)),
      boot_(SystemId("boot_id")) {
  parent_ = {pid_t(Number(Required("Q4T_GUARDIAN_PID"), INT32_MAX)),
             Number(Required("Q4T_GUARDIAN_START"), INT64_MAX)};
  channel_ = Number(Required("Q4T_CONTROL_FD"), 1'000'000);
  controller_ = Number(Required("Q4T_CONTROLLER_GENERATION"), INT64_MAX);
  lease_ = Number(Required("Q4T_LEASE_FD"), 1'000'000);
  path_ = Required("Q4T_LEASE_PATH");
  int type = 0;
  socklen_t size = sizeof(type);
  Check(stopping_ && controller_ && AccessUuid(plan.service) &&
            Required("Q4T_SERVICE_ID") == plan.service && channel_ >= 3 &&
            lease_ >= 3 && channel_ != lease_ &&
            !getsockopt(channel_, SOL_SOCKET, SO_TYPE, &type, &size) &&
            type == SOCK_SEQPACKET && !fcntl(channel_, F_SETFD, FD_CLOEXEC),
        kBad);
  CheckPeer(channel_, parent_);
  Check(CheckInheritedLease(lease_, path_).ok(), kBad);
  Event("ready");
}

Session::~Session() {
  // If the controller cannot finish retirement, the Guardian remains the
  // owner of cleanup. Never publish retirement on a signal alone.
  if (child_.pidfd.Get() >= 0) SignalProcess(child_.pidfd.Get(), SIGTERM);
}

bool Session::Running(bool allow_drain) const {
  const bool stop = Stopping();
  Check(state_ != State::kFailed && getppid() == parent_.pid &&
            (!stop || allow_drain),
        kBad);
  return !stop;
}

void Session::VerifyLease() const {
  AssertLive();
  Check(CheckInheritedLease(lease_, path_).ok() && RecoveryClear(path_), kBad);
}

uint64_t Session::Event(const char* name, Json value) {
  // The Guardian has already withdrawn admission before signaling stop.
  // Only advisory messages can be omitted while sealing. A transaction,
  // including a new grant or a ready request, must still fail closed.
  const bool advisory = (Committed() || state_ == State::kClosing) &&
                        (std::string_view(name) == "heartbeat" ||
                         std::string_view(name) == "admission");
  if (!Running(advisory)) return 0;
  Check(sequence_ < INT64_MAX, kBad);
  auto message = Object({{"version", Unsigned(1)},
                         {"service_id", String(plan_.service)},
                         {"generation", Unsigned(controller_)},
                         {"sequence", Unsigned(++sequence_)},
                         {"event", String(name)}});
  if (!value.IsNull()) message.object.emplace_back(name, std::move(value));
  try {
    Send(channel_, message);
  } catch (...) {
    // SIGTERM can interrupt send itself. No later transactions can be
    // issued during a terminal stop, so never retry this sequence.
    if (advisory && Stopping() && getppid() == parent_.pid) return 0;
    state_ = State::kFailed;
    throw;
  }
  heartbeat_ = Now() + kSecond / 4;
  return sequence_;
}

void Session::Heartbeat() {
  if (!Running(Committed() || state_ == State::kClosing)) return;
  if (Now() >= heartbeat_) Event("heartbeat");
}

Json Session::Transaction(const char* name, Json args, bool may_decline) {
  try {
    const auto pending =
        Event("transaction",
              Object({{"operation", String(name)}, {"args", std::move(args)}}));
    // A stable report can queue behind one five-second journal write.
    const auto end =
        Now() + (std::string_view(name) == "stable" ? 12 : 7) * kSecond;
    Json reply;
    while (!ReceiveAdmin(channel_, reply)) {
      // A terminal stop may discard a fault reply. Do not spend the
      // bounded usage grace waiting for an RPC that cannot be retried.
      if (std::string_view(name) == "fault" ||
          std::string_view(name) == "stable")
        AssertLive();
      Heartbeat();
      Check(Now() < end, kBad);
      pollfd p{channel_, POLLIN, 0};
      const auto rc = poll(&p, 1, 25);
      Check(rc >= 0 || errno == EINTR, kBad);
    }
    AssertLive();
    Check(Now() < end &&
              w::HasKeys(reply, {"version", "service_id", "generation",
                                 "reply_to", "ok", "result"}) &&
              Integer(reply, "version") == 1 &&
              Text(reply, "service_id") == plan_.service &&
              Integer(reply, "generation") == controller_ &&
              Integer(reply, "reply_to") == pending &&
              Member(reply, "result").IsObject(),
          kBad);
    const auto& result = Member(reply, "result");
    if (!Flag(reply, "ok")) {
      Check(w::HasKeys(result, {"reason"}), kBad);
      const auto why = Text(result, "reason");
      // Stop can withdraw this exact fault before STOPPED is durable and
      // SIGTERM arrives. No more RPCs, but the committed usage can drain.
      if ((std::string_view(name) == "fault" ||
           std::string_view(name) == "stable") &&
          why == "operator_stop") {
        withdrawn_ = true;
        return {};
      }
      Check(may_decline, kBad);
      const std::string_view operation(name);
      Check(
          ((operation == "authorize" || operation == "authorize_after_probe") &&
           (why == "gateway_unavailable" || why == "probe_required" ||
            why == "replacement_preflight_incomplete")) ||
              (operation == "probe" &&
               (why == "replacement_preflight_incomplete" ||
                why == "probe_not_authorized" || why == "recovery_frozen")) ||
              (operation == "ready" && why == "quota_window") ||
              (operation == "stable" &&
               (why == "ledger_unavailable" || why == "stable_unconfirmed")),
          kBad);
      return {};
    }
    return result;
  } catch (...) {
    // An uncertain receipt may already have committed. The Guardian must
    // reconcile it. Never repeat the transaction within this controller.
    state_ = State::kFailed;
    throw;
  }
}

bool Session::Granted() const { return state_ == State::kTicket; }

bool Session::Authorize(const Guard& preflight) {
  Check(state_ == State::kIdle && child_.pidfd.Get() < 0 && preflight, kBad);
  Heartbeat();
  // A generic preflight cannot substitute for an independently authorized
  // CUDA probe, lift quarantine or resolve an uncertain fault transaction.
  const bool probed = fault_ == FaultResult::kProbePassed;
  if (fault_ != FaultResult::kNone && fault_ != FaultResult::kRecorded &&
      !probed)
    return false;
  if (!preflight()) return false;
  VerifyLease();
  const auto proof = Object({{"cleanup_complete", Boolean(true)},
                             {"resources_safe", Boolean(true)},
                             {"identity_valid", Boolean(true)},
                             {"lease_continuous", Boolean(true)},
                             {"device_usable", Boolean(true)}});
  const auto result =
      Transaction(probed ? "authorize_after_probe" : "authorize",
                  Object({{"role", String("model")}, {"proof", proof}}), true);
  if (result.IsNull()) return false;
  state_ = State::kFailed;
  if (!Flag(result, "allowed")) {
    Check(!result.Has("grant") && !Text(result, "reason").empty(), kBad);
    state_ = State::kIdle;
    return false;
  }
  const auto& grant = Member(result, "grant");
  Check(w::HasKeys(result, {"allowed", "role", "grant",
                            "quota_not_before_monotonic_ns"}) &&
            Text(result, "role") == "model" &&
            w::HasKeys(grant, {"ticket", "owner", "phase", "generation",
                               "controller_generation", "ready_at"}) &&
            AccessUuid(Text(grant, "ticket")) &&
            Text(grant, "phase") == "authorized" &&
            Member(grant, "owner").IsNull() &&
            Member(grant, "ready_at").IsNull() &&
            Integer(grant, "controller_generation") == controller_ &&
            Integer(grant, "generation") > generation_ &&
            Text(grant, "ticket") != ticket_,
        kBad);
  ticket_ = Text(grant, "ticket");
  generation_ = Integer(grant, "generation");
  gate_ = Integer(result, "quota_not_before_monotonic_ns");
  state_ = State::kTicket;
  return true;
}

bool Session::Start(const Launch& launch, const Guard& preflight) {
  Check(Granted() && preflight && launch.generation == generation_, kBad);
  AssertLive();
  if (!preflight()) return false;
  VerifyLease();
  CheckArguments(plan_, launch);
  activation_.Bootstrap(launch.policy);
  const auto now = Now();
  const auto sample = Transaction(
      "launch_memory", Object({{"ticket", String(ticket_)},
                               {"generation", Unsigned(generation_)}}));
  Check(w::HasKeys(sample, {"allowed"}), kBad);
  if (!Flag(sample, "allowed") || Now() - now >= kSecond) return false;
  policy_ = launch.policy;
  faults_ = launch.faults;
  probe_ = launch.probe;
  fault_ = FaultResult::kNone;
  health_ = CoreMonitor{};
  capacity_ = launch.capacity;
  migration_ = launch.migration;
  state_ = State::kStarting;
  try {
    auto stream = SpawnBarrier(
        launch, plan_, ticket_, controller_, generation_, lease_, path_,
        [&](ProcessIdentity owner) {
          auto reply = Transaction(
              "spawned", Ticket(ticket_, "owner", OwnerRecord(owner, boot_)));
          Check(w::HasKeys(reply, {"recorded"}) && Flag(reply, "recorded") &&
                    preflight() && !Exited(),
                kBad);
          VerifyLease();
        },
        &child_);
    progress_.Attach(std::move(stream), child_.identity, controller_,
                     generation_, boot_, plan_.service);
    stable_reported_ = false;
  } catch (...) {
    state_ = State::kFailed;
    throw;
  }
  return true;
}

bool Session::Exited() const {
  bool dead = true;
  Check(
      child_.pidfd.Get() >= 0 && ProcessExited(child_.pidfd.Get(), &dead).ok(),
      kBad);
  return dead;
}

void Session::Report(const char* phase, const char* reason, bool available) {
  if (Stopping()) return;
  Event("health", Object({{"phase", String(phase)},
                          {"reason", String(reason)},
                          {"observation", String(available ? "AVAILABLE"
                                                          : "UNKNOWN")}}));
}

bool Session::HandleExit() {
  Check(Exited() && fault_ == FaultResult::kNone, kBad);
  bool done = false;
  int code = 0;
  Check(ReapProcess(child_.pidfd.Get(), &done, &code).ok() && done, kBad);
  const auto owner = child_.identity;
  child_ = {};
  if (Stopping()) return false;
  const auto* versions = std::getenv("Q4T_VERSION_RECOVERY");
  if (versions && std::string_view(versions) == "1" &&
      (code == -SIGSEGV || code == -SIGILL || code == -SIGABRT)) {
    // Report the wait result before the ordinary fault transaction. The
    // Guardian independently checks its own pidfd, generation, prior signals
    // and safety observations. This report never authorizes a switch.
    Event("model_exit", Object({{"model_generation", Unsigned(generation_)},
                                {"pid", Unsigned(owner.pid)},
                                {"start_ticks", Unsigned(owner.start_ticks)},
                                {"signal", Unsigned(-code)}}));
  }
  if (state_ == State::kStarting && code == EX_TEMPFAIL) {
    const auto result =
        Transaction("retired", Ticket(ticket_, "verified", Boolean(true)));
    Check(Flag(result, "recorded"), kBad);
    state_ = State::kIdle;
    policy_.clear();
    migration_ = {};
    Report("WAIT_DEPENDENCY", "startup_memory_insufficient", true);
    return true;
  }
  fault_ = FaultResult::kUnconfirmed;
  Transaction("fault", Object({{"generation", Unsigned(generation_)},
                               {"fingerprint", String(faults_.unknown)},
                               {"unknown", Boolean(true)}}));
  return false;
}

bool Session::StartupReady() {
  Check(state_ == State::kStarting, kBad);
  if (Stopping() || fault_ != FaultResult::kNone) return false;
  progress_.Poll();
  health_.Step(child_.identity, plan_.entry.config.operations);
  if (Health() == CoreStatus::kCudaContext) {
    Event("admission", Object({{"model_generation", Unsigned(generation_)},
                               {"opened", Boolean(false)},
                               {"cuda_context", Boolean(true)}}));
  }
  RecordFault();
  return Health() == CoreStatus::kReady;
}

bool Session::BeginCheck() {
  Heartbeat();
  Check(state_ == State::kStarting && !Exited() && fault_ == FaultResult::kNone, kBad);
  try {
    activation_.Begin(generation_, child_.identity, policy_, capacity_, gate_,
                      migration_);
  } catch (...) {
    // No POST until the next Tick. Startup observations may be incomplete.
    return false;
  }
  state_ = State::kChecking;
  return true;
}

void Session::Commit() {
  const auto proof = activation_.PrivateProof();
  Check(Integer(proof, "model_generation") == generation_ &&
            profiles::Canonical(Member(proof, "model_owner")) ==
                profiles::Canonical(OwnerRecord(child_.identity, boot_)) &&
            !Exited(),
        kBad);
  if (state_ == State::kChecking) {
    auto bind = Transaction(
        "bind", Ticket(ticket_, "binding", Member(proof, "binding")));
    state_ = State::kFailed;
    Check(w::HasKeys(bind, {"stored"}) && Flag(bind, "stored"), kBad);
    state_ = State::kBound;
    const auto receipt = proof.GetString("receipt_sha256");
    if (!receipt.empty()) {
      Check(generation_ >= 2 && AccessHash(receipt), kBad);
      Event("quota_restored",
            Object({{"model_generation", Unsigned(generation_)},
                    {"source_generation", Unsigned(generation_ - 1)},
                    {"boot_id", String(boot_)},
                    {"receipt_sha256", String(receipt)}}));
    }
  }
  Check(state_ == State::kBound && !Exited(), kBad);
  const auto reply =
      Transaction("ready", Ticket(ticket_, "verified", Boolean(true)), true);
  if (reply.IsNull()) return;
  state_ = State::kFailed;
  Check(w::HasKeys(reply, {"recorded"}) && Flag(reply, "recorded"), kBad);
  health_ = CoreMonitor{};
  state_ = State::kServing;
  progress_.Ready(Now());
}

void Session::RecordFault(bool deadline) {
  const bool cuda = Health() == CoreStatus::kCudaContext;
  if ((!deadline && !cuda && Health() != CoreStatus::kPleUnavailable) ||
      fault_ != FaultResult::kNone || Stopping())
    return;
  const auto original = state_;
  // Spend the report before sending. A lost reply is never a reason to
  // retry a write or to permit another generation.
  fault_ = FaultResult::kUnconfirmed;
  try {
    const auto result = Transaction(
        "fault",
        Object({{"generation", Unsigned(generation_)},
                {"fingerprint", String(deadline ? faults_.deadline
                                               : cuda ? faults_.cuda
                                                      : faults_.ple)},
                {"unknown", Boolean(false)}}));
    if (withdrawn_) return;
    if (w::HasKeys(result, {"allowed", "reason"}) && !Flag(result, "allowed") &&
        Text(result, "reason") == "quarantined") {
      // The v28 ledger also protects a full history without appending.
      fault_ = FaultResult::kQuarantined;
      return;
    }
    Check(w::HasKeys(result, {"recorded", "quarantine"}) &&
              Flag(result, "recorded"),
          kBad);
    if (!Member(result, "quarantine").IsNull()) {
      const auto reason = Text(result, "quarantine");
      Check(
          reason == "repeated_model_fault" || reason == "unknown_exit_repeated",
          kBad);
      fault_ = FaultResult::kQuarantined;
    } else {
      fault_ = cuda || deadline ? FaultResult::kRequiresProbe
                                : FaultResult::kRecorded;
    }
  } catch (...) {
    // During a terminal stop the Guardian can withdraw the channel while
    // the journal still commits. Keep usage drainable without another RPC.
    if (!Stopping() || getppid() != parent_.pid) {
      state_ = State::kFailed;
      throw;
    }
    state_ = original;
  }
}

void Session::RecordStable() {
  if (stable_reported_ || !Ready() || !progress_.Stable(Now())) return;
  // A stable report is itself a durable operation. A missing reply cannot
  // be retried or used to reset any restart budget.
  stable_reported_ = true;
  try {
    const auto result = Transaction(
        "stable", Ticket(ticket_, "successful_request", Boolean(true)), true);
    // Only a matched negative receipt can decline this advisory operation.
    // Keep the one-shot latch set, even if the journal outcome is unknown.
    if (result.IsNull()) return;
    Check(w::HasKeys(result, {"incident_closed", "budgets_preserved"}) &&
              Flag(result, "incident_closed") && Flag(result, "budgets_preserved"),
          kBad);
  } catch (...) {
    if (!Stopping()) throw;
    state_ = State::kServing;
  }
}

void Session::Tick() {
  Heartbeat();
  Check(state_ == State::kChecking || state_ == State::kBound ||
            state_ == State::kServing,
        kBad);
  if (Committed() && Stopping()) return;
  progress_.Poll();
  activation_.Step();
  if (activation_.Failed()) state_ = State::kFailed;
  if (!Running(Committed())) return;
  if (!Committed()) {
    if (activation_.Ready()) Commit();
    return;
  }
  const bool admitted = health_.Open();
  health_.Step(child_.identity, plan_.entry.config.operations);
  const bool cuda =
      Health() == CoreStatus::kCudaContext && fault_ == FaultResult::kNone;
  // A native core fault takes precedence over an execution observation.
  const bool deadline = fault_ == FaultResult::kNone && !cuda &&
                        Health() != CoreStatus::kPleUnavailable &&
                        progress_.Overdue(Now());
  if (admitted != health_.Open() || cuda || deadline) {
    auto update = Object({{"model_generation", Unsigned(generation_)},
                          {"opened", Boolean(health_.Open() && !deadline)}});
    if (cuda) update.object.emplace_back("cuda_context", Boolean(true));
    if (deadline)
      update.object.emplace_back("execution_deadline", Boolean(true));
    Event("admission", std::move(update));
  }
  RecordFault(deadline);
  if (fault_ == FaultResult::kNone) RecordStable();
}

bool Session::Ready() const {
  return state_ == State::kServing && fault_ == FaultResult::kNone &&
         health_.Open() && !Stopping() &&
         getppid() == parent_.pid && activation_.Ready();
}

void Session::CloseAdmission() {
  Check(state_ == State::kServing, kBad);
  health_.Cancel();
  state_ = State::kClosing;
  if (!Stopping())
    Event("admission", Object({{"model_generation", Unsigned(generation_)},
                               {"opened", Boolean(false)}}));
}

bool Session::Drain(uint64_t deadline) {
  Check(state_ == State::kClosing, kBad);
  bool sealed = false;
  if (activation_.Freeze()) {
    while (Now() < deadline) {
      if (!Stopping()) Heartbeat();
      activation_.Step();
      if (activation_.Sealed()) {
        sealed = true;
        break;
      }
      usleep(10000);
    }
  }
  while (!activation_.Detach()) {
    Check(Now() < deadline, kBad);
    usleep(10000);
  }
  state_ = sealed ? State::kDrained : State::kFailed;
  return sealed;
}

void Session::Retire() {
  // No traffic or usage handoff exists before the private activation check.
  const bool startup_fault =
      state_ == State::kStarting && (fault_ == FaultResult::kRecorded ||
                                     fault_ == FaultResult::kRequiresProbe);
  Check((state_ == State::kDrained || startup_fault) &&
            child_.pidfd.Get() >= 0, kBad);
  AssertLive();
  const auto end = Now() + 30 * kSecond;
  SignalProcess(child_.pidfd.Get(), SIGTERM);
  bool done = false;
  int status = -1;
  while (!done) {
    Heartbeat();
    Check(Now() < end && ReapProcess(child_.pidfd.Get(), &done, &status).ok(),
          kBad);
    if (!done) usleep(10000);
  }
  child_ = {};
  const auto result =
      Transaction("retired", Ticket(ticket_, "verified", Boolean(true)));
  state_ = State::kFailed;
  Check(w::HasKeys(result, {"recorded"}) && Flag(result, "recorded"), kBad);
  policy_.clear();
  migration_ = {};
  state_ = State::kIdle;
}
}  // namespace q4t::service::native::managed
