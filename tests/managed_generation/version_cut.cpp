// Private, single-threaded supervisor tests only. Guard against spending a
// real attempt. Keep the installed acceptance file untouched throughout.
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <cerrno>
#include <cstdarg>
#include <cstdlib>
#include <cstring>

namespace {
bool activated = false;
bool withheld = false;
}  // namespace

extern "C" int renameat(int old_dir, const char* from, int dir,
                        const char* to) noexcept {
  if (!std::strcmp(to, "policy.json")) _exit(76);
  const bool core = !std::strcmp(to, "ledger.json");
  if (core && !std::getenv("Q4T_TEST_WITHHOLD")) _exit(75);
  const int rc = syscall(SYS_renameat, old_dir, from, dir, to);
  if (core && !rc) activated = true;
  return rc;
}

extern "C" int openat(int dir, const char* name, int flags, ...) {
  mode_t mode = 0;
  if (flags & O_CREAT || (flags & O_TMPFILE) == O_TMPFILE) {
    va_list args;
    va_start(args, flags);
    mode = va_arg(args, mode_t);
    va_end(args);
  }
  if (activated && !withheld) {
    struct stat expected{}, target{};
    const char* path = std::getenv("Q4T_TEST_WITHHOLD");
    if (path && !stat(path, &expected) && !fstatat(dir, name, &target, 0) &&
        target.st_dev == expected.st_dev && target.st_ino == expected.st_ino) {
      withheld = true;
      write(2, "withheld\n", 9);
      errno = ENOENT;
      return -1;
    }
  }
  return syscall(SYS_openat, dir, name, flags, mode);
}
