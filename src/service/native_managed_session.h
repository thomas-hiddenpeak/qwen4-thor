// One controller, one outstanding Guardian transaction, one active model.
// The caller owns the qualified launch plan, device and resource preflight,
// fault handling and operator stop signal. No public CLI dispatch.
#pragma once

#include <functional>

#include "native_generation.h"
#include "native_managed_health.h"
#include "native_managed_model.h"
#include "native_managed_progress.h"

namespace q4t::service::native::managed {
bool PinnedProbe(const ProbeImage& probe, int fd);
bool PositiveProbe(int fd);
struct Launch {
  FaultKeys faults;
  ProbeImage probe;
  uint64_t generation = 0;
  std::vector<std::string> args;
  std::string policy, capacity;
  managed_limits::Migration migration;
};

void CheckArguments(const gateway::Plan& plan, const Launch& launch);

// A recorded fault does not confer a grant. The journal owns cooldown,
// duplicate protection and persistent quarantine.
enum class FaultResult {
  kNone,
  kRecorded,
  kRequiresProbe,
  kProbePermitted,
  kProbeVerified,
  kProbePassed,
  kProbeFailed,
  kQuarantined,
  kUnconfirmed
};

class Session {
 public:
  using Guard = std::function<bool()>;
  Session(const gateway::Plan& plan, Guard stopping);
  ~Session();
  Session(const Session&) = delete;
  Session& operator=(const Session&) = delete;

  // Supply current device, resource and deployment checks. A denied
  // authorization consumes no grant. Once granted, a deferred memory check
  // retains that same ticket. Never retry an ambiguous transaction.
  bool Authorize(const Guard& preflight);
  // One attempt for a retired CUDA fault only. Success enables another
  // authorization request, never a model launch or a cooldown override.
  bool Probe(const Guard& preflight);
  bool NeedsProbeCheck() const {
    return fault_ == FaultResult::kRequiresProbe ||
           fault_ == FaultResult::kProbePermitted ||
           fault_ == FaultResult::kProbeVerified;
  }
  bool Granted() const;
  bool Uses(const gateway::Plan& plan) const { return &plan == &plan_; }
  uint64_t Generation() const { return generation_; }
  const std::string& Capacity() const { return capacity_; }
  bool Start(const Launch& launch, const Guard& preflight);
  ProcessIdentity Owner() const { return child_.identity; }
  // The controller polls startup health before its private self-check.
  // Confirmed failures use the same fingerprint and probe gate as serving.
  bool StartupReady();
  bool BeginCheck();
  void Tick();
  // A committed generation still needs CloseAdmission and Drain when a
  // stop makes it ineligible to serve, including the first ready tick.
  bool Committed() const { return state_ == State::kServing; }
  bool Ready() const;
  bool Observed() const { return progress_.Available(Now()); }
  CoreStatus Health() const { return health_.Status(); }
  FaultResult Fault() const { return fault_; }
  bool Checked() const { return activation_.Checked(); }
  generation::Receipt Result() const { return activation_.CheckResult(); }
  bool Exited() const;
  // A positive startup EX_TEMPFAIL may return to preflight in this same
  // controller. Other unexpected exits charge the persistent fault budget
  // and leave cleanup to the Guardian. Never manufacture a usage seal.
  bool HandleExit();
  void Report(const char* phase, const char* reason, bool available);
  void CloseAdmission();
  // During a durable stop the Guardian owns retirement. A planned
  // replacement must explicitly retire before authorizing another child.
  bool Drain(uint64_t deadline);
  void Retire();
  void Heartbeat();

 private:
#ifdef Q4T_MANAGED_PREFLIGHT_FIXTURE
  friend struct RetiredProbeFixture;
  friend struct StabilityFixture;
#endif
  friend class DeviceReader;
  friend class GuardedLaunch;
  friend class LaunchAttempt;
  bool AdvanceProbe(const Guard& preflight, const Guard& checkpoint);
  bool Quarantine(const char* reason);
  enum class State {
    kIdle,
    kTicket,
    kStarting,
    kChecking,
    kBound,
    kServing,
    kClosing,
    kDrained,
    kFailed
  };
  bool Stopping() const { return withdrawn_ || stopping_(); }
  bool Running(bool allow_drain) const;
  void AssertLive() const { Running(false); }
  uint64_t Event(const char* name, Json value = {});
  Json Transaction(const char* name, Json fields, bool may_decline = false);
  void Commit();
  void RecordFault(bool deadline = false);
  void RecordStable();
  void VerifyLease() const;
  const gateway::Plan& plan_;
  generation::Activation activation_;
  CoreMonitor health_;
  Progress progress_;
  bool stable_reported_ = false;
  FaultKeys faults_;
  ProbeImage probe_;
  OwnedFd probe_image_;
  FaultResult fault_ = FaultResult::kNone;
  bool withdrawn_ = false;
  Guard stopping_;
  ProcessIdentity parent_;
  int channel_ = -1, lease_ = -1;
  std::string path_, boot_, ticket_, policy_, capacity_;
  uint64_t controller_ = 0, generation_ = 0, sequence_ = 0, gate_ = 0;
  uint64_t heartbeat_ = 0;
  managed_limits::Migration migration_;
  State state_ = State::kIdle;
  ChildProcess child_;
};

// Private, same-image child. There is no model path or ticket on its argv.
int ExecModel(int argc, char** argv);
OwnedFd SpawnBarrier(const Launch& request, const gateway::Plan& plan,
                  const std::string& ticket, uint64_t controller,
                  uint64_t generation, int lease, const std::string& path,
                  const std::function<void(ProcessIdentity)>& register_owner,
                  ChildProcess* child);
}  // namespace q4t::service::native::managed
