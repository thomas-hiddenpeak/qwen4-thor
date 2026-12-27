// Manual L2 fault injector for a disposable operator process only.
// Never linked into any production binary or used during model execution.
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace {
void Interrupt(const char* name, const char* position) {
  static int seen = 0;
  const auto* file = std::getenv("Q4T_TEST_PUBLISH_FILE");
  const auto* when = std::getenv("Q4T_TEST_PUBLISH_EDGE");
  const auto* number = std::getenv("Q4T_TEST_PUBLISH_COUNT");
  if (file && when && number && !std::strcmp(name, file) &&
      !std::strcmp(when, position) && ++seen == std::atoi(number)) {
    _exit(75);
  }
}
}  // namespace

extern "C" int renameat2(int old_dir, const char* from, int dir, const char* to,
                         unsigned flags) noexcept {
  Interrupt(to, "before");
  const auto result = syscall(SYS_renameat2, old_dir, from, dir, to, flags);
  if (!result) Interrupt(to, "after");
  return static_cast<int>(result);
}

extern "C" int renameat(int old_dir, const char* from, int dir,
                        const char* to) noexcept {
  return renameat2(old_dir, from, dir, to, 0);
}

extern "C" int linkat(int old_dir, const char* from, int dir, const char* to,
                      int flags) noexcept {
  Interrupt(to, "before");
  const auto result = syscall(SYS_linkat, old_dir, from, dir, to, flags);
  if (!result) Interrupt(to, "after");
  return static_cast<int>(result);
}

// Model a bind mount with unchanged st_dev and a distinct mount ID.
// Never mount a filesystem or change the device namespace in this test.
extern "C" int statx(int dir, const char* name, int flags, unsigned mask,
                     struct statx* data) noexcept {
  const int result = syscall(SYS_statx, dir, name, flags, mask, data);
  const auto* fault = std::getenv("Q4T_TEST_PUBLISH_FILE");
  if (result || !fault || std::strcmp(fault, "distinct-mount") || *name ||
      !(mask & STATX_MNT_ID))
    return result;
  char path[64], target[4096];
  std::snprintf(path, sizeof(path), "/proc/self/fd/%d", dir);
  const auto size = readlink(path, target, sizeof(target) - 1);
  if (size > 0) {
    target[size] = 0;
    if (std::strstr(target, "/.q4t-publication/generations"))
      data->stx_mnt_id ^= 1;
  }
  return result;
}
