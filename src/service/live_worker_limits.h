#pragma once

#include <fcntl.h>
#include <malloc.h>
#include <sys/resource.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <charconv>
#include <cstdlib>
#include <string_view>

namespace q4t::service {

// Per-process virtual address space, including libraries, allocator arenas
// and thread stacks. These are not physical memory reservations.
inline constexpr rlim_t kSipSignalingAddressSpace = 256ULL << 20;
inline constexpr rlim_t kLiveMediaAddressSpace = 512ULL << 20;

// Only call in a standalone worker, before initialization or reading a
// packet. Never relax a stricter limit inherited from the deployment.
inline bool LimitLiveWorker(rlim_t ceiling) {
  rlimit limit{};
  if (getrlimit(RLIMIT_AS, &limit)) return false;
  limit.rlim_cur = std::min(limit.rlim_cur, ceiling);
  limit.rlim_max = std::min(limit.rlim_max, ceiling);
  const rlimit no_core{};
  if (setrlimit(RLIMIT_CORE, &no_core) || setrlimit(RLIMIT_AS, &limit))
    return false;

  // RLIMIT_AS alone does not remove already mapped ELF segments. Check
  // the starting size without allocating a stdio buffer near the limit.
  const int fd = open("/proc/self/statm", O_RDONLY | O_CLOEXEC);
  if (fd < 0) return false;
  char buffer[64];
  ssize_t size;
  do {
    size = read(fd, buffer, sizeof(buffer));
  } while (size < 0 && errno == EINTR);
  close(fd);
  if (size <= 0) return false;
  unsigned long pages = 0;
  const auto end = buffer + size;
  const auto parsed = std::from_chars(buffer, end, pages);
  const auto page_size = sysconf(_SC_PAGESIZE);
  return parsed.ec == std::errc{} && parsed.ptr != end &&
         *parsed.ptr == ' ' && pages > 0 && page_size > 0 &&
         pages <= limit.rlim_cur / static_cast<rlim_t>(page_size);
}

inline bool LimitLiveMediaWorker() {
  // Standalone launches lack the parent's MALLOC_ARENA_MAX=2. Additional
  // per-thread glibc arenas can crowd out codec mappings and thread stacks.
  const char* arenas = std::getenv("MALLOC_ARENA_MAX");
  const int count = arenas && std::string_view(arenas) == "1" ? 1 : 2;
  return mallopt(M_ARENA_MAX, count) != 0 &&
         LimitLiveWorker(kLiveMediaAddressSpace);
}

}  // namespace q4t::service
