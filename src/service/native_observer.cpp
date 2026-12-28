// One bounded, disposable NVML client. Never load the driver in the Guardian,
// controller, journal, or CLI. A missing header/library is unknown visibility.
#include "native_state.h"

#include <dlfcn.h>
#include <cstdlib>
#include <unistd.h>
#if __has_include(<nvml.h>)
#include <nvml.h>
#endif

namespace q4t::service::native {
int ObserveDevice() {
  const auto* fd = std::getenv("Q4T_LEASE_FD");
  const auto* path = std::getenv("Q4T_LEASE_PATH");
  if (!fd || !path || !CheckInheritedLease(Number(fd, 1'000'000), path).ok())
    return kUnknown;
#if __has_include(<nvml.h>)
  void* lib = dlopen("libnvidia-ml.so.1", RTLD_NOW | RTLD_LOCAL);
  if (!lib) return kUnknown;
  const auto init =
      reinterpret_cast<decltype(&nvmlInit_v2)>(dlsym(lib, "nvmlInit_v2"));
  const auto count = reinterpret_cast<decltype(&nvmlDeviceGetCount_v2)>(
      dlsym(lib, "nvmlDeviceGetCount_v2"));
  const auto handle =
      reinterpret_cast<decltype(&nvmlDeviceGetHandleByIndex_v2)>(
          dlsym(lib, "nvmlDeviceGetHandleByIndex_v2"));
  const auto query =
      reinterpret_cast<decltype(&nvmlDeviceGetComputeRunningProcesses_v3)>(
          dlsym(lib, "nvmlDeviceGetComputeRunningProcesses_v3"));
  const auto shutdown =
      reinterpret_cast<decltype(&nvmlShutdown)>(dlsym(lib, "nvmlShutdown"));
  if (!init || !count || !handle || !query || !shutdown) return kUnknown;
  auto valid = [](nvmlReturn_t code) {
    // Match tools/serve_service/nvml_policy.py. Preserve a positive fault even
    // if a subsequent shutdown would hang or fail.
    switch (static_cast<int>(code)) {
      case 8:
      case 11:
      case 14:
      case 15:
      case 16:
      case 28:
        _exit(kDeviceFault);
      default:
        return code == NVML_SUCCESS;
    }
  };
  if (!valid(init())) return kUnknown;
  unsigned devices = 0;
  int result = kIdle;
  if (!valid(count(&devices)) || !devices || devices > 32)
    result = kUnknown;
  else
    for (unsigned i = 0; i < devices; ++i) {
      nvmlDevice_t device{};
      unsigned processes = 0;
      if (!valid(handle(i, &device))) {
        result = kUnknown;
        break;
      }
      auto status = query(device, &processes, nullptr);
      if (status == NVML_ERROR_INSUFFICIENT_SIZE && processes > 0)
        result = kBusy;
      else if (!valid(status) || processes) {
        result = kUnknown;
        break;
      }
    }
  return valid(shutdown()) ? result : kUnknown;
#else
  return kUnknown;
#endif
}
}  // namespace q4t::service::native
