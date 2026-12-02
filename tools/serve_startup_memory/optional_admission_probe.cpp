// Inspect the actual auxiliary admission decision without allocating a model.
#include <cstdio>
#include <string_view>

#include "q4t/runtime/system_memory.h"

int main(int argc, char** argv) {
  if (argc == 2 && std::string_view(argv[1]) == "--wait-stdin") {
    if (std::getchar() != 'G') return 2;
  } else if (argc != 1) {
    return 2;
  }
  using namespace q4t::runtime;
  const auto host = ReadSystemMemory();
  if (!host.valid) return 1;
  // Two bounded requests distinguish an allowed small load from an oversized
  // one in the same process. Neither call allocates the requested payload.
  constexpr uint64_t small = 32ULL << 20;
  constexpr uint64_t large = 256ULL << 20;
  std::printf(
      "{\"host_small\":%s,\"host_large\":%s,\"optional_small\":%s,"
      "\"optional_large\":%s,\"host_available_bytes\":%llu}\n",
      host.CanAllocate(small) ? "true" : "false",
      host.CanAllocate(large) ? "true" : "false",
      CanAllocateOptionalMemory(small) ? "true" : "false",
      CanAllocateOptionalMemory(large) ? "true" : "false",
      static_cast<unsigned long long>(host.available_bytes));
}
