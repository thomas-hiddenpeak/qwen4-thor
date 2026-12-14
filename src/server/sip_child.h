#pragma once

#include <sys/types.h>

#include <stop_token>
#include <string>
#include <vector>

#include "q4t/server/auxiliary_resources.h"

namespace q4t::server {

inline constexpr size_t kMaxSipTrunks = 8;

// Direct, unreaped child is the only process this owner may terminate.
class SipChild {
 public:
  enum class Role { kListener, kOutbound };
  ~SipChild();
  SipChild() = default;
  SipChild(const SipChild&) = delete;
  SipChild& operator=(const SipChild&) = delete;
  bool Start(const std::string& program, std::vector<std::string> args,
             int webhook_fd = -1, Role role = Role::kListener,
             LiveWorkerReservation reservation = {});
  bool Ready(const std::string& expected, std::stop_token stop = {});
  bool Send(const std::string& message) const;
  int Fd() const { return fd_; }
  void CloseChannel();
  bool Exited();
  // False prevents recovery from overlapping an unconfirmed previous owner.
  bool Stop();
  static void ReapRetired();

 private:
  int slot_ = -1;
  int fd_ = -1;
  pid_t pid_ = -1;
};
}  // namespace q4t::server
