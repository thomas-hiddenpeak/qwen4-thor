// Isolated executable only. Uses each production child launcher.
#include <cuda_runtime_api.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <string_view>
#include "q4t/server/grammar_process.h"
#include "q4t/server/live_media_process.h"
#include "sip_child.h"

using namespace std::chrono_literals;
using namespace q4t::server;
std::string Read() {
  const auto* mask = std::getenv("CUDA_VISIBLE_DEVICES");
  int count = -1;
  const auto status = cudaGetDeviceCount(&count);
  return std::to_string(getpid()) + " " +
         (!mask    ? "unset"
          : !*mask ? "empty"
                   : std::string(mask)) +
         " " + std::to_string(static_cast<int>(status)) + " " +
         std::to_string(count) + " " +
         (std::getenv("CUDA_MPS_PIPE_DIRECTORY") ? "mps" : "clean");
}
int main(int argc, char** argv) {
  alarm(25);
  if (argc > 1) {
    std::string_view type(argv[1]);
    if (type == "--cpu-worker") {
      if (!detail::EnterGrammarWorker(argc, argv)) return 11;
      auto result = Read();
      return detail::WorkerTransfer(result.data(), result.size(), true) ? 0
                                                                        : 12;
    }
    if (type == "3") {
      char buffer[128];
      if (recv(3, buffer, sizeof(buffer), 0) != 6 || buffer[0] != 'O')
        return 13;
    } else if (type != "--sip")
      return 14;
    auto result = (type == "3" ? "A" : "") + Read();
    return send(3, result.data(), result.size(), MSG_NOSIGNAL) ==
                   ssize_t(result.size())
               ? 0
               : 15;
  }
  std::printf("initial %s\n", Read().c_str());
  std::fflush(stdout);
  using D = IsolatedWorkerDomain;
  for (auto domain :
       {D::kGrammar, D::kObjects, D::kSessionCache, D::kPrefixCache,
        D::kFileFetch, D::kFileParse, D::kModelAssets, D::kToolResults,
        D::kPrograms, D::kMcp, D::kTraces, D::kWebhook}) {
    GrammarControl control;
    control.domain = domain;
    std::unique_ptr<detail::GrammarProcess> process;
    std::string reply;
    if (!detail::GrammarProcess::Start("--cpu-worker", control, &process) ||
        !process->CollectOutput(&reply, 128,
                                std::chrono::steady_clock::now() + 4s))
      return 2;
    std::printf("worker-%d %s\n", int(domain), reply.c_str());
    std::fflush(stdout);
  }
  {
    SipChild sip;
    if (!sip.Start("/proc/self/exe", {"--sip"})) return 3;
    char reply[128];
    auto n = recv(sip.Fd(), reply, sizeof(reply), 0);
    if (n <= 0) return 4;
    std::printf("sip %.*s\n", int(n), reply);
  }
  for (bool sip : {false, true}) {
    LiveMediaProcess media;
    const std::string peer = "127.0.0.1";
    std::string reply;
    if (!media
             .Negotiate(
                 "offer", peer, [] { return false; }, &reply,
                 sip ? &peer : nullptr)
             .ok())
      return 5;
    std::printf("%s %s\n", sip ? "sip-media" : "webrtc", reply.c_str());
  }
  std::printf("final %s\n", Read().c_str());
  return 0;
}
