#include "sip_child.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <array>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <mutex>
#include <thread>
#include <utility>

#include "q4t/server/http_connection.h"

namespace q4t::server {
namespace {
using Clock = std::chrono::steady_clock;
// Each trunk can have a listener and a webhook publisher. Outbound calls
// cannot consume those slots. -1 denotes an active owner, >0 a child that
// has not yet exited after SIGKILL. Never spawn a thread during teardown.
constexpr size_t kIncoming = 2 * kMaxSipTrunks;
std::mutex slots_mutex;
struct Slot {
  pid_t pid = 0;
  LiveWorkerReservation reservation;
};
std::array<Slot, kIncoming + kRealtimeConnections> slots{};
std::atomic<bool> pending_reap{false};

void Sweep() {
  bool pending = false;
  for (auto& [pid, reservation] : slots) {
    if (pid <= 0) continue;
    const auto result = waitpid(pid, nullptr, WNOHANG);
    if (result == pid || (result < 0 && errno == ECHILD)) {
      pid = 0;
      reservation.reset();
    }
    pending |= pid > 0;
  }
  pending_reap.store(pending, std::memory_order_relaxed);
}

int Reserve(SipChild::Role role, LiveWorkerReservation reservation) {
  const std::lock_guard lock(slots_mutex);
  Sweep();
  const bool dial = role == SipChild::Role::kOutbound;
  const size_t end = dial ? slots.size() : kIncoming;
  for (size_t i = dial ? kIncoming : 0; i < end; ++i) {
    if (!slots[i].pid) {
      slots[i] = {-1, std::move(reservation)};
      return static_cast<int>(i);
    }
  }
  return -1;
}

bool Reaped(pid_t pid, Clock::time_point deadline) {
  do {
    int result = waitpid(pid, nullptr, WNOHANG);
    if (result == pid || (result < 0 && errno == ECHILD)) return true;
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  } while (Clock::now() < deadline);
  return false;
}
}  // namespace

SipChild::~SipChild() { Stop(); }

void SipChild::ReapRetired() {
  if (!pending_reap.load(std::memory_order_relaxed)) return;
  const std::unique_lock lock(slots_mutex, std::try_to_lock);
  if (lock.owns_lock()) Sweep();
}

bool SipChild::Exited() {
  if (pid_ <= 0) return true;
  const auto result = waitpid(pid_, nullptr, WNOHANG);
  if (result != pid_ && !(result < 0 && errno == ECHILD)) return false;
  pid_ = -1;
  return true;
}

bool SipChild::Stop() {
  CloseChannel();
  if (slot_ < 0) return true;
  pid_t pending = 0;
  if (pid_ > 0 &&
      !Reaped(pid_, Clock::now() + std::chrono::milliseconds(150))) {
    kill(pid_, SIGKILL);
    if (!Reaped(pid_, Clock::now() + std::chrono::milliseconds(350)))
      pending = pid_;
  }
  const std::lock_guard lock(slots_mutex);
  slots[slot_].pid = pending;
  if (pending) {
    pending_reap.store(true, std::memory_order_relaxed);
  } else {
    slots[slot_].reservation.reset();
  }
  slot_ = -1;
  pid_ = -1;
  return pending == 0;
}

void SipChild::CloseChannel() {
  if (fd_ >= 0) close(fd_);
  fd_ = -1;
}

bool SipChild::Send(const std::string& message) const {
  ssize_t n;
  do {
    n = send(fd_, message.data(), message.size(), MSG_DONTWAIT | MSG_NOSIGNAL);
  } while (n < 0 && errno == EINTR);
  return n == static_cast<ssize_t>(message.size());
}

bool SipChild::Ready(const std::string& expected, std::stop_token stop) {
  pollfd event{fd_, POLLIN, 0};
  const auto until = Clock::now() + std::chrono::seconds(3);
  while (!stop.stop_requested() && Clock::now() < until) {
    const int result = poll(&event, 1, 50);
    if (!result) continue;
    if (result < 0 && errno == EINTR) continue;
    if (result <= 0) return false;
    char bytes[256];
    auto n = recv(fd_, bytes, sizeof(bytes), MSG_DONTWAIT | MSG_TRUNC);
    if (n <= 0 || size_t(n) > sizeof(bytes)) return false;
    const auto value = std::string_view(bytes, n);
    return value == expected;
  }
  return false;
}

bool SipChild::Start(const std::string& program, std::vector<std::string> args,
                     int webhook_fd, Role role,
                     LiveWorkerReservation reservation) {
  if (slot_ >= 0) return false;
  struct sigaction disposition {};
  if (sigaction(SIGCHLD, nullptr, &disposition) ||
      disposition.sa_handler != SIG_DFL ||
      (disposition.sa_flags & SA_NOCLDWAIT))
    return false;
  std::vector<char*> argv{const_cast<char*>(program.c_str())};
  for (auto& value : args) argv.push_back(value.data());
  argv.push_back(nullptr);
  slot_ = Reserve(role, std::move(reservation));
  if (slot_ < 0) return false;
  const auto failed = [this] {
    Stop();
    return false;
  };
  int pair[2];
  if (socketpair(AF_UNIX, SOCK_CLOEXEC | SOCK_SEQPACKET, 0, pair))
    return failed();
  fd_ = pair[0];
  const int child = fcntl(pair[1], F_DUPFD_CLOEXEC, 5);
  close(pair[1]);
  if (child < 0) return failed();
  const int hook = webhook_fd < 0 ? -1 : fcntl(webhook_fd, F_DUPFD_CLOEXEC, 5);
  posix_spawn_file_actions_t actions;
  int error = posix_spawn_file_actions_init(&actions);
  if (!error) {
    error = posix_spawn_file_actions_adddup2(&actions, child, 3);
    if (!error && webhook_fd >= 0)
      error = hook < 0 ? EBADF
                       : posix_spawn_file_actions_adddup2(&actions, hook, 4);
    if (!error)
      error =
          posix_spawn_file_actions_addclosefrom_np(&actions, hook >= 0 ? 5 : 4);
    if (!error) {
      char locale[] = "LC_ALL=C", allocator[] = "MALLOC_ARENA_MAX=2";
      char devices[] = "CUDA_VISIBLE_DEVICES=";
      char* env[] = {locale, allocator, devices, nullptr};
      pid_t pid;
      error = posix_spawn(&pid, program.c_str(), &actions, nullptr, argv.data(),
                          env);
      if (!error) pid_ = pid;
    }
    posix_spawn_file_actions_destroy(&actions);
  }
  if (hook >= 0) close(hook);
  close(child);
  if (error) return failed();
  return true;
}
}  // namespace q4t::server
