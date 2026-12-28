#include "native_managed_access.h"

#include <sys/socket.h>

#include <algorithm>
#include <array>
#include <cerrno>

namespace q4t::service::native::managed_access {
namespace {
using profiles::Canonical;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBad = "invalid managed access";
constexpr size_t kChunk = 16384;
}  // namespace

Json Decode(const std::string& bytes) {
  Json value;
  const io::JsonParseLimits limits{
      .max_depth = 12,
      .max_values = 32768,
      .max_string_bytes = ingress::kAccessPolicyBytes,
      .reject_duplicate_keys = true};
  Check(bytes.size() <= ingress::kAccessPolicyBytes &&
            io::ParseJson(bytes, &value, true, limits).ok(),
        kBad);
  return value;
}

ingress::AccessPolicy Parse(const Json& value) {
  ingress::AccessPolicy result;
  Check(ingress::ParseAccessValue(value, &result).ok(), kBad);
  return result;
}

std::string PolicyDigest(const Json& value) {
  return AccessPolicyDigest(Parse(value));
}

void CheckTransition(const Json& before, const Json& after) {
  ingress::ClientAccess check;
  Check(check.Configure(Parse(before)).ok() &&
            check.Replace(Parse(after), Integer(before, "revision")).ok(),
        kBad);
}

void SendSnapshot(int fd, uint64_t sequence, const Json& value) {
  const auto bytes = value.IsNull() ? std::string{} : Canonical(value);
  Check(bytes.size() <= ingress::kAccessPolicyBytes, kBad);
  Send(fd, Object({{"sequence", Unsigned(sequence)},
                   {"bytes", Unsigned(bytes.size())},
                   {"sha256", String(Digest(bytes))}}));
  for (size_t at = 0; at < bytes.size();) {
    const auto n = std::min(kChunk, bytes.size() - at);
    const auto sent = send(fd, bytes.data() + at, n, MSG_NOSIGNAL);
    if (sent < 0 && errno == EINTR) continue;
    Check(sent == ssize_t(n), kBad);
    at += n;
  }
}

bool Snapshot::Poll(int fd, uint64_t sequence, Json& reply) {
  if (!size_) {
    const auto header = Receive(fd, 0);
    Check(w::HasKeys(header, {"sequence", "bytes", "sha256"}) &&
              Integer(header, "sequence") == sequence &&
              Integer(header, "bytes") <= ingress::kAccessPolicyBytes,
          kBad);
    size_ = Integer(header, "bytes");
    hash_ = profiles::Sha(header, "sha256");
    bytes_.reserve(size_);
  }
  for (int i = 0; i < 8 && bytes_.size() < size_; ++i) {
    std::array<char, kChunk> bytes;
    iovec part{bytes.data(), bytes.size()};
    msghdr msg{};
    msg.msg_iov = &part;
    msg.msg_iovlen = 1;
    const auto n = recvmsg(fd, &msg, MSG_TRUNC | MSG_DONTWAIT);
    if (n < 0 && (errno == EAGAIN || errno == EINTR)) return false;
    Check(n == ssize_t(std::min(kChunk, size_ - bytes_.size())) &&
              !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)),
          kBad);
    bytes_.append(bytes.data(), n);
  }
  if (bytes_.size() < size_) return false;
  Check(Digest(bytes_) == hash_, kBad);
  auto value = size_ ? Decode(bytes_) : Json{};
  if (size_) Parse(value);
  reply =
      Object({{"sequence", Unsigned(sequence)}, {"policy", std::move(value)}});
  *this = {};
  return true;
}
}  // namespace q4t::service::native::managed_access
