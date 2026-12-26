// Encode the model wire independently of the controller decoder.
#pragma once

#include <sys/stat.h>
#include <unistd.h>

#include <array>
#include <string>

#include "native_state.h"

namespace progress_fixture {
using namespace q4t::service;
using namespace q4t::service::native;
constexpr uint64_t kSecond = 1'000'000'000;
using Row = std::array<uint64_t, 12>;

inline std::string Packet(uint64_t sequence, uint64_t at, uint64_t controller,
                          uint64_t generation, const std::string& service,
                          const std::vector<Row>& rows, uint64_t successes = 0) {
  ProcessRecord self;
  struct stat ns {};
  Check(ReadProcess(getpid(), &self).ok() && !stat("/proc/self/ns/pid", &ns),
        "fixture identity");
  std::string bytes = "Q4TPR003";
  auto put = [&](uint64_t v) {
    for (int i = 0; i < 8; ++i) {
      bytes += static_cast<char>(v & 255);
      v >>= 8;
    }
  };
  for (auto n : std::array<uint64_t, 13>{
           sequence, at, 1, uint64_t(getpid()), self.identity.start_ticks,
           ns.st_ino, controller, generation, rows.size(), 0, rows.size(),
           successes, 0})
    put(n);
  bytes += SystemId("boot_id") + service;
  for (const auto& row : rows)
    for (auto n : row) put(n);
  return bytes;
}

inline Row Delayed(uint64_t origin) {
  Check(origin > 310 * kSecond, "delayed peer requires 310s of uptime");
  const auto start = origin - 310 * kSecond;
  return {1, origin - 30 * kSecond, 5, start, 0, start, 3, 1, start, 0, 0,
          start};
}
}  // namespace progress_fixture
