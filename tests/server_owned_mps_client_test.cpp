#include "q4t/server/owned_mps_client.h"

#include <fcntl.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#include <array>
#include <filesystem>
#include <span>

#include "q4t/test.h"

namespace {

using q4t::server::ReceiveOwnedMpsServer;
using q4t::service::OwnedFd;
constexpr std::string_view kBinding = "BOUND 98304 1";

bool Transfer(std::span<const int> fds, std::string_view text, OwnedFd* out) {
  int pair[2];
  if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) != 0)
    return false;
  OwnedFd sender(pair[0]), receiver(pair[1]);
  iovec data{const_cast<char*>(text.data()), text.size()};
  alignas(cmsghdr) char control[CMSG_SPACE(2 * sizeof(int))]{};
  msghdr msg{};
  msg.msg_iov = &data;
  msg.msg_iovlen = 1;
  if (!fds.empty()) {
    msg.msg_control = control;
    msg.msg_controllen = CMSG_SPACE(fds.size_bytes());
    auto* header = CMSG_FIRSTHDR(&msg);
    header->cmsg_level = SOL_SOCKET;
    header->cmsg_type = SCM_RIGHTS;
    header->cmsg_len = CMSG_LEN(fds.size_bytes());
    std::memcpy(CMSG_DATA(header), fds.data(), fds.size_bytes());
  }
  if (sendmsg(sender.Get(), &msg, MSG_NOSIGNAL) !=
      static_cast<ssize_t>(text.size()))
    return false;
  return ReceiveOwnedMpsServer(receiver.Get(), kBinding, out).ok();
}

auto FdCount() {
  return std::distance(std::filesystem::directory_iterator("/proc/self/fd"),
                       std::filesystem::directory_iterator{});
}

}  // namespace

Q4T_TEST(owned_mps_live_handle_survives_handoff_and_is_close_on_exec) {
  OwnedFd pidfd(syscall(SYS_pidfd_open, getpid(), 0));
  Q4T_CHECK(pidfd.Get() >= 0);
  OwnedFd bound;
  Q4T_CHECK(Transfer(std::array{pidfd.Get()}, kBinding, &bound));
  Q4T_CHECK(bound.Get() != pidfd.Get());
  pidfd.Reset();
  Q4T_CHECK((fcntl(bound.Get(), F_GETFD) & FD_CLOEXEC) != 0);
  bool exited = true;
  Q4T_CHECK(q4t::service::ProcessExited(bound.Get(), &exited).ok() && !exited);
  return true;
}

Q4T_TEST(owned_mps_binding_rejects_missing_wrong_extra_and_truncated_rights) {
  OwnedFd pidfd(syscall(SYS_pidfd_open, getpid(), 0));
  OwnedFd file(open("/dev/null", O_RDONLY | O_CLOEXEC));
  Q4T_CHECK(pidfd.Get() >= 0 && file.Get() >= 0);
  OwnedFd output;
  const auto before = FdCount();
  Q4T_CHECK(!Transfer({}, kBinding, &output));
  Q4T_CHECK(!Transfer(std::array{file.Get()}, kBinding, &output));
  Q4T_CHECK(!Transfer(std::array{pidfd.Get(), pidfd.Get()}, kBinding, &output));
  Q4T_CHECK(!Transfer(std::array{pidfd.Get()}, "BOUND 1024", &output));
  Q4T_CHECK(!Transfer(std::array{pidfd.Get()}, std::string(100, 'x'), &output));
  Q4T_CHECK(output.Get() == -1 && FdCount() == before);
  return true;
}

Q4T_TEST(owned_mps_dead_server_cannot_complete_startup_binding) {
  const pid_t child = fork();
  if (child == 0) _exit(0);
  Q4T_CHECK(child > 0);
  OwnedFd pidfd(syscall(SYS_pidfd_open, child, 0));
  int status = 0;
  Q4T_CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status));
  Q4T_CHECK(pidfd.Get() >= 0);
  OwnedFd output;
  Q4T_CHECK(!Transfer(std::array{pidfd.Get()}, kBinding, &output));
  Q4T_CHECK(output.Get() < 0);
  return true;
}
