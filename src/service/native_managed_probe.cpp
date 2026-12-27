#include "native_managed_session.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>

#include <array>
#include <cerrno>

#include "native_selection.h"

namespace q4t::service::native::managed {
namespace {
using w::Boolean;
using w::Object;
using w::String;
constexpr auto kBad = "unconfirmed managed CUDA probe";
constexpr uint64_t kSecond = 1'000'000'000;
enum class Outcome { kPassed, kFailed, kDevice, kCleanup };

bool Empty() {
  bool empty = false;
  return NoChildren(&empty).ok() && empty;
}

bool Pinned(const ProbeImage& probe, int fd) {
  struct stat opened {
  }, named{};
  if (fd < 3 || fstat(fd, &opened) || lstat(probe.path.c_str(), &named) ||
      opened.st_dev != named.st_dev || opened.st_ino != named.st_ino ||
      !S_ISREG(opened.st_mode) || !(opened.st_mode & 0111) ||
      (opened.st_mode & 0022) || opened.st_size <= 0 ||
      opened.st_size > 512 * 1024 * 1024)
    return false;
  try {
    return Hash("/proc/self/fd/" + std::to_string(fd)) == probe.sha256;
  } catch (const std::exception&) {
    return false;
  }
}

Outcome Receipt(int fd, bool timely_success) {
  // The probe writes one small document. Require EOF from every writer,
  // strict JSON, a positive receipt and an independent normal exit.
  std::array<char, 4097> data;
  size_t size = 0;
  while (size < data.size()) {
    const auto n = read(fd, data.data() + size, data.size() - size);
    if (n < 0) return Outcome::kFailed;
    if (!n) break;
    size += n;
  }
  Json result;
  if (size == data.size() ||
      !w::Parse(std::string(data.data(), size), &result).ok() ||
      !w::HasKeys(result, {"version", "ok", "cuda_code", "stage"}))
    return Outcome::kFailed;
  try {
    if (Integer(result, "version") != 1) return Outcome::kFailed;
    const auto ok = profiles::Flag(result, "ok");
    const auto stage = Text(result, "stage");
    const auto status = Integer(result, "cuda_code");
    if (status == 214) return Outcome::kDevice;  // cudaErrorECCUncorrectable
    if (timely_success && !status && ok && stage == "complete")
      return Outcome::kPassed;
  } catch (const std::exception&) {
    return Outcome::kFailed;
  }
  return Outcome::kFailed;
}

bool Cancel(const ChildProcess& child) {
  const int fd = child.pidfd.Get();
  if (fd < 0) return Empty();
  SignalProcess(fd, SIGKILL);
  const auto end = Now() + kSecond;
  while (Now() < end) {
    bool done = false;
    int code = 0;
    if (!ReapProcess(fd, &done, &code).ok()) return false;
    if (done) return Empty();
    usleep(10000);
  }
  return false;
}

Outcome Run(int image, int lease, const Session::Guard& live) {
  int fds[2];
  if (pipe2(fds, O_CLOEXEC | O_NONBLOCK)) return Outcome::kFailed;
  OwnedFd input(fds[0]), output(fds[1]);
  ChildProcess child;
  const auto end = Now() + 5 * kSecond;
  if (!SpawnProcess({"/proc/self/fd/" + std::to_string(image)}, {},
                    {lease, image}, &child, false, output.Get())
           .ok())
    return Cancel(child) ? Outcome::kFailed : Outcome::kCleanup;
  output.Reset();
  int code = 0;
  bool done = false;
  try {
    while (Now() < end && live()) {
      const int fd = child.pidfd.Get();
      if (!ReapProcess(fd, &done, &code).ok() || done) break;
      pollfd p{fd, POLLIN, 0};
      if (poll(&p, 1, 25) < 0 && errno != EINTR) break;
    }
  } catch (...) {
    Cancel(child);
    throw;
  }
  const bool clean = done ? Empty() : Cancel(child);
  if (!clean) return Outcome::kCleanup;
  // The helper flushes a CUDA error before driver teardown. Preserve that
  // evidence even if exit hangs. A timeout can never produce success.
  return Receipt(input.Get(), done && !code && Now() < end);
}
}  // namespace

bool PinnedProbe(const ProbeImage& probe, int fd) { return Pinned(probe, fd); }
bool PositiveProbe(int fd) { return Receipt(fd, true) == Outcome::kPassed; }

bool Session::Quarantine(const char* reason) {
  const bool cold = state_ == State::kIdle || state_ == State::kTicket;
  Check(cold || (std::string_view(reason) == "device_failure" &&
                 (state_ == State::kStarting || state_ == State::kChecking ||
                  state_ == State::kBound || state_ == State::kServing ||
                  state_ == State::kClosing)),
        kBad);
  // Never retry a pending grant after a device fault, even on a lost reply.
  // An active child still belongs to the Guardian until verified retirement.
  if (cold) state_ = State::kIdle;
  probe_image_.Reset();
  fault_ = FaultResult::kUnconfirmed;
  const auto result =
      Transaction("quarantine", Object({{"reason", String(reason)}}));
  Check(w::HasKeys(result, {"quarantine"}) &&
            Text(result, "quarantine") == reason,
        kBad);
  fault_ = FaultResult::kQuarantined;
  return false;
}

bool Session::Probe(const Guard& preflight) {
  if (fault_ != FaultResult::kRequiresProbe) return false;
  return AdvanceProbe(preflight, {});
}

bool Session::AdvanceProbe(const Guard& preflight, const Guard& checkpoint) {
  if (state_ != State::kIdle || !NeedsProbeCheck() || !generation_ ||
      child_.pidfd.Get() >= 0 || !preflight || Stopping())
    return false;
  const auto phase = fault_;
  OwnedFd image = std::move(probe_image_);
  // With asynchronous observers, stop at each irreversible boundary. Keep
  // the pinned inode and exactly one charged attempt, never a live sample.
  // A missing independent authority cannot be treated as observation loss.
  const auto pause = [&](FaultResult next) {
    if (checkpoint() && !Stopping()) {
      VerifyLease();
      probe_image_ = std::move(image);
      fault_ = next;
    }
    return false;
  };
  if (phase == FaultResult::kRequiresProbe) {
    if (!preflight() || !Empty()) return false;
    VerifyLease();
    image.Reset(open(probe_.path.c_str(),
                     O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
    if (!Pinned(probe_, image.Get())) return Quarantine("identity_invalid");
    const auto proof = Object({{"cleanup_complete", Boolean(true)},
                               {"resources_safe", Boolean(true)},
                               {"identity_valid", Boolean(true)},
                               {"lease_continuous", Boolean(true)},
                               {"device_usable", Boolean(false)}});
    const auto permit = Transaction(
        "probe", Object({{"role", String("model")}, {"proof", proof}}), true);
    if (permit.IsNull()) return false;
    if (w::HasKeys(permit, {"allowed", "reason"}) &&
        !profiles::Flag(permit, "allowed") &&
        Text(permit, "reason") == "startup_memory_floor")
      return false;
    // From here, including on ambiguous execution, no second attempt is safe.
    fault_ = FaultResult::kProbeFailed;
    Check(w::HasKeys(permit, {"allowed", "generation"}) &&
              profiles::Flag(permit, "allowed") &&
              Integer(permit, "generation") == generation_ + 1,
          kBad);
    if (checkpoint) return pause(FaultResult::kProbePermitted);
  } else {
    fault_ = FaultResult::kProbeFailed;
    Check(checkpoint && image.Get() >= 3, kBad);
  }
  if (phase != FaultResult::kProbeVerified) {
    if (!preflight()) return checkpoint ? pause(phase) : false;
    if (!Empty() || Stopping()) return false;
    if (!Pinned(probe_, image.Get())) return Quarantine("identity_invalid");
    VerifyLease();
    const auto outcome = Run(image.Get(), lease_, [&] {
      if (Stopping()) return false;
      Heartbeat();
      return CheckInheritedLease(lease_, path_).ok() && RecoveryClear(path_);
    });
    if (Stopping()) return false;
    if (outcome == Outcome::kCleanup) return Quarantine("cleanup_failed");
    if (outcome == Outcome::kDevice) return Quarantine("device_failure");
    if (outcome != Outcome::kPassed) return false;
    if (checkpoint) return pause(FaultResult::kProbeVerified);
  }
  if (!preflight()) return checkpoint ? pause(phase) : false;
  if (!Empty() || Stopping()) return false;
  if (!Pinned(probe_, image.Get())) return Quarantine("identity_invalid");
  VerifyLease();
  fault_ = FaultResult::kProbePassed;
  return true;
}
}  // namespace q4t::service::native::managed
