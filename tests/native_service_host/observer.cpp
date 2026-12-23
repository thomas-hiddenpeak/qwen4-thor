#include "native_state.h"

#include <filesystem>
#include <fstream>

namespace q4t::service::native {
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
