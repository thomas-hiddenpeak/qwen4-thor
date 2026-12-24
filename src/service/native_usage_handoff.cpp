#include "native_usage_handoff.h"

#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <string_view>

#include "native_access.h"
#include "q4t/server/client_policy.h"

namespace q4t::service::native {
namespace {
using profiles::Flag;
using profiles::Member;
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1'000'000'000;
constexpr auto kWait = "managed usage channel unavailable";
constexpr auto kInvalid = "invalid managed usage reply";
}  // namespace

bool ReceiveAdmin(int fd, Json& reply, size_t limit) {
  std::array<char, server::kClientPolicyBytes> bytes;
  const auto capacity = std::min(limit, bytes.size());
  iovec data{bytes.data(), capacity};
  msghdr msg{};
  msg.msg_iov = &data;
  msg.msg_iovlen = 1;
  const auto size = recvmsg(fd, &msg, MSG_DONTWAIT | MSG_TRUNC);
  if (size < 0 && (errno == EINTR || errno == EAGAIN)) return false;
  Check(size > 0 && size_t(size) <= capacity &&
            !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) &&
            w::Parse(std::string(bytes.data(), size), &reply).ok(),
        kInvalid);
  return true;
}

OwnedFd PinChild(ProcessIdentity owner) {
  OwnedFd process;
  ProcessRecord identity;
  bool dead = true;
  Check(owner.pid >= 2 && OpenProcess(owner, &process).ok() &&
            ReadProcess(owner.pid, &identity).ok() &&
            identity.identity == owner && identity.parent == getpid() &&
            ProcessExited(process.Get(), &dead).ok() && !dead,
        kWait);
  return process;
}

OwnedFd PinAdmin(const Settings& settings, ProcessIdentity owner,
                 uint64_t generation) {
  auto process = PinChild(owner);
  // A sibling (including a model for another service) must not consume
  // this generation. Recheck the endpoint on every subsequent request.
  OpenAdmin(settings, owner, generation);
  bool dead = true;
  Check(ProcessExited(process.Get(), &dead).ok() && !dead, kWait);
  return process;
}

void SendAdminBody(int fd, std::string_view bytes) {
  while (!bytes.empty()) {
    const size_t n = std::min<size_t>(bytes.size(), 16384);
    Check(send(fd, bytes.data(), n, MSG_DONTWAIT | MSG_NOSIGNAL) == ssize_t(n),
          kWait);
    bytes.remove_prefix(n);
  }
}

namespace managed_usage {
Handoff::Handoff(const std::string& path, const std::string& service, int root)
    : boot_(SystemId("boot_id")), journal_(path, service, root, boot_) {
  settings_.id = service;
}

void Handoff::Attach(uint64_t generation, ProcessIdentity owner,
                     uint64_t not_before, uint64_t now) {
  Check(process_.Get() < 0, kWait);
  auto process = PinAdmin(settings_, owner, generation);
  journal_.Attach(generation,
                  Object({{"pid", Unsigned(owner.pid)},
                          {"start_ticks", Unsigned(owner.start_ticks)},
                          {"boot_id", String(boot_)}}),
                  not_before, now);
  process_ = std::move(process);
  owner_ = owner;
  generation_ = generation;
  now_ = now;
  gate_ = not_before;
}

bool Handoff::Alive() const {
  bool dead = true;
  return process_.Get() >= 0 && ProcessExited(process_.Get(), &dead).ok() &&
         !dead;
}

bool Handoff::Ready() const { return restored_ && !freezing_ && Alive(); }

bool Handoff::Freeze() {
  if (!Ready()) return false;
  freezing_ = true;
  retry_ = 0;
  return true;
}

void Handoff::SendRequest(uint64_t now) {
  // OpenAdmin checks the actual peer UID, PID and process start ticks.
  // A short send discards this connection. All retries use the same bytes.
  auto peer = OpenAdmin(settings_, owner_, generation_);
  Check(Alive(), kWait);
  if (freezing_) {
    Send(peer.Get(), Object({{"op", String("usage_freeze")}}));
  } else {
    Send(peer.Get(), Object({{"op", String("usage_restore")},
                             {"bytes", Unsigned(payload_.size())},
                             {"sha256", String(receipt_)}}));
    SendAdminBody(peer.Get(), payload_);
  }
  socket_ = std::move(peer);
  deadline_ = now + 2500'000'000;
}

void Handoff::Reply(const Json& response, uint64_t now) {
  const auto& usage = Member(response, "usage");
  const auto& error = Member(response, "error");
  const bool ok = Flag(response, "ok");
  const bool recovered = Flag(usage, "recovered");
  const bool frozen = Flag(usage, "frozen");
  const auto& receipt = Member(usage, "receipt_sha256");
  const auto& snapshot = Member(usage, "snapshot");
  Check(w::HasKeys(response, {"ok", "error", "usage"}) &&
            w::HasKeys(usage,
                       {"recovered", "frozen", "receipt_sha256", "snapshot"}) &&
            error.IsString() && error.str.size() <= 128 &&
            ok == error.str.empty() && receipt.IsString() &&
            (!frozen || recovered) &&
            (recovered ? receipt.str == receipt_ : receipt.str.empty()) &&
            (snapshot.IsNull() || frozen),
        kInvalid);
  if (freezing_) {
    // The first freeze closes admission even if earlier leases still
    // need to settle. Keep the usual 100 ms drain poll on this reply.
    if (!ok && frozen && snapshot.IsNull() &&
        error.str == "client_usage_not_drained")
      return;
    Check(ok && frozen && !snapshot.IsNull(), kWait);
    journal_.Seal(snapshot);
    frozen_ = true;
    return;
  }
  Check(!frozen && snapshot.IsNull(), kInvalid);
  if (ok && recovered) {
    restored_ = true;
    return;
  }
  // Never infer refusal from a timeout or malformed reply. The previous
  // receipt might already have committed. Only an authenticated, explicit
  // negative response that still reports no recovery permits fallback.
  if (!ok && !recovered && error.str == "client_usage_restore_refused" &&
      payload_ != "null" && now - first_restore_ >= 3 * kSecond) {
    payload_ = "null";
    receipt_ = Digest(payload_);
    exact_ = false;
  }
}

void Handoff::Step(uint64_t now, bool allow_start,
                   bool allow_restore) noexcept {
  if (process_.Get() < 0 || now < now_ || now > INT64_MAX) return;
  now_ = now;
  journal_.Step(now, allow_start);
  if (frozen_ || (restored_ && !freezing_) || now < retry_) return;
  try {
    Check(Alive(), kWait);
    if (!allow_restore && !freezing_ && socket_.Get() < 0) return;
    if (payload_.empty()) {
      const auto* plan = journal_.Plan();
      if (!plan) return;
      payload_ = plan->payload;
      exact_ = plan->exact;
      receipt_ = Digest(payload_);
      first_restore_ = now;
    }
    if (!exact_ && now < gate_) return;
    if (socket_.Get() < 0) SendRequest(now);
    Check(now < deadline_, kWait);
    Json response;
    if (!ReceiveAdmin(socket_.Get(), response)) return;
    socket_.Reset();
    Check(Alive(), kWait);
    retry_ = now + kSecond / 10;
    Reply(response, now);
  } catch (...) {
    socket_.Reset();
    retry_ = now + kSecond;
  }
}

bool Handoff::Detach() {
  socket_.Reset();
  process_.Reset();
  payload_.clear();
  receipt_.clear();
  exact_ = restored_ = freezing_ = frozen_ = false;
  retry_ = deadline_ = first_restore_ = 0;
  return journal_.Detach();
}
}  // namespace managed_usage
}  // namespace q4t::service::native
