#include "native_policy_reader.h"

#include "native_limits.h"

#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <sys/inotify.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cstring>
#include <string_view>

namespace q4t::service::native {
namespace {
using namespace std::chrono_literals;
constexpr int kSeals = F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_WRITE | F_SEAL_SEAL;
}  // namespace

int PolicyReaderMain(char** argv, bool limits) {
  try {
    const auto parent = pid_t(native::Number(argv[2], INT32_MAX));
    const std::string id = argv[3];
    Check(prctl(PR_SET_PDEATHSIG, SIGKILL) == 0 && parent > 1 &&
              getppid() == parent && native::AccessUuid(id) &&
              fcntl(3, F_GET_SEALS) == 0,
          "bad access reader");
    // Preserve a single-reader bound across gateway deaths, even if a disk
    // operation has not returned after a kill request.
    OwnedFd lease(socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0));
    const auto name = (limits ? "q4t-limits-reader-" : "q4t-access-reader-") +
                      std::to_string(geteuid()) + "-" + id;
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    Check(name.size() < sizeof(address.sun_path), "bad reader lease");
    std::memcpy(address.sun_path + 1, name.data(), name.size());
    Check(bind(lease.Get(), reinterpret_cast<sockaddr*>(&address),
               offsetof(sockaddr_un, sun_path) + 1 + name.size()) == 0,
          "access reader busy");
    const auto s = native::Load(argv[4]);
    Check(s.id == id && s.access_id == argv[5] && s.ingress_sha256 == argv[6] &&
              (limits ? s.guardian_hash : s.ingress_binary_hash) ==
                  native::Hash("/proc/self/exe"),
          "access state changed");
    const auto bytes =
        limits ? ReadLimitsSnapshot(s) : EncodeAccess(ReadAccess(s));
    return write(3, bytes.data(), bytes.size()) == ssize_t(bytes.size()) &&
                   fcntl(3, F_ADD_SEALS, kSeals) == 0
               ? 0
               : 1;
  } catch (const std::exception&) {
    return 1;
  }
}

PolicyReader::~PolicyReader() {
  if (child_ > 0 && !killed_ && process_.Get() >= 0)
    SignalProcess(process_.Get(), SIGKILL);
}

void PolicyReader::Watch(const Settings& settings) {
  // Arm before reading so a concurrent commit cannot fall between startup
  // and observation. Only the bootstrap path may do synchronous state I/O.
  watch_ = OwnedFd(inotify_init1(IN_CLOEXEC | IN_NONBLOCK));
  if (watch_.Get() >= 0 &&
      inotify_add_watch(watch_.Get(), settings.directory.c_str(),
                        IN_MOVED_TO | IN_CLOSE_WRITE | IN_DELETE | IN_ATTRIB |
                            IN_MOVE_SELF | IN_DELETE_SELF) < 0)
    watch_.Reset();
  due_ = Clock::now() + 5s;
}
void PolicyReader::Changes() {
  if (watch_.Get() < 0) {
    if (Clock::now() >= due_) {
      pending_ = true;
      due_ = Clock::now() + 5s;
    }
    return;
  }
  alignas(inotify_event) char bytes[8192];
  auto n = read(watch_.Get(), bytes, sizeof(bytes));
  if (n < 0 && errno != EINTR && errno != EAGAIN) watch_.Reset();
  for (ssize_t i = 0; i < n;) {
    const auto& event = *reinterpret_cast<const inotify_event*>(bytes + i);
    if (event.mask & (IN_IGNORED | IN_MOVE_SELF | IN_DELETE_SELF))
      watch_.Reset();
    if ((event.mask & IN_Q_OVERFLOW) ||
        (event.len &&
         std::string_view(event.name) ==
             (limits_ ? "native-limits.json" : "native-access.json")))
      pending_ = true;
    i += sizeof(event) + event.len;
  }
}

void PolicyReader::Retry() {
  pending_ = true;
  if (++failures_ >= 3) {
    retry_ = Clock::now() + 60s;
    failures_ = 0;
  } else {
    retry_ = Clock::now() + 300ms;
  }
}

void PolicyReader::Start(const native::Settings& s) {
  data_ = OwnedFd(memfd_create("q4t-access", MFD_CLOEXEC | MFD_ALLOW_SEALING));
  OwnedFd inherited(fcntl(data_.Get(), F_DUPFD_CLOEXEC, 4));
  std::string parent = std::to_string(getpid()), id = s.id, dir = s.directory;
  char exe[] = "/proc/self/exe";
  std::string option =
      limits_ ? "--native-limits-reader" : "--native-access-reader";
  std::string identity = s.access_id, pin = s.ingress_sha256;
  char* args[] = {exe,        option.data(),   parent.data(), id.data(),
                  dir.data(), identity.data(), pin.data(),    nullptr};
  char* env[] = {nullptr};
  posix_spawn_file_actions_t actions;
  if (inherited.Get() < 0 || posix_spawn_file_actions_init(&actions) != 0) {
    Retry();
    return;
  }
  int error = posix_spawn_file_actions_adddup2(&actions, inherited.Get(), 3);
  if (!error) error = posix_spawn_file_actions_addclosefrom_np(&actions, 4);
  pid_t pid = -1;
  if (!error) error = posix_spawn(&pid, exe, &actions, nullptr, args, env);
  posix_spawn_file_actions_destroy(&actions);
  if (error) {
    Retry();
    return;
  }
  child_ = pid;
  killed_ = false;
  pending_ = false;
  process_.Reset();
  // Only this main loop ever waits for this direct child. It cannot be
  // recycled until waitpid confirms termination.
  process_.Reset(static_cast<int>(syscall(SYS_pidfd_open, pid, 0)));
  deadline_ = Clock::now() + 2s;
}

bool PolicyReader::Finish(std::string& output, int status) {
  if (killed_ || !WIFEXITED(status) || WEXITSTATUS(status) != 0 ||
      fcntl(data_.Get(), F_GET_SEALS) != kSeals)
    return false;
  auto size = lseek(data_.Get(), 0, SEEK_END);
  if (size <= 0 || size_t(size) > ingress::kAccessPolicyBytes) return false;
  std::string bytes(size, '\0');
  if (pread(data_.Get(), bytes.data(), bytes.size(), 0) != size) return false;
  output = std::move(bytes);
  return true;
}
std::string PolicyReader::Poll(const Settings& s) {
  std::string output;
  Changes();
  if (child_ > 0) {
    int status = 0;
    const auto pid = waitpid(child_, &status, WNOHANG);
    if (pid == child_) {
      child_ = -1;
      process_.Reset();
      if (Finish(output, status))
        failures_ = 0;
      else
        Retry();
      data_.Reset();
    } else if (pid == 0 && !killed_ && Clock::now() >= deadline_) {
      killed_ = true;
      if (process_.Get() >= 0)
        SignalProcess(process_.Get(), SIGKILL);
      else
        kill(child_, SIGKILL);  // waitpid just confirmed a live direct child.
    }
  }
  if (child_ < 0 && pending_ && Clock::now() >= retry_) Start(s);
  return output;
}
}  // namespace q4t::service::native
