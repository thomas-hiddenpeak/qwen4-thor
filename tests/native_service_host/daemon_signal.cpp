// Test-only link wrappers. Deliver signals only to the calling process.
// No role startup is permitted. The driver supplies a stale core revision.
#include "native_managed_owner.h"

#include <signal.h>
#include <unistd.h>

#include <filesystem>
#include <string_view>

namespace {
std::string_view window;
int report = -1;
bool detached = false;
void Inject(const char* name, int signum) {
  if (window != name) return;
  window = {};
  if (write(report, name, std::string_view(name).size()) < 0 ||
      raise(signum))
    _exit(80);
}
}  // namespace

extern "C" pid_t __real_fork();
extern "C" pid_t __wrap_fork() {
  Inject("fork", SIGINT);
  return __real_fork();
}
extern "C" pid_t __real_setsid();
extern "C" pid_t __wrap_setsid() {
  Inject("session", SIGHUP);
  const auto pid = __real_setsid();
  detached = pid > 0;
  return pid;
}
extern "C" int __real_sigprocmask(int, const sigset_t*, sigset_t*);
extern "C" int __wrap_sigprocmask(int how, const sigset_t* set,
                                   sigset_t* old) {
  const auto rc = __real_sigprocmask(how, set, old);
  if (!rc && detached && how == SIG_UNBLOCK) Inject("owner", SIGTERM);
  return rc;
}
int main(int argc, char** argv) {
  namespace n = q4t::service::native;
  if (argc != 14 || std::string_view(argv[1]) != "--managed-resume-daemon" ||
      std::string_view(argv[9]) != "0" ||
      !std::string_view(argv[2]).contains("/.q4t-work/") ||
      !std::filesystem::exists(std::filesystem::path(argv[2]) / "test-only"))
    return 2;
  window = argv[12];
  report = n::Number(argv[13], 1'000'000);
  if (report < 3) return 2;
  try {
    return n::managed::Supervise(argc - 2, argv);
  } catch (const std::exception&) {
    return 1;
  }
}
