#include "q4t/server/embeddings_plan.h"
#include "q4t/server/http_request.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <string_view>

namespace {
using namespace q4t::server;
using q4t::io::Json;
constexpr size_t kMiB = 1U << 20;
uint64_t available, peak;

bool Observe(uint64_t bytes) {
  peak = std::max(peak, bytes - OptionalMemoryBudget::kMargin);
  return bytes <= OptionalMemoryBudget::kMargin + available;
}

// Lower bound on live storage. Ignore small strings, the root, terminators,
// allocator metadata, duplicate checks and all transient reallocation.
size_t Stored(const Json& value) {
  size_t total = value.str.size() > sizeof(std::string) ? value.str.size() : 0;
  total += value.array.capacity() * sizeof(Json);
  total += value.object.capacity() * sizeof(value.object.front());
  for (const auto& element : value.array) total += Stored(element);
  for (const auto& entry : value.object) total += Stored(entry.second);
  return total;
}

void Check(int kind, size_t limit) {
  available = limit;
  peak = 0;
  OptionalMemoryBudget shared(Observe);
  HttpBodyBudget budget(kAggregateChatBodyBytes, shared,
                        HttpBodyBudget::Policy::kApplication);
  std::string payload;
  if (kind == 2) {
    payload = R"({"model":"default","input":[)";
    std::string row("[1");
    for (int i = 1; i < 8000; ++i) row += ",1";
    for (int i = 0; i < 4; ++i) {
      if (i) payload += ',';
      payload += row + "]";
    }
    payload += "]}";
  } else if (kind == 1) {
    payload = R"({"store":true,"messages":[{"role":"user","content":[)";
    for (int i = 0; i < 2000; ++i)
      payload += R"({"type":"text","text":" "},)";
    payload += R"({"type":"text","text":"17 + 25?"}]}]})";
  } else {
    payload = R"({"messages":[{"role":"user","content":")";
    payload.append(65536 - payload.size() - 5, 'a');
    payload += R"("}]})";
  }
  const std::string endpoint =
      kind == 2 ? "/v1/embeddings" : "/v1/chat/completions";
  const std::string http = "POST " + endpoint + " HTTP/1.1\r\nHost: local\r\n"
      "Content-Type: application/json\r\nContent-Length: " +
      std::to_string(payload.size()) + "\r\n\r\n" + payload;
  std::string_view wire(http);
  auto receive = [&](void* out, size_t n, auto) -> ssize_t {
    const auto count = wire.copy(static_cast<char*>(out), n);
    wire.remove_prefix(count);
    return count;
  };
  {
    HttpBodyLease lease(budget);
    std::string method, path, body;
    HttpRequestHeaders headers;
    int status = 0;
    const bool ok = ReadHttpRequest(-1, &method, &path, &body, 3000, &lease,
                                    &status, &headers, {}, receive);
    if (body != payload || !wire.empty()) std::abort();
    Json json;
    if (ok && !ParseJson(body, &json, true, kind == 2
                 ? kEmbeddingInputJsonLimits : kApplicationJsonLimits))
      std::abort();
    std::printf(
        "{\"endpoint\":\"%s\",\"available\":%zu,\"receive\":%d,"
        "\"local\":%zu,\"shared\":%llu,\"observed_peak\":%llu,"
        "\"parsed\":%s,\"dom_min_bytes\":%zu,\"code\":\"%s\"}\n",
        endpoint.c_str(), limit, ok ? 200 : status, budget.Used(),
        (unsigned long long)shared.Used(), (unsigned long long)peak,
        ok ? "true" : "false", Stored(json), headers.error_code.c_str());
  }
  if (shared.Used() || budget.Used()) std::abort();
}
}  // namespace

int main() {
  for (int kind : {0, 1, 2}) {
    Check(kind, 0);
    Check(kind, 32 * kMiB);
  }
}
