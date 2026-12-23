// Linux-wide estimates, not a reservation or a CUDA/cgroup allocation limit.
#pragma once

#include <cstdint>
#include <optional>
#include <string_view>

namespace q4t::runtime {

struct SystemMemory {
  bool valid = false;
  uint64_t total_bytes = 0;
  uint64_t available_bytes = 0;

  // Unknown and insufficient observations both decline speculative allocation.
  bool CanAllocate(uint64_t bytes) const {
    return valid && available_bytes >= bytes;
  }
};

// Strict, bounded /proc/meminfo parsing. Invalid observations contain no values.
SystemMemory ParseSystemMemory(std::string_view text);
SystemMemory ReadSystemMemory();

// Combine the host observation with visible cgroup v2 limits for optional
// work. A tight group declines only the requesting feature.
bool CanAllocateOptionalMemory(uint64_t bytes);

// The two inputs are the contents of /proc/self/cgroup and mountinfo. Return
// available bytes at the tightest visible ancestor, UINT64_MAX if unlimited,
// or no value if an applicable observation is unreadable or malformed.
std::optional<uint64_t> ReadCgroupMemoryHeadroom(std::string_view membership,
                                                std::string_view mountinfo);

}  // namespace q4t::runtime
