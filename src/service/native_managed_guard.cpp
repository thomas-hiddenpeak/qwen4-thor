#include "native_managed_guard.h"

#include <arpa/inet.h>
#include <fcntl.h>

#include <array>
#include <cerrno>
#include <signal.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

namespace q4t::service::native::managed {
namespace {
constexpr auto kAuthority = "launch_authority_unavailable";
constexpr auto kInvalid = "invalid managed launch guard";
constexpr uint64_t kSecond = 1'000'000'000;
constexpr uint64_t kTimeout = 1'500'000'000;

bool Available(int port) {
  if (port < 1 || port > 65535) return false;
  OwnedFd fd(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0));
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = htons(port);
  int reuse = 1;
  return fd.Get() >= 0 &&
         !setsockopt(fd.Get(), SOL_SOCKET, SO_REUSEADDR, &reuse,
                     sizeof(reuse)) &&
         !bind(fd.Get(), reinterpret_cast<sockaddr*>(&address),
               sizeof(address));
}
}  // namespace

bool ProcessClear(const std::string& base) {
  std::array<char, 4096> bytes;
  const auto n = readlink((base + "/exe").c_str(), bytes.data(), bytes.size());
  if (n < 0) {
    if (errno == ENOENT || errno == ESRCH || errno == EACCES) return true;
    return false;
  }
  if (n == ssize_t(bytes.size())) return false;
  std::string_view exe(bytes.data(), n);
  exe.remove_prefix(exe.rfind('/') + 1);
  if (!exe.starts_with("q4t") && exe != "nsys") return true;
  if (exe.starts_with("q4t") && exe.contains("test")) return false;
  // Save the tool kind before reusing the executable-name buffer.
  const bool profiler = exe == "nsys";
  OwnedFd file(open((base + "/cmdline").c_str(), O_CLOEXEC | O_RDONLY));
  if (file.Get() < 0) {
    if (errno == ENOENT || errno == ESRCH) return true;
    return false;
  }
  const auto length = read(file.Get(), bytes.data(), bytes.size());
  if (length <= 0 || length == ssize_t(bytes.size())) return false;
  auto args = std::string_view(bytes.data(), length);
  for (int i = 0; !args.empty(); ++i) {
    const auto delimiter = args.find('\0');
    if (delimiter == args.npos) return false;
    const auto arg = args.substr(0, delimiter);
    if (profiler ? (i && i <= 2 && (arg == "launch" || arg == "profile"))
                 : arg == "serve")
      return false;
    args.remove_prefix(delimiter + 1);
  }
  return true;
}

GuardedLaunch::GuardedLaunch(Session& session, PublishedInputs& inputs,
                             const std::optional<Json>& binding,
                             profiles::Floors floors, bool memory_fault,
                             Guard authority, LaunchAttempt::Reader read)
    : session_(session),
      device_(session),
      attempt_(inputs, session.Generation(), floors, memory_fault,
               std::move(read)),
      authority_(std::move(authority)) {
  Check(authority_ && session.Uses(inputs.Plan()) &&
            session.state_ == Session::State::kIdle &&
            session.child_.pidfd.Get() < 0,
        kInvalid);
  if (binding) {
    domain_ = resources::Validate(*binding);
    const auto& publication = profiles::Member(*binding, "publication");
    const auto& record = profiles::Member(publication, "record");
    Check(Text(publication, "service_id") == inputs.Plan().service &&
              Text(record, "boot_id") == session.boot_,
          kInvalid);
    admission_ = resources::PinAdmission(*binding);
    resources_.emplace(Text(*binding, "directory"), inputs.Plan().service,
                       domain_->binding_sha256);
  }
}

GuardedLaunch::~GuardedLaunch() {
  try {
    Close();
  } catch (...) {
    // The enclosing controller is already leaving. Never retry a write.
  }
}

bool GuardedLaunch::Allowed() const {
  return !closed_ && authority_() && !session_.Stopping() &&
         CheckInheritedLease(session_.lease_, session_.path_).ok() &&
         RecoveryClear(session_.path_);
}

bool GuardedLaunch::ResourcesReady() const {
  if (!resources_) return true;
  const auto* row = resources_->Snapshot();
  if (!row || resources_->Busy() ||
      Integer(*row, "sampled_monotonic_ns") <= barrier_)
    return false;
  const auto& usage = profiles::Member(*row, "memcg");
  const auto tasks = Integer(usage, "pids.current");
  return Integer(*row, "high_bytes") == domain_->high_bytes &&
         Integer(*row, "max_bytes") == domain_->max_bytes &&
         Integer(usage, "memory.current") < domain_->high_bytes &&
         !Integer(usage, "memory.swap.current") && tasks &&
         tasks < domain_->max_tasks && admission_ && admission_() &&
         resources_->Snapshot() == row;
}

bool GuardedLaunch::Live() {
  const auto& config = session_.plan_.entry.config;
  if (!Allowed()) {
    reason_ = kAuthority;
  } else if (device_.observer_.identity.pid > 0) {
    reason_ = "query_pending";
  } else if (device_.visibility_ == kBusy) {
    reason_ = "device_busy";
  } else if (device_.visibility_ != kIdle || Now() >= device_.expires_) {
    reason_ = "nvml_unavailable";
  } else if (!Available(config.backend) || !Available(config.operations)) {
    // No reservation across exec. The backend still owns the final bind.
    reason_ = "listener_unavailable";
  } else if (!ResourcesReady()) {
    reason_ = "resource_observation_unavailable";
  } else if (Now() < device_.expires_) {
    reason_ = "launch_preflight";
    return true;
  } else {
    reason_ = "nvml_unavailable";
  }
  return false;
}

bool DeviceReader::Collect(bool cancel) {
  if (observer_.identity.pid <= 0) return true;
  const int fd = observer_.pidfd.Get();
  if (fd < 0) {
    // SpawnProcess already killed this direct child if pinning failed.
    // Never start a second worker until its actual exit is confirmed.
    if (waitpid(observer_.identity.pid, nullptr, WNOHANG) !=
        observer_.identity.pid)
      return false;
    observer_ = ChildProcess{};
    return true;
  }
  bool done = false;
  int code = -1;
  const bool known = ReapProcess(fd, &done, &code).ok();
  const auto now = Now();
  if (cancel || !known || now - started_ >= kTimeout) discard_ = true;
  if (!known || !done) {
    if (discard_) SignalProcess(fd, SIGKILL);
    return false;
  }
  observer_ = ChildProcess{};
  retry_ = now + 3 * kSecond;
  // A delayed positive device fault remains a fault. A delayed success
  // cannot establish that a device is still empty.
  if (code == kDeviceFault) {
    visibility_ = kDeviceFault;
  } else if (!discard_ && (code == kIdle || code == kBusy)) {
    visibility_ = static_cast<Observation>(code);
    expires_ = started_ + 2 * kSecond;
    if (code == kIdle) retry_ = expires_;
  }
  return true;
}

void DeviceReader::Observe(bool start) {
  if (observer_.identity.pid > 0) {
    Collect(!start);
    return;
  }
  if (!start || visibility_ == kDeviceFault || Now() < retry_) return;
  expires_ = 0;
  visibility_ = kUnknown;
  started_ = Now();
  retry_ = started_ + 3 * kSecond;
  discard_ = false;
  const auto lease = session_.lease_;
  if (!SpawnProcess({"/proc/self/exe", "--native-observe"},
                    {"Q4T_LEASE_FD=" + std::to_string(lease),
                     "Q4T_LEASE_PATH=" + session_.path_},
                    {lease}, &observer_)
           .ok())
    discard_ = true;
}

std::optional<Observation> DeviceReader::Poll() {
  // A stuck reader is still the only reader. Publish observation loss once,
  // keep polling for actual exit, and preserve a delayed fatal result.
  const auto now = Now();
  if (observer_.identity.pid <= 0) {
    if (now < retry_ || visibility_ == kDeviceFault) return {};
    reported_ = false;
    Observe(true);
    if (observer_.identity.pid > 0) return {};
  } else if (!Collect(false)) {
    if (reported_ || now - started_ < kTimeout) return {};
    reported_ = true;
    return kUnknown;
  }
  retry_ = Now() + (visibility_ == kUnknown ? 30 : 10) * kSecond;
  Protect();
  return visibility_;
}

void DeviceReader::Protect() {
  if (visibility_ != kDeviceFault || protected_ || session_.Stopping()) return;
  protected_ = true;
  session_.Quarantine("device_failure");
}

bool DeviceReader::Close() {
  const bool done = Collect(true);
  // The helper may have completed with a positive fault after the last poll.
  // Closing is a decision boundary too. A late success never grants access.
  Protect();
  return done;
}

bool GuardedLaunch::Step(const managed_limits::Migration& migration,
                         const Guard& probe) {
  Check(!closed_ && (session_.state_ == Session::State::kIdle ||
                     session_.state_ == Session::State::kTicket),
        kInvalid);
  session_.Heartbeat();
  const auto fault = session_.Fault();
  const bool eligible = fault == FaultResult::kNone ||
                        fault == FaultResult::kRecorded ||
                        fault == FaultResult::kProbePassed ||
                        (session_.NeedsProbeCheck() && probe);
  const bool start = eligible && Allowed();
  device_.Observe(start);
  if (device_.visibility_ == kDeviceFault) {
    reason_ = "device_failure";
    Close();
    return false;
  }
  if (resources_) {
    const auto* sample = resources_->Snapshot();
    resources_->Step(
        start &&
        (!sample || Integer(*sample, "sampled_monotonic_ns") <= barrier_));
  }
  if (!start) {
    device_.expires_ = 0;
    reason_ = kAuthority;
  }
  bool withdrawn = false;
  auto live = [&] {
    if (!start || withdrawn) return false;
    if (Live()) return true;
    if (reason_ == kAuthority) withdrawn = true;
    return false;
  };
  Guard recover;
  if (probe) {
    recover = [&] {
      if (!probe()) withdrawn = true;
      return live();
    };
  }
  const auto checkpoint = [&] {
    if (withdrawn || !probe || !probe() || !Allowed()) return false;
    // Neither the permit round trip nor the CUDA program fits inside an
    // observation's validity guarantee. Refresh both before continuing.
    barrier_ = Now();
    device_.expires_ = device_.retry_ = 0;
    reason_ = "refresh_probe_observations";
    return true;
  };
  if (!attempt_.Step(session_, live, migration, recover, checkpoint))
    return false;
  closed_ = true;
  reason_ = "launched";
  return true;
}

bool GuardedLaunch::Close() {
  closed_ = true;
  const bool collected = device_.Close();
  const bool resources = !resources_ || resources_->Close();
  return attempt_.Close() && collected && resources;
}
}  // namespace q4t::service::native::managed
