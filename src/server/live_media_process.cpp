#include "q4t/server/live_media_process.h"

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/socket.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <mutex>
#include <thread>
#include <vector>

#include "object_protocol.h"

namespace q4t::server {
namespace {
using Clock = std::chrono::steady_clock;
using namespace object_detail;
// A child stuck in kernel teardown retains its slot until waitpid confirms
// exit. Only our own direct children can occupy these entries.
std::mutex slots_mutex;
struct Slot {
  pid_t pid = 0;
  LiveWorkerReservation retired;
};
std::array<Slot, 4> slots{};
std::atomic<bool> pending_reap{false};

// Called under slots_mutex. Sweep all deferred PIDs before choosing a free
// slot so a low-numbered vacancy cannot mask a later worker indefinitely.
void Sweep() {
  bool pending = false;
  for (auto& [pid, retired] : slots) {
    if (pid <= 0) continue;
    const auto result = waitpid(pid, nullptr, WNOHANG);
    if (result == pid || (result < 0 && errno == ECHILD)) {
      pid = 0;
      retired.reset();
    }
    pending |= pid > 0;
  }
  pending_reap.store(pending, std::memory_order_relaxed);
}

int Reserve() {
  std::lock_guard lock(slots_mutex);
  Sweep();
  for (size_t i = 0; i < slots.size(); ++i) {
    if (slots[i].pid == 0) {
      slots[i].pid = -1;
      return static_cast<int>(i);
    }
  }
  return -1;
}

bool Reaped(pid_t pid, Clock::time_point deadline) {
  do {
    const auto result = waitpid(pid, nullptr, WNOHANG);
    if (result == pid || (result < 0 && errno == ECHILD)) return true;
    if (result < 0 && errno != EINTR) return false;
    std::this_thread::sleep_for(std::chrono::milliseconds(2));
  } while (Clock::now() < deadline);
  return false;
}
ObjectReply Unavailable() {
  return Error(503, "live_media_unavailable", "Media worker unavailable");
}
}  // namespace

void LiveMediaProcess::ReapRetired() {
  if (!pending_reap.load(std::memory_order_relaxed)) return;
  const std::unique_lock lock(slots_mutex, std::try_to_lock);
  if (lock.owns_lock()) Sweep();
}

LiveMediaProcess::~LiveMediaProcess() {
  if (fd_ >= 0) close(fd_);
  if (pid_ > 0 &&
      !Reaped(pid_, Clock::now() + std::chrono::milliseconds(250))) {
    // No other code reaps our owned pid, which cannot have been recycled.
    kill(pid_, SIGKILL);
    if (Reaped(pid_, Clock::now() + std::chrono::milliseconds(250))) pid_ = -1;
  } else {
    pid_ = -1;
  }
  if (slot_ >= 0) {
    std::lock_guard lock(slots_mutex);
    slots[slot_].pid = std::max(0, pid_);
    if (pid_ > 0) {
      slots[slot_].retired = std::move(reservation_);
      pending_reap.store(true, std::memory_order_relaxed);
    }
  }
}

bool LiveMediaProcess::Send(char type, std::string_view payload) {
  if (fd_ < 0 || payload.size() >= buffer_.size()) return false;
  iovec parts[] = {{&type, 1},
                   {const_cast<char*>(payload.data()), payload.size()}};
  msghdr msg{};
  msg.msg_iov = parts;
  msg.msg_iovlen = payload.empty() ? 1 : 2;
  return sendmsg(fd_, &msg, MSG_NOSIGNAL | MSG_DONTWAIT) ==
         static_cast<ssize_t>(payload.size() + 1);
}

bool LiveMediaProcess::ActivateSip(const std::function<bool()>& cancelled) {
  if (!Send('G', {})) return false;
  const auto deadline = Clock::now() + std::chrono::seconds(2);
  while (Clock::now() < deadline && !cancelled()) {
    char type;
    std::string_view payload;
    const auto read = Receive(&type, &payload);
    if (read == Read::kClosed) return false;
    if (read == Read::kPacket) return type == 'V' && payload.empty();
    pollfd event{fd_, POLLIN, 0};
    if (poll(&event, 1, 25) < 0 && errno != EINTR) return false;
  }
  return false;
}

bool LiveMediaProcess::Drain(std::stop_token stop) {
  const auto deadline = Clock::now() + kDrainTimeout;
  bool requested = false;
  while (!stop.stop_requested() && Clock::now() < deadline) {
    if (!requested) requested = Send('X', {});
    // Keep the duplex socket open: in-flight PCM or SCTP callbacks may still
    // write to us before the worker acknowledges the final transport drain.
    char type;
    std::string_view payload;
    switch (Receive(&type, &payload)) {
      case Read::kClosed:
        return false;
      case Read::kPacket:
        if (type == 'X') return requested && payload.empty();
        if (type == 'E') return false;
        continue;
      case Read::kPending:
        break;
    }
    pollfd event{fd_, POLLIN, 0};
    if (poll(&event, 1, 5) < 0 && errno != EINTR) return false;
  }
  return false;
}

LiveMediaProcess::Read LiveMediaProcess::Receive(char* type,
                                                 std::string_view* payload) {
  const auto n =
      recv(fd_, buffer_.data(), buffer_.size(), MSG_DONTWAIT | MSG_TRUNC);
  if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR))
    return Read::kPending;
  if (n <= 0 || static_cast<size_t>(n) > buffer_.size()) return Read::kClosed;
  *type = buffer_[0];
  *payload = {buffer_.data() + 1, static_cast<size_t>(n - 1)};
  return Read::kPacket;
}

ObjectReply LiveMediaProcess::Negotiate(std::string_view offer,
                                        const std::string& address,
                                        const std::function<bool()>& cancelled,
                                        std::string* answer,
                                        const std::string* sip_peer,
                                        const std::string& worker_sha256,
                                        bool outbound) {
  if (offer.empty() || offer.size() >= buffer_.size() ||
      offer.find('\0') != offer.npos)
    return Error(400, "live_invalid_sdp", "Invalid media session description");
  if (!answer || !cancelled) return Unavailable();
  auto reply = Launch(address, sip_peer, worker_sha256, outbound);
  if (!reply.ok()) return reply;
  if (!Send('O', offer)) return Unavailable();
  return WaitDescription('A', cancelled, answer);
}

ObjectReply LiveMediaProcess::OfferSip(const std::string& address,
                                       const std::function<bool()>& cancelled,
                                       std::string* offer,
                                       const std::string& worker_sha256) {
  if (!offer || !cancelled) return Unavailable();
  const std::string mode = "offer";
  auto reply = Launch(address, &mode, worker_sha256, false);
  if (!reply.ok()) return reply;
  return WaitDescription('O', cancelled, offer);
}

ObjectReply LiveMediaProcess::CompleteSip(
    const std::string& peer, std::string_view description, bool remote_offer,
    const std::function<bool()>& cancelled, std::string* answer) {
  if (!cancelled || !answer || description.empty() ||
      description.contains('\0') || peer.empty() || peer.contains('\n'))
    return Unavailable();
  std::string packet;
  packet.reserve(peer.size() + 1 + description.size());
  packet.append(peer).append("\n").append(description);
  const bool sent = Send(remote_offer ? 'O' : 'A', packet);
  explicit_bzero(packet.data(), packet.size());
  if (!sent) return Unavailable();
  return WaitDescription(remote_offer ? 'A' : 'S', cancelled, answer);
}

ObjectReply LiveMediaProcess::Launch(const std::string& address,
                                     const std::string* sip_peer,
                                     const std::string& worker_sha256,
                                     bool outbound) {
  if (slot_ >= 0 || worker_sha256 == "none") return Unavailable();
  struct sigaction disposition {};
  if (sigaction(SIGCHLD, nullptr, &disposition) ||
      disposition.sa_handler != SIG_DFL ||
      (disposition.sa_flags & SA_NOCLDWAIT))
    return Unavailable();
  slot_ = Reserve();
  if (slot_ < 0)
    return Error(429, "live_media_capacity", "Media sessions at capacity");
  std::error_code ec;
  const auto engine = std::filesystem::read_symlink("/proc/self/exe", ec);
  if (ec || !engine.is_absolute()) return Unavailable();
  std::string name = sip_peer ? "q4t-sip-media" : "q4t-live-webrtc";
  auto path = engine.parent_path() / name;
  int pair[2];
  if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair))
    return Unavailable();
  fd_ = pair[0];
  const int child = fcntl(pair[1], F_DUPFD_CLOEXEC, 4);
  close(pair[1]);
  if (child < 0) return Unavailable();
  posix_spawn_file_actions_t actions;
  if (posix_spawn_file_actions_init(&actions)) {
    close(child);
    return Unavailable();
  }
  int error = posix_spawn_file_actions_adddup2(&actions, child, 3);
  if (!error) error = posix_spawn_file_actions_addclosefrom_np(&actions, 4);
  std::vector<std::string> arguments;
  if (worker_sha256.empty()) {
    arguments.push_back(name);
  } else {
    path = engine;
    arguments = {engine.string(), "--live-worker-exec", name, worker_sha256};
  }
  arguments.insert(arguments.end(), {"3", address});
  if (sip_peer) {
    arguments.push_back(*sip_peer);
    if (outbound) arguments.emplace_back("outbound");
  }
  std::vector<char*> argv;
  for (auto& arg : arguments) argv.push_back(arg.data());
  argv.push_back(nullptr);
  // Only media-specific deployment settings reach this child; service keys,
  // TLS credentials and model-library loader settings are never inherited.
  std::vector<std::string> options{"LC_ALL=C", "MALLOC_ARENA_MAX=2",
                                   "CUDA_VISIBLE_DEVICES="};
  for (const auto* key :
       {"GST_PLUGIN_PATH_1_0", "GST_REGISTRY_1_0", "GST_REGISTRY_UPDATE"})
    if (const char* value = std::getenv(key); value && *value)
      options.emplace_back(std::string(key) + "=" + value);
  // An explicitly empty system path disables GStreamer's default search.
  if (const char* roots = std::getenv("GST_PLUGIN_SYSTEM_PATH_1_0"))
    options.emplace_back(std::string("GST_PLUGIN_SYSTEM_PATH_1_0=") + roots);
  std::vector<char*> env;
  for (auto& value : options) env.push_back(value.data());
  env.push_back(nullptr);
  pid_t pid = -1;
  if (!error)
    error =
        posix_spawn(&pid, path.c_str(), &actions, nullptr, argv.data(), env.data());
  posix_spawn_file_actions_destroy(&actions);
  close(child);
  if (error) return Unavailable();
  pid_ = pid;
  return {};
}

ObjectReply LiveMediaProcess::WaitDescription(
    char expected, const std::function<bool()>& cancelled,
    std::string* result) {
  const auto until = Clock::now() + std::chrono::seconds(15);
  while (Clock::now() < until && !cancelled()) {
    char type;
    std::string_view payload;
    switch (Receive(&type, &payload)) {
      case Read::kClosed:
        return Unavailable();
      case Read::kPacket:
        if (type == 'I')
          return Error(400, "live_invalid_sdp", "Unusable media offer");
        if (type != expected || (type == 'S') != payload.empty()) {
          explicit_bzero(buffer_.data(), payload.size() + 1);
          return Unavailable();
        }
        result->assign(payload);
        explicit_bzero(buffer_.data(), payload.size() + 1);
        return {};
      case Read::kPending:
        break;
    }
    pollfd socket_event{fd_, POLLIN, 0};
    if (poll(&socket_event, 1, 25) < 0 && errno != EINTR) return Unavailable();
  }
  return Unavailable();
}
}  // namespace q4t::server
