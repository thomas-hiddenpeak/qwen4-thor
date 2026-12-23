// Exercise both sides of the actual pinned worker launch on a CPU-only host.
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <string>
#include <string_view>

#include "q4t/server/live_media_process.h"
#include "q4t/server/live_worker.h"

namespace {
using q4t::server::LiveMediaProcess;
bool hold = false, interrupt_once = false;
pid_t retired = -1;

// Only delay confirmation in this fixture. The worker still exits normally.
extern "C" pid_t __real_waitpid(pid_t, int*, int);
extern "C" pid_t __wrap_waitpid(pid_t pid, int* status, int options) {
  if (pid > 0 && options == WNOHANG) {
    if (hold) {
      retired = pid;
      return 0;
    }
    if (interrupt_once && pid == retired) {
      interrupt_once = false;
      errno = EINTR;
      return -1;
    }
  }
  return __real_waitpid(pid, status, options);
}

int Retirement(std::string_view mode, const char* digest) {
  using q4t::server::kLiveMediaAddressSpace;
  using q4t::server::OptionalMemoryBudget;
  using q4t::server::OptionalMemoryLease;
  const std::string peer = "127.0.0.1";
  const auto start = [&](LiveMediaProcess& media, bool sip) {
    std::string answer;
    return media.Negotiate("test-offer", peer, [] { return false; }, &answer,
                           sip ? &peer : nullptr, digest);
  };
  const pid_t other = fork();
  if (!other) _exit(23);
  if (other < 0) return 10;
  auto first = std::make_unique<LiveMediaProcess>();
  auto budget = std::make_shared<OptionalMemoryBudget>([](uint64_t bytes) {
    return bytes <= kLiveMediaAddressSpace + OptionalMemoryBudget::kMargin;
  });
  std::weak_ptr<OptionalMemoryBudget> alive = budget;
  auto later = std::make_unique<LiveMediaProcess>(
      OptionalMemoryLease::ReserveWorkers(budget, kLiveMediaAddressSpace));
  if (budget->Used() != kLiveMediaAddressSpace) return 22;
  if (!start(*first, false).ok() || !start(*later, true).ok()) return 11;
  hold = true;
  later.reset();
  hold = false;
  if (retired <= 0) return 12;
  siginfo_t info{};
  if (waitid(P_PID, retired, &info, WEXITED | WNOWAIT) ||
      info.si_pid != retired)
    return 13;
  first.reset();
  if (budget->Used() != kLiveMediaAddressSpace ||
      OptionalMemoryLease::ReserveWorkers(budget, 1))
    return 23;
  // Dropping the server's last handle must not invalidate a deferred claim.
  if (mode == "idle") budget.reset();
  if (mode == "idle") {
    interrupt_once = true;
    LiveMediaProcess::ReapRetired();
    if (interrupt_once || alive.expired()) return 14;
    LiveMediaProcess::ReapRetired();
    if (!alive.expired()) return 24;
  } else if (mode == "reuse") {
    // A free earlier slot must not hide a retired later one.
    LiveMediaProcess next;
    if (!start(next, false).ok()) return 15;
  } else {
    if (waitpid(retired, nullptr, 0) != retired) return 16;
    LiveMediaProcess::ReapRetired();
  }
  if (budget && budget->Used() != 0) return 25;
  if (waitpid(retired, nullptr, WNOHANG) != -1 || errno != ECHILD) return 17;
  int status = 0;
  if (waitpid(other, &status, 0) != other || !WIFEXITED(status) ||
      WEXITSTATUS(status) != 23)
    return 18;
  {
    std::array<LiveMediaProcess, 4> all;
    for (auto& worker : all)
      if (!start(worker, true).ok()) return 19;
    LiveMediaProcess extra;
    if (start(extra, false).http_status != 429) return 20;
  }
  if (waitpid(-1, nullptr, WNOHANG) != -1 || errno != ECHILD) return 21;
  std::cout << "retired, unrelated status intact, four slots usable\n";
  return 0;
}

int ReportEnvironment() {
  std::array<char, 32> offer{};
  constexpr std::string_view kPacket = "Otest-offer";
  const auto size = recv(3, offer.data(), offer.size(), 0);
  if (size != static_cast<ssize_t>(kPacket.size()) ||
      std::string_view(offer.data(), kPacket.size()) != kPacket) {
    return 2;
  }
  std::string reply = "A";
  for (const char* key : {"GST_PLUGIN_PATH_1_0", "GST_PLUGIN_SYSTEM_PATH_1_0",
                          "GST_REGISTRY_1_0", "GST_REGISTRY_UPDATE"}) {
    const char* value = std::getenv(key);
    reply.append(value ? value : "<unset>").append("\n");
  }
  const auto* devices = std::getenv("CUDA_VISIBLE_DEVICES");
  if (!devices || *devices || std::getenv("CUDA_MPS_PIPE_DIRECTORY")) return 3;
  reply.append(std::getenv("Q4T_TEST_PRIVATE") ? "inherited" : "filtered");
  return send(3, reply.data(), reply.size(), MSG_NOSIGNAL) ==
                 static_cast<ssize_t>(reply.size())
             ? 0
             : 1;
}
}  // namespace

int main(int argc, char** argv) {
  if (argc < 2) return 2;
  const std::string_view arg = argv[1];
  if (arg == "--live-worker-exec") {
    return q4t::server::RunPinnedLiveWorker(argc, argv);
  }
  if (arg == "3") return ReportEnvironment();
  if (argc == 3 && (arg == "idle" || arg == "reuse" || arg == "echild"))
    return Retirement(arg, argv[2]);
  if (argc != 3 || (arg != "webrtc" && arg != "sip")) return 2;
  q4t::server::LiveMediaProcess media;
  const std::string peer = "127.0.0.1";
  std::string answer;
  const auto result = media.Negotiate(
      "test-offer", peer, [] { return false; }, &answer,
      arg == "sip" ? &peer : nullptr, argv[2]);
  if (!result.ok()) return 1;
  std::cout << answer << '\n';
  return 0;
}
