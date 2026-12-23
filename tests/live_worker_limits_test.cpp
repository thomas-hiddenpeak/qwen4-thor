// Linux-only process contracts. Never change the limits of the test owner.
#include "live_worker_limits.h"

#include <sys/mman.h>
#include <sys/wait.h>

#include <cstdio>
#include <cstdlib>

namespace {
using q4t::service::kLiveMediaAddressSpace;
using q4t::service::kSipSignalingAddressSpace;
using q4t::service::LimitLiveWorker;
constexpr rlim_t kMiB = 1ULL << 20;

void Require(bool ok, const char* message) {
  if (ok) return;
  std::perror(message);
  _exit(1);
}

rlimit Limits(int resource) {
  rlimit value{};
  Require(getrlimit(resource, &value) == 0, "getrlimit");
  return value;
}

void CheckLimit(int resource, rlimit expected) {
  const auto actual = Limits(resource);
  Require(actual.rlim_cur == expected.rlim_cur &&
              actual.rlim_max == expected.rlim_max,
          "unexpected process limits");
}

void* Map(size_t bytes) {
  return mmap(nullptr, bytes, PROT_READ | PROT_WRITE,
              MAP_ANONYMOUS | MAP_PRIVATE | MAP_NORESERVE, -1, 0);
}

void CheckGrowth(rlim_t cap) {
  Require(LimitLiveWorker(cap), "set worker limit");
  CheckLimit(RLIMIT_AS, {cap, cap});
  CheckLimit(RLIMIT_CORE, {0, 0});
  // Existing executable and stack already occupy part of the address space.
  Require(Map(cap) == MAP_FAILED && errno == ENOMEM, "oversized mapping");
  auto* page = static_cast<unsigned char*>(Map(kMiB));
  Require(page != MAP_FAILED, "small mapping");
  volatile unsigned char* bytes = page;
  bytes[0] = 42;
  bytes[kMiB - 1] = 99;
  Require(bytes[0] == 42 && bytes[kMiB - 1] == 99, "readback");
  Require(munmap(page, kMiB) == 0, "release small mapping");
}

void Run(const char* name, void (*check)()) {
  const auto address = Limits(RLIMIT_AS);
  const auto core = Limits(RLIMIT_CORE);
  const auto pid = fork();
  Require(pid >= 0, "fork");
  if (pid == 0) {
    check();
    _exit(0);
  }
  int status;
  Require(waitpid(pid, &status, 0) == pid && WIFEXITED(status) &&
              WEXITSTATUS(status) == 0,
          name);
  CheckLimit(RLIMIT_AS, address);
  CheckLimit(RLIMIT_CORE, core);
  std::printf("PASS %s\n", name);
}
}  // namespace

int main() {
  Run("signaling allocation refusal and recovery",
      [] { CheckGrowth(kSipSignalingAddressSpace); });
  Run("media allocation refusal and recovery",
      [] { CheckGrowth(kLiveMediaAddressSpace); });
  Run("preserve smaller soft and hard limits", [] {
    const rlimit inherited{64 * kMiB, 128 * kMiB};
    Require(setrlimit(RLIMIT_AS, &inherited) == 0, "inherited limit");
    Require(LimitLiveWorker(kLiveMediaAddressSpace), "apply limit");
    CheckLimit(RLIMIT_AS, inherited);
  });
  Run("preserve smaller soft limit and cap hard limit", [] {
    const rlimit inherited{64 * kMiB, kLiveMediaAddressSpace};
    Require(setrlimit(RLIMIT_AS, &inherited) == 0, "inherited limit");
    Require(LimitLiveWorker(kSipSignalingAddressSpace), "apply limit");
    CheckLimit(RLIMIT_AS, {inherited.rlim_cur, kSipSignalingAddressSpace});
  });
  Run("reject existing oversized mapping before input", [] {
    auto* mapping = Map(kLiveMediaAddressSpace);
    Require(mapping != MAP_FAILED, "reserve address range");
    Require(!LimitLiveWorker(kLiveMediaAddressSpace), "oversized baseline");
    Require(munmap(mapping, kLiveMediaAddressSpace) == 0, "release range");
  });
  Run("reject unknown baseline when no descriptors remain", [] {
    const rlimit none{};
    Require(setrlimit(RLIMIT_NOFILE, &none) == 0, "close descriptor budget");
    Require(!LimitLiveWorker(kLiveMediaAddressSpace), "missing baseline");
  });
}
