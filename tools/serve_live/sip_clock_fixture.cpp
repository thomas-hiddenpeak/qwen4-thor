// Isolated carrier test only. Advance C++ owner deadlines without changing
// system clocks, GStreamer pacing, TLS validation time, or the Q4T binary.
#include <fcntl.h>
#include <time.h>
#include <unistd.h>

#include <chrono>
#include <cstdint>
#include <cstdlib>

std::chrono::steady_clock::time_point
std::chrono::steady_clock::now() noexcept {
  static const int clock_file = open(std::getenv("Q4T_TEST_SIP_CLOCK"),
                                     O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
  int64_t offset = 0;
  timespec current{};
  if (clock_file < 0 ||
      pread(clock_file, &offset, sizeof(offset), 0) != sizeof(offset) ||
      offset < 0 || offset > 8000 || clock_gettime(CLOCK_MONOTONIC, &current))
    _exit(125);
  return time_point(seconds(current.tv_sec + offset) +
                    nanoseconds(current.tv_nsec));
}
