// Receive the exact kernel process handle pinned by the private MPS owner.
#pragma once

#include <sys/socket.h>

#include <cstring>
#include <string_view>
#include <utility>

#include "q4t/service/guardian_process.h"

namespace q4t::server {

inline Status ReceiveOwnedMpsServer(int socket, std::string_view expected,
                                    service::OwnedFd* server) {
  char reply[64];
  alignas(cmsghdr) char control[CMSG_SPACE(sizeof(int))]{};
  iovec data{reply, sizeof(reply)};
  msghdr message{};
  message.msg_iov = &data;
  message.msg_iovlen = 1;
  message.msg_control = control;
  // Padding in CMSG_SPACE could accommodate a second descriptor on Linux.
  // Limit delivery to one. The kernel closes truncated SCM_RIGHTS entries.
  message.msg_controllen = CMSG_LEN(sizeof(int));
  const auto count =
      recvmsg(socket, &message, MSG_TRUNC | MSG_DONTWAIT | MSG_CMSG_CLOEXEC);
  service::OwnedFd received;
  if (count >= 0) {
    const auto* header = CMSG_FIRSTHDR(&message);
    if (header && header->cmsg_level == SOL_SOCKET &&
        header->cmsg_type == SCM_RIGHTS &&
        header->cmsg_len == CMSG_LEN(sizeof(int))) {
      int fd;
      std::memcpy(&fd, CMSG_DATA(header), sizeof(fd));
      received.Reset(fd);
    }
  }
  bool exited = false;
  if (count <= 0 || static_cast<size_t>(count) > sizeof(reply) ||
      (message.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) ||
      std::string_view(reply, count) != expected || received.Get() < 0 ||
      !service::SignalProcess(received.Get(), 0).ok() ||
      !service::ProcessExited(received.Get(), &exited).ok() || exited) {
    return Status::Fail("owned CUDA MPS live server or limit unconfirmed");
  }
  *server = std::move(received);
  return {};
}

}  // namespace q4t::server
