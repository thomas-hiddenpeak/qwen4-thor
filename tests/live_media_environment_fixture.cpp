// Exercise both sides of the actual pinned worker launch on a CPU-only host.
#include <sys/socket.h>

#include <array>
#include <cstdlib>
#include <iostream>
#include <string>
#include <string_view>

#include "q4t/server/live_media_process.h"
#include "q4t/server/live_worker.h"

namespace {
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
