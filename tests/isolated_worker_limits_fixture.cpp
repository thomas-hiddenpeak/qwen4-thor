// Run inside disposable children. The test runner's own limits stay intact.
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cassert>
#include <cstdio>
#include <string>

#include "q4t/server/grammar_process.h"

namespace {
constexpr rlim_t kMiB = 1ULL << 20;

void Lower(int kind, rlim_t soft, rlim_t hard) {
  const rlimit limit{soft, hard};
  assert(setrlimit(kind, &limit) == 0);
}

void Report(int kind) {
  rlimit limit{};
  assert(getrlimit(kind, &limit) == 0);
  std::printf(" %llu/%llu", static_cast<unsigned long long>(limit.rlim_cur),
              static_cast<unsigned long long>(limit.rlim_max));
}

void Run(const char* label, rlim_t soft, rlim_t hard, bool map_first = false) {
  int sockets[2];
  assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, sockets));
  auto parent = std::to_string(getpid());
  auto bytes = std::to_string(128 * kMiB);
  const auto child = fork();
  assert(child >= 0);
  if (child == 0) {
    close(sockets[0]);
    assert(dup2(sockets[1], 3) == 3);
    if (sockets[1] != 3) close(sockets[1]);
    if (map_first)
      assert(mmap(nullptr, 96 * kMiB, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS,
                  -1, 0) != MAP_FAILED);
    Lower(RLIMIT_AS, soft, hard);
    Lower(RLIMIT_STACK, 4 * kMiB, 16 * kMiB);
    Lower(RLIMIT_NOFILE, 20, 64);
    Lower(RLIMIT_CPU, 5, 15);
    Lower(RLIMIT_FSIZE, kMiB, 8 * kMiB);
    char name[] = "worker";
    char* args[] = {name, name, parent.data(), bytes.data(), nullptr};
    const bool admitted = q4t::server::detail::EnterGrammarWorker(4, args);
    using q4t::server::detail::TightenWorkerLimit;
    assert(TightenWorkerLimit(RLIMIT_CPU, 30));
    assert(TightenWorkerLimit(RLIMIT_FSIZE, 4 * kMiB));
    assert(!TightenWorkerLimit(-1, 0));
    std::printf("%s %s", label, admitted ? "ready" : "refused");
    Report(RLIMIT_AS);
    Report(RLIMIT_STACK);
    Report(RLIMIT_NOFILE);
    Report(RLIMIT_CORE);
    Report(RLIMIT_CPU);
    Report(RLIMIT_FSIZE);
    std::puts("");
    std::fflush(stdout);
    _exit(0);
  }
  close(sockets[0]);
  close(sockets[1]);
  int status;
  assert(waitpid(child, &status, 0) == child && WIFEXITED(status) &&
         WEXITSTATUS(status) == 0);
}
}  // namespace

int main() {
  Run("soft", 64 * kMiB, 256 * kMiB);
  Run("hard", 48 * kMiB, 96 * kMiB);
  Run("ceiling", 192 * kMiB, 256 * kMiB);
  Run("oversized", 64 * kMiB, 256 * kMiB, true);
}
