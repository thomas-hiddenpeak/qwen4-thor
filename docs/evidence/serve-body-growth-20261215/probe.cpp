#include "q4t/server/http_request.h"

#include <algorithm>
#include <cstdio>
#include <string>
#include <string_view>

namespace {
using namespace q4t::server;
constexpr size_t kBlock = 1U << 20;
uint64_t ceiling, peak;
bool Observe(uint64_t bytes) {
  peak = std::max(peak, bytes - OptionalMemoryBudget::kMargin);
  return bytes <= OptionalMemoryBudget::kMargin + ceiling;
}

void Check(bool chunked, size_t available) {
  ceiling = available;
  peak = 0;
  OptionalMemoryBudget shared(Observe);
  HttpBodyBudget budget(kAggregateChatBodyBytes, shared,
                        HttpBodyBudget::Policy::kApplication);
  {
    HttpBodyLease lease(budget);
    std::string head = "POST /v1/chat/completions HTTP/1.1\r\nHost: local\r\n";
    head += chunked ? "Transfer-Encoding: chunked\r\n\r\n"
                    : "Content-Length: 2097153\r\n\r\n";
    std::string data(2 * kBlock, 'x');
    std::string_view wire[] = {head, chunked ? "200000\r\n" : "",
                               data, chunked ? "\r\n1\r\n" : "",
                               "!",  chunked ? "\r\n0\r\n\r\n" : ""};
    int part = 0;
    auto receive = [&](void* out, size_t n, auto) -> ssize_t {
      while (part < 6 && wire[part].empty()) ++part;
      if (part == 6) return 0;
      const auto count = wire[part].copy(static_cast<char*>(out), n);
      wire[part].remove_prefix(count);
      return count;
    };
    std::string method, path, body;
    HttpRequestHeaders headers;
    int status = 0;
    const bool ok = ReadHttpRequest(-1, &method, &path, &body, 3000, &lease,
                                    &status, &headers, {}, receive);
    std::printf(
        "{\"chunked\":%s,\"available\":%zu,\"status\":%d,\"size\":%zu,"
        "\"capacity\":%zu,\"local\":%zu,\"shared\":%llu,\"observed_peak\":%llu,"
        "\"exact\":%s,\"last_byte_read\":%s}\n",
        chunked ? "true" : "false", available, ok ? 200 : status, body.size(),
        body.capacity(), budget.Used(), (unsigned long long)shared.Used(),
        (unsigned long long)peak, body == data + "!" ? "true" : "false",
        wire[4].empty() ? "true" : "false");
  }
  if (shared.Used() || budget.Used()) std::abort();
}
}  // namespace

int main() {
  Check(false, 3 * kBlock);
  Check(true, 3 * kBlock);
  Check(true, 6 * kBlock);
}
