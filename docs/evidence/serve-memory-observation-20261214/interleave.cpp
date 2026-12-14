// Exercise the public admission paths with the production kernel observer.
#include <unistd.h>

#include <atomic>
#include <barrier>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <optional>
#include <string>
#include <thread>
#include <vector>

#include "q4t/runtime/system_memory.h"
#include "q4t/server/http_request.h"

namespace {
constexpr uint64_t kMiB = 1ULL << 20;
constexpr uint64_t kRequest = 225 * kMiB;
constexpr uint64_t kWeights = 64 * kMiB;
std::barrier paused(2);
thread_local bool sampling = false;
int calls = 0;

bool Observe(uint64_t bytes) {
  const bool fits = q4t::runtime::CanAllocateOptionalMemory(bytes);
  if (sampling && ++calls == 1) {
    assert(fits);
    paused.arrive_and_wait();
    paused.arrive_and_wait();
  }
  return fits;
}
uint64_t Current(const char* file) {
  uint64_t bytes = 0;
  std::ifstream in(file);
  in >> bytes;
  assert(in && bytes);
  return bytes;
}
}  // namespace

int main(int argc, char** argv) {
  using namespace q4t::server;
  assert(argc == 3 && getuid() > 0 && geteuid() == getuid());
  const std::string mode(argv[1]);
  const bool check = mode == "metadata";
  const bool retain = mode != "transient";
  OptionalMemoryBudget shared(Observe);
  HttpBodyBudget realtime(8ULL << 30, shared);
  OptionalMemoryLease upload(shared);
  std::optional<OptionalMemoryLease> temporary;
  if (check) {
    assert(upload.Acquire(kRequest));
    temporary.emplace(shared);
    assert(temporary->Acquire(0));
  }
  const auto previous = shared.Used();
  const auto before = Current(argv[2]);
  bool admitted = false;
  std::thread client([&] {
    HttpBodyLease websocket(realtime);
    sampling = true;
    admitted = check ? upload.CheckStaging(kRequest)
                     : websocket.Acquire(kRequest);
  });
  paused.arrive_and_wait();
  if (!check) {
    temporary.emplace(shared);
    assert(temporary->Acquire(kWeights));
  }
  // Dirty these pages and retain them after releasing the loading claim.
  std::vector<unsigned char> resident(kWeights, 0x31);
  const auto peak = Current(argv[2]);
  temporary.reset();
  if (!retain) std::vector<unsigned char>().swap(resident);
  assert(shared.Used() == previous);
  const auto after = Current(argv[2]);
  const auto needs = kRequest + OptionalMemoryBudget::kMargin;
  const bool fresh = q4t::runtime::CanAllocateOptionalMemory(needs);
  paused.arrive_and_wait();
  client.join();
  assert(fresh == !retain && !realtime.Used() && shared.Used() == previous);
  if (retain) assert(resident.back() == 0x31);
  std::vector<unsigned char>().swap(resident);
  HttpBodyLease retry(realtime);
  const bool recovered = check ? upload.CheckStaging(kRequest)
                               : retry.Acquire(kRequest);
  assert(recovered);
  std::printf("%d %d %lu %lu %lu %lu %lu %d %d %d %d\n", getpid(), getuid(),
              previous, before, peak, after, needs, fresh, admitted, calls,
              recovered);
}
