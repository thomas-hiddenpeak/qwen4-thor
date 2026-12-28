// Isolated fault source for the production observer. Only this binary replaces
// kernel reads. It never enters a resource domain or passes a GPU descriptor.
#include "native_resource_observer.h"

#include <fcntl.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <iostream>
#include <stdexcept>

namespace q4t::service::native::resources {
namespace {
constexpr uint64_t kSecond = 1'000'000'000;
constexpr int kMarker = 87;
const std::string kDigest(64, 'a');

void Poll(Observer& reader) {
  const auto end = Now() + 3 * kSecond;
  while (reader.Busy() && Now() < end) {
    reader.Step(false);
    usleep(2000);
  }
  Check(!reader.Busy(), "observer still running");
}

void Finish(Observer& reader) {
  const auto end = Now() + kSecond;
  while (!reader.Close() && Now() < end) usleep(1000);
  int status = 0;
  Check(!reader.Busy() && !reader.Snapshot() &&
            waitpid(-1, &status, WNOHANG) == -1 && errno == ECHILD,
        "unreaped reader");
  reader.Step();
  Check(!reader.Busy(), "closed observer restarted");
}
}  // namespace

void Successor(const Json&, const Json&, const std::string&) {
  throw std::runtime_error("fixture does not renew groups");
}

profiles::Domain Validate(const Json&) {
  throw std::runtime_error("fixture does not bind groups");
}

Json Inspect(const std::string& mode, const std::string&,
             const std::string& digest) {
  Check(prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) == 1 &&
            prctl(PR_GET_DUMPABLE) == 0,
        "inherited privileges");
  for (int fd : {0, 1, 2, kMarker})
    Check(fcntl(fd, F_GETFD) == -1 && errno == EBADF, "inherited descriptor");
  if (mode == "timeout") raise(SIGSTOP);
  if (mode == "exit") _exit(0);
  if (mode == "fail") _exit(1);
  if (mode == "large")
    return w::Object({{"data", w::String(std::string(18000, 'x'))}});
  if (mode == "delay") usleep(250'000);
  if (digest.empty())
    return w::Object({{"format", w::String("q4t-resource-verification-v1")},
                      {"kernel_verified", w::Boolean(true)},
                      {"revision", w::Unsigned(1)},
                      {"outer_empty", w::Boolean(true)},
                      {"service_empty", w::Boolean(true)},
                      {"physical_ram_limit", w::Boolean(false)},
                      {"model_actions", w::Boolean(false)},
                      {"device_authorized", w::Boolean(false)},
                      {"high_bytes", w::Unsigned(128 << 20)},
                      {"max_bytes", w::Unsigned(256 << 20)},
                      {"pids_max", w::Unsigned(32)},
                      {"binding_sha256", w::String(kDigest)}});
  auto value = w::Object(
      {{"format", w::String("q4t-native-resource-memory-v1")},
       {"sampled_monotonic_ns", w::Unsigned(mode == "stale" ? 0 : Now())},
       {"binding_sha256",
        w::String(mode == "wrong" ? std::string(64, 'b') : digest)}});
  if (mode == "incomplete") return value;
  using w::Object;
  using w::Unsigned;
  value.object.emplace_back("memcg",
                            Object({{"memory.current", Unsigned(100)},
                                    {"memory.peak", Unsigned(100)},
                                    {"memory.swap.current", Unsigned(0)},
                                    {"pids.current", Unsigned(1)}}));
  value.object.emplace_back("physical",
                            Object({{"total_bytes", Unsigned(4096)},
                                    {"available_bytes", Unsigned(1024)}}));
  value.object.emplace_back("memory_events",
                            Object({{"high", Unsigned(0)},
                                    {"max", Unsigned(0)},
                                    {"oom", Unsigned(0)},
                                    {"oom_kill", Unsigned(0)}}));
  value.object.emplace_back("pids_events", Object({{"max", Unsigned(0)}}));
  value.object.emplace_back("physical_ram_limit", w::Boolean(false));
  value.object.emplace_back("high_bytes", Unsigned(128 << 20));
  value.object.emplace_back("max_bytes", Unsigned(256 << 20));
  return value;
}

void Exercise() {
  const auto service = SystemId("uuid");
  Check(dup2(STDOUT_FILENO, kMarker) == kMarker, "test marker");
  {
    Observer incomplete("incomplete", service, kDigest);
    incomplete.Step();
    Poll(incomplete);
    Check(!incomplete.Snapshot(), "incomplete observation accepted");
    Finish(incomplete);
  }
  {
    Observer first("timeout", service, kDigest);
    first.Step(false);
    Check(!first.Busy(), "frozen observer");
    const auto start = Now();
    first.Step();
    for (int i = 0; i < 100; ++i) first.Step();
    Check(first.Busy() && !first.Snapshot() && Now() - start < kSecond,
          "blocked owner");
    Observer competing("ok", service, kDigest);
    competing.Step();
    Check(!competing.Busy() && !competing.Snapshot(), "duplicate claim");
    Poll(first);
    Check(!first.Snapshot() &&
              std::string_view(first.Reason()) ==
                  "resource_observation_timeout" &&
              Now() - start >= 2 * kSecond,
          "no timeout");
    first.Step();
    Check(!first.Busy(), "immediate restart");
    Finish(first);
    competing.Step();
    Check(!competing.Busy(), "early claim retry");
    while (Now() - start < 5 * kSecond + 50'000'000) usleep(5000);
    competing.Step();
    Check(competing.Busy(), "missing retry");
    Poll(competing);
    Check(competing.Snapshot(), "retry failed");
    Finish(competing);
    std::cout << "PASS stalled helper, 100 polls, single slot, two-second "
                 "deadline and five-second retry\n";
  }
  {
    Observer regular("ok", service, kDigest);
    regular.Step();
    Poll(regular);
    Check(regular.Snapshot(), "first sample");
    const auto first = Integer(*regular.Snapshot(), "sampled_monotonic_ns");
    regular.Step();
    Check(!regular.Busy(), "unbounded success retry");
    usleep(1'050'000);
    regular.Step();
    Check(regular.Busy(), "second query missing");
    Poll(regular);
    Check(regular.Snapshot() &&
              Integer(*regular.Snapshot(), "sampled_monotonic_ns") > first,
          "sample reused");
    usleep(2'050'000);
    Check(!regular.Snapshot(), "expired observation retained");
    Finish(regular);
    std::cout << "PASS descriptor isolation, fresh retry and expiry without "
                 "polling\n";
  }
  for (auto mode : {"exit", "fail", "wrong", "stale", "large"}) {
    Observer invalid(mode, service, kDigest);
    invalid.Step();
    Poll(invalid);
    Check(!invalid.Snapshot(), "invalid observation accepted");
    Finish(invalid);
  }
  std::cout << "PASS incomplete, empty, failed, mismatched, stale and "
               "oversized replies\n";
  {
    Observer reader("delay", service, kDigest);
    reader.Step();
    Check(reader.Busy(), "cancellation needs child");
    Finish(reader);
    Check(ReadOnce("ok", service, "").GetBool("kernel_verified"),
          "one shot failed");
    const auto start = Now();
    bool expired = false;
    try {
      ReadOnce("timeout", service, "");
    } catch (const std::exception&) {
      expired = true;
    }
    Check(
        expired && Now() - start >= 2 * kSecond && Now() - start < 3 * kSecond,
        "CLI timeout");
    Check(ReadOnce("ok", service, "").GetBool("kernel_verified"),
          "claim retained");
    Finish(reader);
    std::cout << "PASS cancelled child, bounded CLI wait and subsequent claim "
                 "reuse\n";
  }
  close(kMarker);
}
}  // namespace q4t::service::native::resources

int main() {
  try {
    q4t::service::native::resources::Exercise();
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << std::endl;
    return 1;
  }
}
