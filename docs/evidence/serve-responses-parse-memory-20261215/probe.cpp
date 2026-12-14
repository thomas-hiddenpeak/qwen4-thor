#include "q4t/server/responses_websocket_session.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>

#include "../src/server/object_protocol.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
constexpr uint64_t kMiB = 1ULL << 20;
uint64_t available, peak;
bool Observe(uint64_t need) {
  peak = std::max(peak, need - OptionalMemoryBudget::kMargin);
  return need <= OptionalMemoryBudget::kMargin + available;
}
}  // namespace

int main() {
  const std::string wire = R"({"type":"response.create","stream_id":"large","input":")" +
                           std::string(kMiB, 'x') + "\"}";
  for (unsigned room : {4U, 16U}) {
    available = room * kMiB;
    peak = 0;
    OptionalMemoryBudget shared(Observe);
    HttpBodyBudget inputs(32ULL << 20, shared,
                          HttpBodyBudget::Policy::kApplication);
    WebSocketOutput output;
    uint64_t raw = 0, held = 0;
    unsigned claims = 0;
    std::atomic<unsigned> finished{0};
    {
      ResponsesWebSocketBackend backend;
      backend.acquire = [&] {
        ++claims;
        return std::make_shared<RequestControl>("req_probe", "",
                                                Clock::now() + 5s);
      };
      backend.release = [&](const auto&) { ++finished; };
      backend.run = [&](const std::string&, ResponsesWebSocketHistory&,
                        const auto&, NativeResponsesStream::Sink sink) {
        raw = inputs.Used();
        held = shared.Used();
        return sink(Object({{"type", String("response.completed")}}));
      };
      ResponsesWebSocketSession session(output, inputs, std::move(backend));
      if (!session.Message(WebSocketOpcode::kText, wire)) std::abort();
      const auto until = Clock::now() + 5s;
      while (output.Front().empty() || finished != claims || inputs.Used()) {
        if (!session.Tick() || Clock::now() > until) std::abort();
        std::this_thread::sleep_for(1ms);
      }
    }
    const auto frame = output.Front();
    const bool denied = frame.find("body_capacity_exhausted") != frame.npos;
    if (!denied && frame.find("response.completed") == frame.npos) std::abort();
    std::printf(R"({"room_mib":%u,"wire":%zu,"claims":%u,"denied":%s,)"
                R"("peak":%lu,"body_capacity":%lu,"shared":%lu,)"
                "\"remaining\":%lu}\n",
                room, wire.size(), claims, denied ? "true" : "false", peak,
                raw, held, shared.Used());
  }
}
