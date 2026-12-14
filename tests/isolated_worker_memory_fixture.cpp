// Exercise the service-wide budget in a private process so other tests can
// still exercise unbound command-line tools.
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>

#include <atomic>
#include <barrier>
#include <cassert>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <memory>
#include <thread>

#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/grammar_process.h"

using namespace std::chrono_literals;
using namespace q4t::server;
using detail::GrammarProcess;
using Domain = IsolatedWorkerDomain;

namespace {
constexpr uint64_t kCost = 128ULL << 20;
constexpr uint64_t kFloor = OptionalMemoryBudget::kMargin;
std::atomic<uint64_t> available;
std::atomic<int> attempts;
bool fail_spawn = false;
bool Observe(uint64_t bytes) { return bytes <= available.load(); }

bool Start(Domain domain, std::unique_ptr<GrammarProcess>* process,
           GrammarFailure* failure = nullptr) {
  GrammarControl control;
  control.domain = domain;
  control.address_space_bytes = kCost;
  if (!GrammarProcess::Start("--private", control, process, failure))
    return false;
  char ready = 0;
  assert((*process)->Transfer(&ready, 1, false,
                              std::chrono::steady_clock::now() + 3s));
  assert(ready == 'R');
  return true;
}
}  // namespace

extern "C" int __real_posix_spawn(pid_t*, const char*,
                                  const posix_spawn_file_actions_t*,
                                  const posix_spawnattr_t*, char* const*,
                                  char* const*);
extern "C" int __wrap_posix_spawn(pid_t* pid, const char* path,
                                  const posix_spawn_file_actions_t* files,
                                  const posix_spawnattr_t* attr,
                                  char* const* args, char* const* env) {
  ++attempts;
  if (fail_spawn) return EAGAIN;
  return __real_posix_spawn(pid, path, files, attr, args, env);
}

int main(int argc, char** argv) {
  alarm(20);
  if (argc > 1) {
    if (!detail::EnterGrammarWorker(argc, argv)) return 2;
    char ready = 'R';
    if (!detail::WorkerTransfer(&ready, 1, true)) return 3;
    for (;;) pause();
  }
  assert(!OptionalMemoryBudget::Service());
  std::unique_ptr<GrammarProcess> first, second;
  assert(Start(Domain::kGrammar, &first));
  first.reset();
  const auto memory = OptionalMemoryBudget::Service(Observe);
  assert(memory && memory == OptionalMemoryBudget::Service());
  GrammarFailure failure;
  for (auto domain :
       {Domain::kGrammar, Domain::kObjects, Domain::kSessionCache,
        Domain::kPrefixCache, Domain::kFileFetch, Domain::kFileParse,
        Domain::kModelAssets, Domain::kToolResults, Domain::kPrograms,
        Domain::kMcp, Domain::kTraces, Domain::kWebhook}) {
    const auto previous = attempts.load();
    available = kCost + kFloor - 1;
    assert(!Start(domain, &first, &failure));
    const bool resource =
        domain == Domain::kGrammar || domain == Domain::kModelAssets ||
        domain == Domain::kToolResults || domain == Domain::kPrograms;
    assert(failure == (resource ? GrammarFailure::kResource
                                : GrammarFailure::kUnavailable));
    assert(!first && attempts == previous && !memory->Used());
    ++available;
    assert(Start(domain, &first));
    assert(memory->Used() == kCost && attempts == previous + 1);
    OptionalMemoryLease model(memory);
    assert(!model.Acquire(1));
    first.reset();
    assert(!memory->Used());
  }
  std::puts("12 domains refused before exec and recovered at exact headroom");

  fail_spawn = true;
  assert(!Start(Domain::kObjects, &first));
  assert(!first && !memory->Used());
  fail_spawn = false;
  assert(Start(Domain::kObjects, &first));
  detail::DeferGrammarReapingForTesting(true);
  first.reset();
  assert(detail::IsolatedCleanupPending(Domain::kObjects));
  assert(memory->Used() == kCost);
  assert(!Start(Domain::kGrammar, &second, &failure));
  assert(failure == GrammarFailure::kResource);
  assert(!Start(Domain::kObjects, &second, &failure));
  assert(failure == GrammarFailure::kUnavailable);
  detail::DeferGrammarReapingForTesting(false);
  for (int i = 0; i < 500 && memory->Used(); ++i) {
    detail::PollIsolatedWorkers(Domain::kObjects);
    std::this_thread::sleep_for(2ms);
  }
  assert(!memory->Used());
  std::puts("spawn rollback and deferred reap preserved ownership");

  auto group = OptionalMemoryLease::ReserveWorkers(memory, kCost);
  assert(group && !Start(Domain::kMcp, &first));
  available = 2 * kCost + kFloor;
  assert(Start(Domain::kMcp, &first));
  assert(memory->Used() == 2 * kCost);
  first.reset();
  group.reset();
  assert(!memory->Used());

  available = kCost + kFloor;
  std::barrier ready(2);
  std::thread contender([&] {
    ready.arrive_and_wait();
    Start(Domain::kFileFetch, &first);
  });
  ready.arrive_and_wait();
  Start(Domain::kPrograms, &second);
  contender.join();
  assert(static_cast<bool>(first) != static_cast<bool>(second));
  assert(memory->Used() == kCost);
  first.reset();
  second.reset();
  assert(!memory->Used());
  assert(waitpid(-1, nullptr, WNOHANG) == -1 && errno == ECHILD);
  std::puts("shared margin, one winner across domains, no children");
}
