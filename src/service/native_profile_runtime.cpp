#include "native_profile_runtime.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstring>
#include <stdexcept>

#include "native_access.h"
#include "native_managed_limits.h"
#include "native_managed_usage.h"

namespace q4t::service::native::profiles {
namespace {
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1'000'000'000;
constexpr auto kFault = "profile_state_unavailable";
constexpr auto kPending = "profile_commit_wait";

std::string Id() {
  uint8_t data[16];
  Check(getrandom(data, sizeof(data), GRND_NONBLOCK) == sizeof(data), kFault);
  data[6] = (data[6] & 15) | 0x40;
  data[8] = (data[8] & 63) | 0x80;
  constexpr char hex[] = "0123456789abcdef";
  std::string id;
  for (int i = 0; i < 16; ++i) {
    if (i == 4 || i == 6 || i == 8 || i == 10) id += '-';
    id += hex[data[i] >> 4];
    id += hex[data[i] & 15];
  }
  return id;
}

OwnedFd Claim(const std::string& service, const std::string& domain) {
  // Same address as the installed journal helper. Both processes keep
  // this description until the child has actually left the kernel.
  OwnedFd fd(socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0));
  const auto name = "q4t-" + domain + "-io-" +
                    std::to_string(geteuid()) + "-" + service;
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  Check(fd.Get() >= 0 && name.size() < sizeof(address.sun_path), kFault);
  std::memcpy(address.sun_path + 1, name.data(), name.size());
  if (bind(fd.Get(), reinterpret_cast<sockaddr*>(&address),
           offsetof(sockaddr_un, sun_path) + 1 + name.size()) != 0) {
    Check(errno == EADDRINUSE, kFault);
    return {};
  }
  return fd;
}

// A private fork in the single-threaded owner avoids a public writer command.
// No inherited model sockets, journal grants, GPU leases or stdio survive.
using Handle = Json (*)(const Binding&, const Json&);
int Worker(const Binding& binding, int fd, int claim, pid_t owner,
           Handle handle) {
  if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != owner ||
      prctl(PR_SET_DUMPABLE, 0) || prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
    return 1;
  std::array<unsigned, 3> keep{unsigned(fd), unsigned(claim),
                               unsigned(binding.pinned_root)};
  std::sort(keep.begin(), keep.end());
  unsigned first = 0;
  for (auto next : keep) {
    if (first < next && close_range(first, next - 1, 0)) return 1;
    first = next + 1;
  }
  if (close_range(first, ~0u, 0)) return 1;
  uint64_t previous = 0;
  for (;;) {
    const auto request = Receive(fd, -1);
    const auto sequence = Integer(request, "sequence");
    Check(sequence > previous && getppid() == owner, kFault);
    previous = sequence;
    Json result;
    try {
      result = handle(binding, request);
    } catch (const std::exception&) {
      // The parent must retry the same transaction after an uncertain write.
      // An invalid or busy journal never causes a competing helper launch.
    }
    if (handle == managed_access::Load) {
      managed_access::SendSnapshot(fd, sequence, result);
      continue;
    }
    Send(fd, Object({{"sequence", Unsigned(sequence)},
                     {"policy", std::move(result)}}));
  }
}

bool Fresh(Sample sample, uint64_t now) {
  return sample.total && sample.total <= INT64_MAX &&
         sample.available <= sample.total && sample.ns <= now &&
         now - sample.ns <= 2 * kSecond;
}
}  // namespace

Runtime::Runtime(Binding binding, std::string boot)
    : Runtime(std::move(binding), std::move(boot), IoDomain::kProfiles) {}
Runtime::Runtime(Binding binding, std::string boot, IoDomain domain)
    : domain_(domain),
      binding_(std::move(binding)),
      boot_(std::move(boot)),
      root_(fcntl(binding_.pinned_root, F_DUPFD_CLOEXEC, 3)) {
  Check(
      root_.Get() >= 0 && AccessUuid(binding_.service_id) && AccessUuid(boot_),
      kFault);
  binding_.pinned_root = root_.Get();
}
Runtime::~Runtime() { Close(); }

void Runtime::Start() {
  while (count_ && now_ - starts_[0] >= 60 * kSecond) {
    for (size_t i = 1; i < count_; ++i) starts_[i - 1] = starts_[i];
    --count_;
  }
  if (count_ == starts_.size()) {
    reason_ = "reader_budget";
    retry_ = starts_[0] + 60 * kSecond;
    return;
  }
  struct sigaction action {};
  Check(sigaction(SIGCHLD, nullptr, &action) == 0 &&
            action.sa_handler == SIG_DFL && !(action.sa_flags & SA_NOCLDWAIT),
        kFault);
  const char* name = "profiles";
  Handle handle = Execute;
  if (domain_ == IoDomain::kUsage) {
    name = "usage";
    handle = [](const Binding& b, const Json& request) {
      return managed_usage::Execute(b, request, Now());
    };
  } else if (domain_ == IoDomain::kLimits) {
    name = "limits";
    handle = managed_limits::Load;
  } else if (domain_ == IoDomain::kAccess) {
    name = "access";
    handle = managed_access::Load;
  }
  auto claim = Claim(binding_.service_id, name);
  if (claim.Get() < 0) {
    reason_ = "profile_reader_busy";
    retry_ = now_ + kSecond;
    return;
  }
  int pair[2];
  Check(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
        kFault);
  OwnedFd parent(pair[0]), worker(pair[1]);
  const pid_t owner = getpid();
  const pid_t pid = fork();
  if (pid == 0) {
    try {
      _exit(Worker(binding_, worker.Get(), claim.Get(), owner, handle));
    } catch (...) {
      _exit(1);
    }
  }
  Check(pid > 0, kFault);
  child_ = pid;
  starts_[count_++] = now_;
  channel_ = std::move(parent);
  claim_ = std::move(claim);
  reason_ = "profile_state_wait";
}

// This controller alone waits for its direct child. It cannot recycle before
// waitpid, including between WNOHANG and a kill. Never release on ECHILD.
bool Runtime::Reap() {
  if (child_ < 0) return true;
  int status = 0;
  const auto p = waitpid(child_, &status, WNOHANG);
  if (p == child_) {
    child_ = -1;
    channel_.Reset();
    claim_.Reset();
    stopping_ = false;
    Drop();
    retry_ = now_ + kSecond;
    return true;
  }
  if (p < 0 && errno != EINTR) {
    Drop();
    stopping_ = true;
    reason_ = "reader_reap_pending";
  }
  return false;
}
void Runtime::Drop() {
  access_frame_ = {};
  waiting_ = false;
  resumed_ = false;
  resuming_ = false;
  state_ = {};
}
void Runtime::Stop() {
  Drop();
  channel_.Reset();
  if (child_ < 0 || stopping_) return;
  if (kill(child_, SIGKILL) == 0 || errno == ESRCH) stopping_ = true;
}

void Runtime::Queue(Json candidate, std::string id, bool resume) {
  CheckTransition(state_, candidate);
  transaction_ = Object({{"op", String("commit")},
                         {"request_id", String(id)},
                         {"expected_revision", Member(state_, "revision")},
                         {"candidate", std::move(candidate)}});
  resuming_ = resume;
  reason_ = resume ? "profile_resume_wait" : kPending;
}

void Runtime::Poll() {
  if (waiting_) {
    if (now_ >= deadline_) {
      reason_ = "reader_timeout";
      Stop();
      return;
    }
    pollfd endpoint{channel_.Get(), POLLIN, 0};
    const int available = poll(&endpoint, 1, 0);
    if (available == 0 || (available < 0 && errno == EINTR)) return;
    Check(available == 1 && endpoint.revents == POLLIN, kFault);
    Json reply;
    if (domain_ == IoDomain::kAccess) {
      if (!access_frame_.Poll(channel_.Get(), sequence_, reply)) return;
    } else {
      reply = Receive(channel_.Get(), 0);
    }
    Check(w::HasKeys(reply, {"sequence", "policy"}) &&
              Integer(reply, "sequence") == sequence_,
          kFault);
    waiting_ = false;
    const auto& policy = Member(reply, "policy");
    if (policy.IsNull()) {
      // Retain the exact transaction, but a failed write breaks clock
      // continuity even if the same worker later acknowledges the retry.
      Drop();
      retry_ = now_ + kSecond;
      reason_ = kFault;
      return;
    }
    if (domain_ == IoDomain::kAccess) {
      state_ = policy;
      resumed_ = true;
      reason_ = "";
      return;
    }
    if (domain_ == IoDomain::kLimits) {
      Check(w::HasKeys(policy, {"policy", "receipts"}) &&
                Member(policy, "receipts").IsArray() &&
                Member(policy, "receipts").array.size() <= 128,
            kFault);
      managed_limits::Parse(Member(policy, "policy"));
      state_ = policy;
      resumed_ = true;
      reason_ = "";
      return;
    }
    if (domain_ == IoDomain::kUsage) {
      // Keep the exact command until a matching durable reply. Replaying
      // it after worker loss cannot advance to another generation.
      managed_usage::CheckResult(transaction_, policy);
      state_ = policy;
      resumed_ = true;
      reason_ = "";
      return;
    }
    CheckBindings(policy, binding_.profiles);
    if (!transaction_.IsNull())
      Check(Canonical(Member(transaction_, "candidate")) == Canonical(policy),
            "profile commit does not match");
    state_ = policy;
    transaction_ = {};
    if (resuming_) {
      resumed_ = true;
      resume_sequence_ = sequence_;
    }
    resuming_ = false;
    if (!resumed_) {
      // Even an exact replay of another worker's resume cannot earn
      // elapsed time. Persist a fresh resume under the current worker.
      Queue(Resume(state_, {boot_, now_}), Id(), true);
    } else {
      reason_ = "";
      return;
    }
  }
  if (resumed_ && (transaction_.IsNull() || domain_ == IoDomain::kUsage))
    return;
  if (now_ < retry_) return;
  Check(sequence_ < INT64_MAX, kFault);
  auto request =
      transaction_.IsNull() ? Object({{"op", String("load")}}) : transaction_;
  request.object.emplace_back("sequence", Unsigned(++sequence_));
  Send(channel_.Get(), request);
  waiting_ = true;
  deadline_ = now_ + 2 * kSecond;
}

void Runtime::Step(uint64_t now, bool allow_start) noexcept {
  try {
    Check(now >= now_ && now <= INT64_MAX, kFault);
    now_ = now;
    if (child_ >= 0 && Reap() && !parked_ && !closed_) reason_ = "reader_exit";
    if (closed_ || parked_ || stopping_) return;
    if (child_ < 0) {
      if (!allow_start || now_ < retry_) return;
      Start();
    }
    if (child_ >= 0) Poll();
  } catch (...) {
    reason_ = kFault;
    retry_ = now_ + kSecond;
    Stop();
  }
}

const Json* Runtime::Ready() const {
  return !closed_ && !parked_ && resumed_ && !waiting_ && !stopping_ &&
                 child_ > 0 &&
                 (transaction_.IsNull() || domain_ == IoDomain::kUsage) &&
                 !*reason_
             ? &state_
             : nullptr;
}

bool Runtime::PrepareSwitch(const std::string& target,
                            const std::string& reason, uint64_t generation) {
  if (!Ready()) return false;
  try {
    const auto id = Id();
    Queue(Prepare(state_, {boot_, now_}, target, reason, id, generation), id,
          false);
    return true;
  } catch (const std::exception&) {
    return false;
  }
}

bool Runtime::Confirm(uint64_t generation, const std::string& observed) {
  if (!Ready() || Member(state_, "pending").IsNull()) return false;
  try {
    Queue(Finish(state_, {boot_, now_}, generation, observed), Id(), false);
    return true;
  } catch (const std::exception&) {
    return false;
  }
}

bool Runtime::Park() {
  choice_.clear();
  prepared_ = {};
  reap_observed_ = false;
  reaped_at_.reset();
  parked_ = true;
  reason_ = "profile_worker_reap";
  Stop();
  return Reap();
}
void Runtime::Unpark() {
  if (!parked_ || closed_ || child_ >= 0) return;
  parked_ = false;
  choice_.clear();
  prepared_ = {};
  reap_observed_ = false;
  reaped_at_.reset();
  transaction_ = {};
  retry_ = 0;
  reason_ = "profile_state_wait";
}
bool Runtime::Close() {
  closed_ = true;
  choice_.clear();
  return Park();
}

// Persist any downgrade before giving up the writer. The second observation
// must be newer than the actual reap, not just the signal requesting it.
Decision Runtime::Preflight(uint64_t now, Sample sample, Floors floors,
                            bool memory_fault, uint64_t generation,
                            Json* selected_policy) {
  if (selected_policy) *selected_policy = {};
  if (closed_ || now < now_ || now > INT64_MAX || generation > INT64_MAX)
    return {false, {}, kFault};
  try {
    Step(now);
    if (choice_.empty()) {
      if (parked_) {
        if (Reap()) Unpark();
        return {false, {}, reason_};
      }
      if (!Ready()) return {false, {}, reason_};
      const auto last =
          std::max(generation, Integer(state_, "completed_generation"));
      const auto& pending = Member(state_, "pending");
      if (memory_fault && Text(state_, "selected") == "primary" &&
          pending.IsNull()) {
        PrepareSwitch("light", "confirmed_memory_fault", last);
        return {false, {}, "profile_memory_fault_switch_wait"};
      }
      if (!Fresh(sample, now)) return {false, {}, "memory_unknown"};
      const auto plan =
          Cold(state_, binding_.profiles, sample, floors, memory_fault);
      if (!plan.ready) {
        if (!plan.target.empty()) PrepareSwitch(plan.target, plan.reason, last);
        return plan;
      }
      prepared_ = state_;
      choice_ = plan.target;
      memory_fault_ = memory_fault;
      source_generation_ = generation;
      parked_ = true;
      reason_ = "profile_worker_reap";
      Stop();
    }
    if (!reap_observed_) {
      // This tick's time predates waitpid. A concurrent memory observation
      // between that time and the actual reap is still too early.
      reap_observed_ = Reap();
      return {false, {}, "profile_worker_reap"};
    }
    if (!reaped_at_) reaped_at_ = now;
    if (generation != source_generation_ || memory_fault != memory_fault_) {
      Unpark();
      return {false, {}, "profile_evidence_changed"};
    }
    if (!Fresh(sample, now) || sample.ns <= *reaped_at_)
      return {false, {}, "memory_unknown"};
    const auto plan =
        Cold(prepared_, binding_.profiles, sample, floors, memory_fault);
    if (!plan.ready || plan.target != choice_) {
      Unpark();
      return {false, {}, "memory_headroom"};
    }
    if (selected_policy) *selected_policy = prepared_;
    return plan;
  } catch (const std::exception&) {
    Park();
    return {false, {}, kFault};
  }
}
}  // namespace q4t::service::native::profiles
