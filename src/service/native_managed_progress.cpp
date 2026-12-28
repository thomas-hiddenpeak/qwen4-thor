#include "native_managed_progress.h"

#include <sys/socket.h>
#include <sys/stat.h>

#include <algorithm>
#include <cerrno>
#include <tuple>

#include "native_access.h"

namespace q4t::service::native::managed {
namespace {
constexpr uint64_t kSecond = 1'000'000'000;
constexpr uint64_t kFresh = 2 * kSecond;
constexpr size_t kHeader = 8 + 13 * 8 + 2 * 36;
constexpr size_t kRow = 12 * 8;
constexpr size_t kLimit = 1024;
constexpr size_t kDrain = 8;

// The wire is little-endian, without ABI padding. Check the complete header
// and the exact row byte count before decoding the corresponding region.
uint64_t Take(std::string_view& data) {
  uint64_t result = 0;
  for (unsigned i = 0; i < 8; ++i)
    result |= uint64_t(static_cast<unsigned char>(data[i])) << (8 * i);
  data.remove_prefix(8);
  return result;
}
}  // namespace

void Progress::Attach(OwnedFd input, ProcessIdentity owner, uint64_t controller,
                      uint64_t generation, const std::string& boot,
                      const std::string& service) noexcept {
  *this = Progress{};
  try {
    // The direct, pinned model child inherits this process's PID namespace.
    struct stat ns {};
    if (input.Get() < 3 || owner.pid <= 0 || !owner.start_ticks ||
        !controller || !generation || !AccessUuid(boot) ||
        !AccessUuid(service) || stat("/proc/self/ns/pid", &ns) || !ns.st_ino)
      return;
    identity_ = {uint64_t(owner.pid), owner.start_ticks, ns.st_ino, controller,
                 generation};
    boot_ = boot;
    service_ = service;
    input_ = std::move(input);
  } catch (...) {
    // Observation is auxiliary. The controller retains the child and lease.
  }
}

void Progress::Ready(uint64_t now) {
  ready_ = now;
  baseline_.reset();
}

bool Progress::Available(uint64_t now) const {
  return complete_ && observed_ <= now && now - observed_ <= kFresh;
}

bool Progress::Overdue(uint64_t now) const {
  return Available(now) && overdue_;
}

bool Progress::Stable(uint64_t now) const {
  return Available(now) && ready_ && now >= ready_ &&
         now - ready_ >= 600 * kSecond && baseline_ && successes_ > *baseline_;
}

void Progress::Unknown() noexcept {
  complete_ = overdue_ = false;
}

bool Progress::Row::Valid(uint64_t observed, unsigned version,
                          const Row* prior) const {
  if (stage >= (version == 1 ? 10u : 21u) ||
      wait >= (version == 3 ? 11u : 10u) ||
      work >= (version == 1 ? 8u : 9u) || !stage_since || !wait_since ||
      std::max(stage_since, wait_since) > updated || updated > observed ||
      (!completed != !last) || last > updated || (!id && (work || since)) ||
      (id && (!since || since > updated)))
    return false;
  if (!prior) return true;
  if (deadline != prior->deadline || id < prior->id ||
      completed < prior->completed || last < prior->last ||
      updated < prior->updated)
    return false;
  if (id == prior->id &&
      (since != prior->since || (work && work != prior->work)))
    return false;
  return completed != prior->completed || last == prior->last;
}

void Progress::Row::Assess(uint64_t observed, unsigned version,
                           const Row* prior) {
  // Only execution and scheduler waits can qualify. File, client and
  // resource waits are never evidence of overdue device execution.
  constexpr uint64_t seconds[] = {0, 0, 0, 300, 120, 300, 120, 120, 30};
  const bool loop = version >= 2 && work == 8 && stage == 10 && !deadline &&
                    !wait;
  if (!seconds[work] || (wait && wait != 4) || (!deadline && !loop) ||
      (work == 8 && !loop))
    return;
  const auto age = observed - std::max(since, last);
  const auto budget = seconds[work] * kSecond;
  // Subtract after ordering checks. A future deadline near UINT64_MAX
  // must not wrap into evidence of a fault.
  if (age < budget ||
      (loop ? age - budget < 30 * kSecond
            : observed < deadline || observed - deadline < 30 * kSecond))
    return;
  auto key = [](const Row& r) {
    return std::tie(r.id, r.work, r.completed, r.last, r.deadline, r.wait,
                    r.wait_since);
  };
  first_overdue = prior && prior->first_overdue && key(*this) == key(*prior)
                      ? prior->first_overdue
                      : observed;
}

bool Progress::Accept(std::string_view data, uint64_t now) {
  if (data.size() < kHeader || !data.starts_with("Q4TPR00") ||
      data[7] < '1' || data[7] > '3')
    return false;
  const unsigned version = data[7] - '0';
  data.remove_prefix(8);
  const auto seq = Take(data), at = Take(data), complete = Take(data);
  if (seq <= sequence_ || at <= observed_ || at > now || now - at > kFresh ||
      complete > 1)
    return false;
  for (auto field : identity_)
    if (Take(data) != field) return false;
  const auto active = Take(data), missing = Take(data), count = Take(data);
  const auto successes = Take(data), steps = Take(data);
  if (count > kLimit || data.size() != 72 + count * kRow ||
      (complete && (missing || active != count)) || successes < successes_ ||
      steps < steps_ || data.substr(0, 36) != boot_ ||
      data.substr(36, 36) != service_)
    return false;
  data.remove_prefix(72);
  std::map<uint64_t, Row> rows;
  bool overdue = false;
  for (size_t i = 0; i < count; ++i) {
    const auto ticket = Take(data);
    if (!ticket || ticket == UINT64_MAX || rows.contains(ticket)) return false;
    Row row{Take(data), Take(data), Take(data), Take(data), Take(data),
            Take(data), Take(data), Take(data), Take(data), Take(data),
            Take(data)};
    const auto found = rows_.find(ticket);
    const auto* prior = found == rows_.end() ? nullptr : &found->second;
    if (!row.Valid(at, version, prior)) return false;
    row.Assess(at, version, Available(at) ? prior : nullptr);
    overdue |= row.first_overdue && at - row.first_overdue >= 2 * kSecond;
    rows.emplace(ticket, row);
  }
  sequence_ = seq;
  observed_ = at;
  successes_ = successes;
  steps_ = steps;
  if (!complete) return false;
  complete_ = true;
  overdue_ = overdue;
  rows_ = std::move(rows);
  if (ready_ && at >= ready_ && !baseline_) baseline_ = successes;
  return true;
}

void Progress::Poll() noexcept {
  if (input_.Get() < 0) return;
  try {
    std::array<char, kHeader + kLimit * kRow> packet;
    for (size_t i = 0; i < kDrain; ++i) {
      iovec buffer{packet.data(), packet.size()};
      msghdr msg{};
      msg.msg_iov = &buffer;
      msg.msg_iovlen = 1;
      const auto n = recvmsg(input_.Get(), &msg, MSG_DONTWAIT);
      if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
        if (!Available(Now())) Unknown();
        return;
      }
      if (!n) input_.Reset();
      if (n <= 0 || (msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) ||
          !Accept({packet.data(), static_cast<size_t>(n)}, Now()))
        break;
    }
  } catch (...) {
    // A malformed frame, stream loss or allocation failure breaks continuity.
  }
  Unknown();
}
}  // namespace q4t::service::native::managed
