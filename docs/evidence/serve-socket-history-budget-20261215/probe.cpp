#include "q4t/server/responses_websocket_session.h"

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
constexpr size_t kMiB = 1U << 20;
uint64_t available, peak;
bool Observe(uint64_t need) {
  peak = std::max(peak, need - OptionalMemoryBudget::kMargin);
  return need <= OptionalMemoryBudget::kMargin + available;
}
}  // namespace

int main() {
  for (bool dense : {false, true}) {
    std::string data = "{\"history\":";
    if (dense) {
      data += "[0";
      for (int i = 1; i < 100000; ++i) data += ",0";
      data += "]}";
    } else {
      data += "\"" + std::string(200000, 'x') + "\"}";
    }
    for (unsigned room : {0U, 4U, 128U}) {
      available = room * kMiB;
      peak = 0;
      OptionalMemoryBudget shared(Observe);
      HttpBodyBudget inputs(32 * kMiB, shared,
                            HttpBodyBudget::Policy::kApplication);
      WebSocketOutput output;
      uint64_t held = 0;
      unsigned claims = 0;
      std::atomic<unsigned> finished{0};
      ResponsesWebSocketBackend backend;
      backend.acquire = [&] {
        ++claims;
        return std::make_shared<RequestControl>("req_probe", "",
                                                Clock::now() + 5s);
      };
      backend.release = [&](const auto&) { ++finished; };
      backend.run = [&](const std::string& wire,
                        ResponsesWebSocketHistory& history, const auto&,
                        NativeResponsesStream::Sink sink) {
        if (!history.previous) {
          if (wire.contains("resp_parent")) std::abort();
          auto parent =
              std::make_shared<ResponsesWebSocketParent>(history.budget);
          parent->id = "resp_parent";
          parent->data = data;
          if (!parent->bytes.Acquire(parent->data.capacity())) std::abort();
          history.next = parent;
        } else {
          if (history.previous->data != data) std::abort();
          held = shared.Used();
        }
        return sink(Object({{"type", String("response.completed")}}));
      };
      const std::string create =
          R"({"type":"response.create","input":"parent"})";
      const std::string read =
          R"({"type":"response.create","previous_response_id":"resp_parent","input":"retry"})";
      ResponsesWebSocketSession session(output, inputs, std::move(backend));
      const auto send = [&](const std::string& text) {
        if (!session.Message(WebSocketOpcode::kText, text)) std::abort();
        const auto until = Clock::now() + 5s;
        while (output.Front().empty() || finished != claims || inputs.Used()) {
          if (!session.Tick() || Clock::now() > until) std::abort();
          std::this_thread::sleep_for(1ms);
        }
        const auto frame = output.Front();
        bool denied = frame.contains("body_capacity_exhausted");
        if (!denied && !frame.contains("response.completed")) std::abort();
        output.Acknowledge();
        return denied;
      };
      if (send(create) || shared.Used() || claims != 1) std::abort();
      bool denied = send(read);
      auto initial = claims;
      auto need = peak;
      if (denied) {
        if (shared.Used()) std::abort();
        available = 128 * kMiB;
        if (send(read)) std::abort();
      }
      std::printf(R"({"dense":%s,"room_mib":%u,"wire":%zu,"history":%zu,)"
                  R"("claims":%u,"denied":%s,"need":%lu,"held":%lu,)"
                  "\"total\":%u,\"remaining\":%lu}\n",
                  dense ? "true" : "false", room, read.size(), data.size(),
                  initial, denied ? "true" : "false", need, held, claims,
                  shared.Used());
    }
  }
}
