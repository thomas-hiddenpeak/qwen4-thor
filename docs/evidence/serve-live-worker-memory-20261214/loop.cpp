#include <sys/wait.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <memory>
#include <string>
#include <thread>

#include "q4t/server/live_media_process.h"
#include "q4t/server/live_worker.h"

using namespace std::chrono_literals;
using q4t::server::LiveMediaProcess;
static pid_t observed = -1;
static bool defer = false;
extern "C" pid_t __real_waitpid(pid_t, int*, int);
extern "C" pid_t __wrap_waitpid(pid_t pid, int* status, int options) {
  if (defer && pid > 0 && options == WNOHANG) {
    observed = pid;
    return 0;
  }
  return __real_waitpid(pid, status, options);
}

int Call(const char* sha, bool delay) {
  const std::string address = "127.0.0.1";
  const auto cancel = [] { return false; };
  LiveMediaProcess local;
  auto peer = std::make_unique<LiveMediaProcess>();
  std::string offer, answer, result;
  if (!local.OfferSip(address, cancel, &offer, sha).ok()) return 11;
  if (!peer->Negotiate(offer, address, cancel, &answer, &address, sha).ok())
    return 12;
  if (!local.CompleteSip(address, answer, false, cancel, &result).ok())
    return 13;
  if (!peer->ActivateSip(cancel) || !local.ActivateSip(cancel)) return 14;
  if (!local.Send('K', "5")) return 15;
  bool sent = false, received = false;
  for (int i = 0; i < 500 && !(sent && received); ++i) {
    char type;
    std::string_view data;
    if (peer->Receive(&type, &data) == LiveMediaProcess::Read::kPacket &&
        type == 'K' && data == "5") received = true;
    if (local.Receive(&type, &data) == LiveMediaProcess::Read::kPacket &&
        type == 'T' && data == "5") sent = true;
    std::this_thread::sleep_for(5ms);
  }
  if (!(sent && received)) return 16;
  defer = delay;
  peer.reset();
  defer = false;
  if (delay) {
    siginfo_t info{};
    if (observed <= 0 || waitid(P_PID, observed, &info, WEXITED | WNOWAIT) ||
        info.si_pid != observed) return 17;
    LiveMediaProcess::ReapRetired();
    if (waitpid(observed, nullptr, WNOHANG) != -1 || errno != ECHILD) return 18;
  }
  std::printf("loopback call, two active workers, DTMF delivered, deferred=%d\n",
              delay);
  return 0;
}

int main(int argc, char** argv) {
  if (argc > 1 && std::string_view(argv[1]) == "--live-worker-exec")
    return q4t::server::RunPinnedLiveWorker(argc, argv);
  if (argc != 2) return 1;
  for (bool delay : {true, false}) {
    const int result = Call(argv[1], delay);
    if (result) return result;
    if (waitpid(-1, nullptr, WNOHANG) != -1 || errno != ECHILD) return 19;
  }
  std::puts("all media workers reaped");
}
