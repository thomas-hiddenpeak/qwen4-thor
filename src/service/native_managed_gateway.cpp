#include "native_managed_gateway.h"

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstring>
#include <utility>

#include "native_access.h"
#include "native_usage.h"

namespace q4t::service::native::managed_access {
namespace {
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1'000'000'000;
constexpr auto kWait = "managed access pending";

std::string Summary(const ingress::AccessPolicy& policy) {
  ingress::ClientAccess access;
  Check(access.Configure(policy).ok(), kWait);
  return Canonical(access.Describe());
}

std::string Unconfigured() {
  return Canonical(ingress::ClientAccess().Describe());
}

bool Permitted(const ingress::AccessPolicy& installed,
               const ingress::AccessPolicy& latest, const std::string& id) {
  // The gateway sends the client ID, never the presented key. Until we
  // observe the new revision, every key it might accept must still be valid.
  const auto& from = installed.clients;
  const auto& to = latest.clients;
  const auto row = std::ranges::find(from, id, &ingress::AccessClient::id);
  if (row == from.end() || row->key_sha256.empty()) return false;
  if (&installed == &latest) return true;
  const auto next = std::ranges::find(to, id, &ingress::AccessClient::id);
  if (next == to.end()) return false;
  const auto& keys = next->key_sha256;
  return std::ranges::all_of(row->key_sha256, [&](const auto& key) {
    return std::ranges::find(keys, key) != keys.end();
  });
}
}  // namespace

Gateway::Gateway(const std::string& path, const std::string& service, int root,
                 std::string address, ingress::AccessPolicy bootstrap)
    : reader_({path, service, {}, root}, SystemId("boot_id"),
              profiles::Runtime::IoDomain::kAccess),
      address_(std::move(address)),
      listener_(
          socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0)) {
  Check(
      bootstrap.revision == 0 && ingress::ValidateAccessPolicy(bootstrap).ok(),
      kWait);
  auto base = std::make_shared<Policy>();
  base->hash = AccessPolicyDigest(bootstrap);
  base->access = std::move(bootstrap);
  // This is only the minimum identity and key ownership history. Never
  // install it in place of a fresh, verified durable head.
  latest_ = std::move(base);
  sockaddr_un local{};
  local.sun_family = AF_UNIX;
  Check(listener_.Get() >= 0 && !address_.empty() &&
            address_.find('\0') == address_.npos &&
            address_.size() + 7 < sizeof(local.sun_path),
        kWait);
  std::memcpy(local.sun_path + 1, address_.data(), address_.size());
  Check(bind(listener_.Get(), reinterpret_cast<sockaddr*>(&local),
             offsetof(sockaddr_un, sun_path) + 1 + address_.size()) == 0 &&
            listen(listener_.Get(), 16) == 0,
        kWait);
}

void Gateway::Attach(ProcessIdentity child) {
  Check(retired_ && child_.Get() < 0 && reader_.child_ < 0 && !reader_.closed_,
        kWait);
  child_ = PinChild(child);
  owner_ = child;
  retired_ = false;
  reader_.Unpark();
}

bool Gateway::Alive() const {
  bool dead = true;
  return child_.Get() >= 0 && ProcessExited(child_.Get(), &dead).ok() && !dead;
}
bool Gateway::Installed() const { return live_ && Alive(); }
bool Gateway::Current() const {
  return observed_ && now_ - observed_ <= 3 * kSecond && active_ == latest_ &&
         fresh_ && Installed();
}

void Gateway::Read(bool allow_start) {
  if (reader_.Ready() && now_ >= read_at_) reader_.Drop();
  reader_.Step(now_, allow_start);
  const auto* value = reader_.Ready();
  if (!value) {
    if (!reader_.waiting_ || now_ >= read_at_ + 2 * kSecond) fresh_ = false;
    return;
  }
  if (now_ < read_at_) return;
  read_at_ = now_ + kSecond;
  fresh_ = false;
  auto next = Parse(*value);
  const auto digest = AccessPolicyDigest(next);
  const auto prior = latest_->access.revision;
  if (next.revision == prior) {
    Check(digest == latest_->hash, kWait);
  } else {
    ingress::ClientAccess check;
    Check(check.Configure(latest_->access).ok() &&
              check.Synchronize(next, prior).ok(),
          kWait);
  }
  if (digest != latest_->hash || latest_->raw.empty()) {
    auto policy = std::make_shared<Policy>();
    policy->summary = Summary(next);
    policy->access = std::move(next);
    policy->hash = digest;
    policy->raw = Canonical(*value);
    latest_ = std::move(policy);
    poll_at_ = 0;
  }
  fresh_ = true;
}

void Gateway::Reply(const Json& response) {
  Check(w::HasKeys(response, {"ok", "error", "status"}) &&
            Flag(response, "ok") && Member(response, "error").IsString() &&
            Member(response, "error").str.empty(),
        kWait);
  const auto status = Canonical(Member(response, "status"));
  if (pending_ && pending_->summary == status) {
    active_ = std::move(pending_);
    retire_at_ = 0;
  } else {
    Check(status == (active_ ? active_->summary : Unconfigured()), kWait);
  }
  observed_ = now_;
  if (active_ == latest_) {
    if (fresh_) live_ = true;
    poll_at_ = now_ + kSecond / 4;
    return;
  }
  Check(fresh_ && !latest_->raw.empty(), kWait);
  if (pending_ && pending_ != latest_) {
    // A status request on a second connection can precede the final
    // fragment of an earlier publication. Retain its identity until
    // observed or until a subsequent status outlives AccessAdmin's
    // three-second peer deadline. Do not replay an obsolete policy.
    // Measure from receipt. A pre-deadline query can be queued until
    // after the deadline and still describe the old active revision.
    if (!retire_at_) retire_at_ = Now() + 3 * kSecond;
    if (query_at_ < retire_at_) {
      poll_at_ = now_ + kSecond / 4;
      return;
    }
  }
  auto peer = OpenPrivateAdmin(address_ + "-access", owner_);
  Check(Alive(), kWait);
  pending_ = latest_;
  retire_at_ = 0;
  query_at_ = 0;
  Send(peer.Get(), Object({{"op", String("publish")},
                           {"initialize", w::Boolean(!active_)},
                           {"expected_revision",
                            Unsigned(active_ ? active_->access.revision : 0)},
                           {"sha256", String(pending_->hash)},
                           {"bytes", Unsigned(pending_->raw.size())}}));
  socket_ = std::move(peer);
  deadline_ = now_ + 2500'000'000;
  offset_ = 0;
  sending_ = true;
}

void Gateway::Publish() {
  if (socket_.Get() < 0) {
    if (!fresh_ || now_ < poll_at_) return;
    auto peer = OpenPrivateAdmin(address_ + "-access", owner_);
    Check(Alive(), kWait);
    Send(peer.Get(), Object({{"op", String("status")}}));
    query_at_ = now_;
    socket_ = std::move(peer);
    sending_ = false;
    deadline_ = now_ + 2500'000'000;
  }
  Check(now_ < deadline_, kWait);
  // Never interleave fragments from two policies, even if the durable
  // revision advances while the child is draining its receive queue.
  for (int i = 0; sending_ && i < 8; ++i) {
    const auto& raw = pending_->raw;
    const auto n = std::min<size_t>(16384, raw.size() - offset_);
    const auto sent = send(socket_.Get(), raw.data() + offset_, n,
                           MSG_DONTWAIT | MSG_NOSIGNAL);
    if (sent < 0 && (errno == EINTR || errno == EAGAIN)) return;
    Check(sent == ssize_t(n), kWait);
    offset_ += n;
    sending_ = offset_ < raw.size();
  }
  if (sending_) return;
  Json reply;
  if (!ReceiveAdmin(socket_.Get(), reply, 4096)) return;
  socket_.Reset();
  Check(Alive(), kWait);
  Reply(reply);
}

void Gateway::Accept() {
  OwnedFd peer(
      accept4(listener_.Get(), nullptr, nullptr, SOCK_CLOEXEC | SOCK_NONBLOCK));
  if (peer.Get() < 0) return;
  ucred id{};
  socklen_t length = sizeof(id);
  if (getsockopt(peer.Get(), SOL_SOCKET, SO_PEERCRED, &id, &length) ||
      length != sizeof(id) || id.uid != geteuid() || id.pid != owner_.pid ||
      !Alive())
    return;
  for (auto& request : requests_) {
    if (request.fd.Get() >= 0) continue;
    request = {std::move(peer), now_ + kSecond};
    break;
  }
}

void Gateway::Route(const Decide& decide) {
  // Bound both idle connections and work per supervision iteration.
  Accept();
  for (auto& request : requests_) {
    if (request.fd.Get() < 0) continue;
    if (now_ >= request.deadline) {
      request.fd.Reset();
      continue;
    }
    auto peer = std::move(request.fd);
    Json query;
    if (!ReceiveAdmin(peer.Get(), query, 4096)) {
      request.fd = std::move(peer);
      continue;
    }
    const auto client = Text(query, "client");
    const auto lane = Text(query, "lane");
    Check(w::HasKeys(query, {"version", "client", "lane"}) &&
              Integer(query, "version") == 1 &&
              (lane == "control" || lane == "data"),
          kWait);
    ingress::Decision result;
    if (decide && Installed() && active_ &&
        Permitted(active_->access, latest_->access, client) &&
        (!pending_ || Permitted(pending_->access, latest_->access, client)))
      result = decide(client, lane == "control");
    Check(Alive(), kWait);
    if (result.error.empty() && result.port >= 1 && result.port <= 65535 &&
        AccessHash(result.token) && result.token != std::string(64, '0')) {
      Send(peer.Get(), Object({{"port", Unsigned(result.port)},
                               {"token", String(result.token)}}));
    } else {
      const auto& error = result.error;
      const bool known =
          error == "service_recovering" || error == "service_quarantined" ||
          error == "service_stopping" || error == "service_quota_wait";
      Send(peer.Get(),
           Object({{"error",
                    String(known ? error : "service_binding_unavailable")}}));
    }
    return;
  }
}

void Gateway::Step(uint64_t now, const Decide& decide,
                   bool allow_start) noexcept {
  if (child_.Get() < 0 || now < now_ || now > INT64_MAX) return;
  now_ = now;
  try {
    Check(Alive(), kWait);
    Read(allow_start);
    Publish();
  } catch (...) {
    // Poll first on retry. An unanswered request could have committed.
    socket_.Reset();
    observed_ = 0;
    poll_at_ = now_ + kSecond;
  }
  try {
    Route(decide);
  } catch (...) {
    // The request descriptor closes on failure. No other request, policy
    // or model generation depends on this one decision.
  }
}

bool Gateway::Detach() {
  child_.Reset();
  socket_.Reset();
  for (auto& request : requests_) request.fd.Reset();
  active_.reset();
  pending_.reset();
  sending_ = fresh_ = live_ = false;
  read_at_ = poll_at_ = deadline_ = observed_ = retire_at_ = query_at_ = 0;
  retired_ = reader_.Park();
  return retired_;
}
}  // namespace q4t::service::native::managed_access
