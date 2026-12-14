#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/batch_input.h"

#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <utility>

namespace {
using namespace q4t::server;
constexpr uint64_t kMiB = 1U << 20;
uint64_t available, peak;
bool Observe(uint64_t need) {
  peak = std::max(peak, need - OptionalMemoryBudget::kMargin);
  return need <= OptionalMemoryBudget::kMargin + available;
}
}  // namespace

int main() {
  auto service = OptionalMemoryBudget::Service(Observe);
  const std::string endpoint = "/v1/embeddings";
  std::string wire =
      R"({"custom_id":"one","method":"POST","url":"/v1/embeddings","body":{"input":[)";
  for (int i = 0; i < 16; ++i) {
    if (i) wire += ',';
    wire += "[1";
    for (int j = 1; j < 8000; ++j) wire += ",1";
    wire += ']';
  }
  wire += "]}}\r\n";
  for (int headroom : {0, 4, 96}) {
    available = headroom * kMiB;
    peak = 0;
    BatchInputRow retained;
    uint64_t minimum = 0, checked = 0;
    ObjectReply result;
    {
      BatchInput input(
          endpoint,
          [&](const BatchInputRow& row, BatchRowCheck* out) {
            for (const auto& entries : row.body.Find("input")->array)
              minimum += entries.array.capacity() * sizeof(q4t::io::Json);
            checked = service->Used();
            out->canonical_model = "test";
            out->embedding_inputs = 16;
            return ObjectReply{};
          },
          [&](BatchInputRow&& row) {
            retained = std::move(row);
            return ObjectReply{};
          });
      for (size_t i = 0; i < wire.size(); i += 32001) {
        result = input.Feed(std::string_view(wire).substr(i, 32001));
        if (!result.ok()) break;
      }
      if (result.ok()) result = input.Finish();
    }
    const auto staged = service->Used();
    retained = {};
    std::printf(R"({"available_mib":%d,"wire":%zu,"accepted":%s,)"
                R"("code":"%s","minimum":%lu,"checked":%lu,"peak":%lu,)"
                "\"staged\":%lu,\"released\":%lu}\n",
                headroom, wire.size(), result.ok() ? "true" : "false",
                result.code.c_str(), minimum, checked, peak, staged,
                service->Used());
    if (service->Used()) std::abort();
  }
}
