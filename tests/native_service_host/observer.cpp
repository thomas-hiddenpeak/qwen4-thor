#include "native_state.h"
#include "q4t/runtime/system_memory.h"

#include <unistd.h>

#include <filesystem>
#include <fstream>

namespace q4t::service::native {
runtime::SystemMemory FixtureMemory(const std::string& directory) {
  const auto file = std::filesystem::path(directory) / "fixture-memory";
  std::string mode;
  std::ifstream(file) >> mode;
  if (mode == "stall") {
    std::ofstream(file.parent_path() / "sampler-stalls", std::ios::app) << "1";
    while (std::filesystem::exists(file)) usleep(20'000);
    // This sample was already in flight before the loss of observations.
    mode = "low";
  }
  if (mode == "unknown") return {};
  return runtime::ParseSystemMemory("MemTotal: 16777216 kB\nMemAvailable: " +
                                    std::string(mode == "recovered" ? "6291456"
                                                : mode == "low"     ? "1048575"
                                                : mode == "critical-edge"
                                                    ? "1048576"
                                                : mode == "tight" ? "4194303"
                                                                  : "4194304") +
                                    " kB\n");
}

// Give the device fixture a bounded window after permit validation and
// before the model barrier rechecks the resource. Never in the real build.
void FixtureBeforeEntry(const std::string& directory) {
  const auto root = std::filesystem::path(directory);
  const auto block = root / "hold-entry";
  if (!std::filesystem::exists(block)) return;
  std::ofstream(root / "entry-waiting") << "permit";
  for (int count = 0; count < 1000 && std::filesystem::exists(block); ++count)
    usleep(1000);
  Check(!std::filesystem::exists(block), "fixture did not release model");
}

int ObserveDevice() {
  auto path = std::filesystem::path(std::getenv("Q4T_LEASE_PATH"));
  std::string mode;
  std::ifstream(path.parent_path() / "visibility") >> mode;
  if (mode == "lost") return kDeviceFault;
  if (mode == "unknown") return kUnknown;
  if (mode == "busy") return kBusy;
  return kIdle;
}
}  // namespace q4t::service::native
