#include "native_managed_admission.h"

#include <utility>

#include "native_access.h"

namespace q4t::service::native::managed_limits {
namespace {
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using server::GatewayClientPolicy;
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1'000'000'000;
constexpr auto kWait = "managed limits pending";

void CheckSlots(const GatewayClientPolicy& base,
                const GatewayClientPolicy& next) {
  Check(next.fair_queue == base.fair_queue &&
            next.clients.size() >= base.clients.size() &&
            next.revision >= base.revision &&
            (next.revision != base.revision ||
             ClientPolicyDigest(next) == ClientPolicyDigest(base)),
        kWait);
  for (size_t i = 0; i < base.clients.size(); ++i)
    Check(next.clients[i].id == base.clients[i].id, kWait);
}

void Match(const Json& status, const GatewayClientPolicy& policy,
           const std::string& raw_hash) {
  const auto& clients = Member(status, "clients");
  Check(Integer(status, "revision") == policy.revision &&
            profiles::Sha(status, "content_sha256") ==
                ClientPolicyDigest(policy) &&
            profiles::Sha(status, "sha256") == raw_hash && clients.IsArray() &&
            clients.array.size() == policy.clients.size(),
        kWait);
  for (size_t i = 0; i < policy.clients.size(); ++i)
    Check(clients.array[i].IsString() &&
              clients.array[i].str == policy.clients[i].id,
          kWait);
}

bool NeedsAlignment(const GatewayClientPolicy& active,
                    const GatewayClientPolicy& desired) {
  if (active.version != 4 || desired.version != 3) return false;
  for (size_t i = 0; i < active.clients.size(); ++i)
    if (active.clients[i].max_file_body_bytes !=
        desired.clients[i].max_body_bytes)
      return true;
  return false;
}

std::string Transport(Json policy, const std::string& token) {
  for (auto& [name, field] : policy.object)
    if (name == "gateway_token") field = String(token);
  auto bytes = Canonical(policy);
  Check(bytes.size() <= server::kClientPolicyBytes, kWait);
  return bytes;
}

// v28 retains up to 128 receipts, but no historical policy bodies.
// Match the actual revision, never its position relative to the head.
void Prove(const Json& receipts, const Json& policy) {
  const auto revision = Integer(policy, "revision");
  for (const auto& row : receipts.array) {
    if (!revision || Integer(row, "revision") != revision) continue;
    const auto request = Object(
        {{"expected_revision", Unsigned(revision - 1)}, {"policy", policy}});
    Check(
        PolicyDigest(policy) == profiles::Sha(row, "policy_sha256") &&
            Digest(Canonical(request)) == profiles::Sha(row, "request_sha256"),
        kWait);
    return;
  }
  Check(false, kWait);
}

// Derive only a file-only alignment, then verify both hashes. An independent
// change needs the original masked policies supplied by the caller.
Json FileOnly(const Json& legacy) {
  const auto revision = Integer(legacy, "revision");
  Check(revision > 1, kWait);
  auto aligned = legacy;
  for (auto& [name, field] : aligned.object) {
    if (name == "version") field = Unsigned(4);
    if (name == "revision") field = Unsigned(revision - 1);
    if (name == "clients") {
      for (auto& row : field.array) {
        const auto cap = Integer(row, "max_body_bytes");
        row.object.emplace_back("max_file_body_bytes", Unsigned(cap));
      }
    }
  }
  return aligned;
}

Migration VerifyMigration(const Json& result, const GatewayClientPolicy& base,
                          const GatewayClientPolicy& desired, Migration pair) {
  const auto& receipts = Member(result, "receipts");
  if (pair.legacy.IsNull()) pair.legacy = Member(result, "policy");
  if (pair.aligned.IsNull()) pair.aligned = FileOnly(pair.legacy);
  const auto aligned = Parse(pair.aligned);
  const auto legacy = Parse(pair.legacy);
  Check(aligned.version == 4 && legacy.version == 3, kWait);
  CheckSlots(base, aligned);
  CheckTransition(pair.aligned, pair.legacy);
  CheckSlots(legacy, desired);
  // Revision zero has no transaction. CheckSlots above requires its
  // semantic identity to equal the authenticated bootstrap exactly.
  if (aligned.revision) Prove(receipts, pair.aligned);
  Prove(receipts, pair.legacy);
  return pair;
}

void Capacity(const Json& status, const GatewayClientPolicy& policy) {
  const auto inflight = Integer(status, "global_inflight");
  const auto queued = Integer(status, "global_queued");
  Check(inflight && inflight <= INT32_MAX && queued <= INT32_MAX, kWait);
  if (!policy.fair_queue) return;
  uint64_t total = 0;
  for (const auto& client : policy.clients) total += client.max_inflight;
  Check(total <= inflight && policy.clients.size() <= queued, kWait);
}
}  // namespace

Admission::Admission(const std::string& path, const std::string& service,
                     int root)
    : reader_({path, service, {}, root}, SystemId("boot_id"),
              profiles::Runtime::IoDomain::kLimits),
      usage_(path, service, root) {
  settings_.id = service;
}

void Admission::Attach(uint64_t generation, ProcessIdentity owner,
                       const std::string& bootstrap, uint64_t not_before,
                       uint64_t now, Migration migration) {
  Policy base;
  Check(retired_ && process_.Get() < 0 && reader_.child_ < 0 &&
            !reader_.closed_ && generation > generation_ &&
            generation <= INT64_MAX && now && now >= now_ && now <= INT64_MAX &&
            not_before <= INT64_MAX &&
            server::ParseGatewayClientPolicy(bootstrap, &base).ok() &&
            base.version >= 3 && !base.revision &&
            base.gateway_token != std::string(64, '0'),
        kWait);
  auto process = PinAdmin(settings_, owner, generation);
  Check(w::Parse(bootstrap, &origin_).ok(), kWait);
  for (auto& [name, field] : origin_.object)
    if (name == "gateway_token") field = String(std::string(64, '0'));
  supplied_ = std::move(migration);
  bootstrap_ = base;
  active_ = std::move(base);
  reader_.Unpark();
  owner_ = owner;
  process_ = std::move(process);
  retired_ = false;
  generation_ = generation;
  gate_ = not_before;
  now_ = now;
}

bool Admission::Alive() const {
  bool dead = true;
  return process_.Get() >= 0 && ProcessExited(process_.Get(), &dead).ok() &&
         !dead;
}

bool Admission::Current() const {
  return fresh_ && observed_at_ && now_ - observed_at_ <= 3 * kSecond &&
         !draining_ && Alive();
}

void Admission::Read(bool allow_start) {
  if (!admitted_ && !crossed_ && now_ >= gate_) {
    // Neither a pre-deadline cached policy nor a late completion of a
    // pre-deadline load can authorize the conservative window reset.
    crossed_ = true;
    read_floor_ = reader_.sequence_ + 1;
    socket_.Reset();
    observed_at_ = read_at_ = poll_at_ = 0;
    fresh_ = false;
  }
  if (reader_.Ready() && now_ >= read_at_) reader_.Drop();
  reader_.Step(now_, allow_start);
  const auto* result = reader_.Ready();
  if (!result) {
    if (!reader_.waiting_ || now_ >= read_at_ + 2 * kSecond) fresh_ = false;
    return;
  }
  if (reader_.sequence_ < read_floor_) {
    reader_.Drop();
    return;
  }
  if (now_ < read_at_) return;
  read_at_ = now_ + kSecond;
  fresh_ = false;
  const auto& snapshot = Member(*result, "policy");
  auto next = Parse(snapshot);
  CheckSlots(bootstrap_, next);
  if (!seen_.clients.empty()) CheckSlots(seen_, next);
  const auto digest = ClientPolicyDigest(next);
  if (desired_digest_ != digest) {
    auto bytes = Transport(snapshot, bootstrap_.gateway_token);
    // Revision zero was loaded from the exact bootstrap file (including
    // its final newline). A published revision uses canonical IPC bytes.
    desired_hash_ = next.revision ? Digest(bytes) : bootstrap_.sha256;
    desired_bytes_ = std::move(bytes);
    if (next.version == 4) {
      retained_ = {snapshot, {}};
    } else if (next.revision == 1 && bootstrap_.version == 4) {
      retained_ = {origin_, snapshot};
    } else if (!retained_.aligned.IsNull() && retained_.legacy.IsNull() &&
               Integer(retained_.aligned, "revision") + 1 == next.revision) {
      retained_.legacy = snapshot;
    }
    seen_ = std::move(next);
    desired_digest_ = digest;
    observed_at_ = poll_at_ = 0;
  }
  fresh_ = true;
}

void Admission::Reply(const Json& reply) {
  const auto& status = Member(reply, "status");
  Check(w::HasKeys(reply, {"ok", "error", "status"}) && Flag(reply, "ok") &&
            Member(reply, "error").IsString() &&
            Member(reply, "error").str.empty() &&
            w::HasKeys(
                status,
                {"profile", "configured", "mutable", "publisher_alive",
                 "revision", "sha256", "content_sha256", "global_inflight",
                 "global_queued", "credential_values_redacted", "clients"}) &&
            Text(status, "profile") == "q4t-native-client-policy-v1" &&
            Flag(status, "configured") && Flag(status, "mutable") &&
            Flag(status, "publisher_alive") &&
            Flag(status, "credential_values_redacted"),
        kWait);
  const auto revision = Integer(status, "revision");
  // A reply can be lost, or a later durable revision can arrive while a
  // publication is in flight. Keep the exact intermediate identity until
  // we know which predecessor the next compare-and-swap must use.
  if (!pending_.clients.empty() && revision == pending_.revision) {
    Match(status, pending_, pending_.sha256);
    active_ = std::move(pending_);
    pending_ = {};
    publishing_ = false;
  }
  Capacity(status, seen_);
  if (revision == seen_.revision) {
    Match(status, seen_, desired_hash_);
    active_ = seen_;
    active_.sha256 = desired_hash_;
    observed_at_ = now_;
    poll_at_ = now_ + kSecond / 4;
    return;
  }
  Check(!publishing_ && revision < seen_.revision && fresh_, kWait);
  Match(status, active_, active_.sha256);
  Policy candidate = seen_;
  auto bytes = desired_bytes_;
  if (NeedsAlignment(active_, seen_) ||
      (active_.version == 4 && seen_.version == 3 &&
       !retained_.legacy.IsNull() &&
       Integer(retained_.aligned, "revision") == revision &&
       Integer(retained_.legacy, "revision") < seen_.revision)) {
    const auto* result = reader_.Ready();
    Check(result && seen_.revision > revision + 1, kWait);
    const bool provided =
        !supplied_.aligned.IsNull() || !supplied_.legacy.IsNull();
    auto proof = provided ? supplied_ : retained_;
    if (proof.legacy.IsNull() && !proof.aligned.IsNull() &&
        Integer(proof.aligned, "revision") + 1 != seen_.revision) {
      if (!provided) {
        // We observed a v4 head, then missed the actual alignment.
        // Only an exact receipt match can identify the skipped version.
        proof = {};
      } else if (!retained_.legacy.IsNull() &&
                 Canonical(proof.aligned) == Canonical(retained_.aligned)) {
        proof.legacy = retained_.legacy;
      }
    }
    auto pair = VerifyMigration(*result, bootstrap_, seen_, std::move(proof));
    const auto aligned = Parse(pair.aligned);
    Check(revision <= aligned.revision, kWait);
    CheckSlots(active_, aligned);
    const auto& step = revision < aligned.revision ? pair.aligned : pair.legacy;
    candidate = Parse(step);
    Capacity(status, candidate);
    bytes = Transport(step, bootstrap_.gateway_token);
    retained_ = std::move(pair);
    supplied_ = {};
  }
  auto peer = OpenAdmin(settings_, owner_, generation_);
  Check(Alive(), kWait);
  Send(peer.Get(), Object({{"op", String("publish")},
                           {"expected_revision", Unsigned(revision)},
                           {"sha256", String(ClientPolicyDigest(candidate))},
                           {"bytes", Unsigned(bytes.size())}}));
  pending_ = std::move(candidate);
  pending_.sha256 = Digest(bytes);
  SendAdminBody(peer.Get(), bytes);
  socket_ = std::move(peer);
  publishing_ = true;
  deadline_ = now_ + 2500'000'000;
}

void Admission::Publish() {
  if (socket_.Get() < 0) {
    if (now_ < poll_at_ || !fresh_ || desired_digest_.empty()) return;
    auto peer = OpenAdmin(settings_, owner_, generation_);
    Check(Alive(), kWait);
    Send(peer.Get(), Object({{"op", String("status")}}));
    socket_ = std::move(peer);
    publishing_ = false;
    deadline_ = now_ + 2500'000'000;
  }
  Check(now_ < deadline_, kWait);
  Json reply;
  if (!ReceiveAdmin(socket_.Get(), reply)) return;
  socket_.Reset();
  Check(Alive(), kWait);
  Reply(reply);
}

void Admission::Step(uint64_t now, bool allow_start) noexcept {
  if (process_.Get() < 0 || now < now_ || now > INT64_MAX) return;
  now_ = now;
  if (!draining_) {
    try {
      Check(Alive(), kWait);
      Read(allow_start);
      Publish();
      if (!attached_ && Current()) {
        usage_.Attach(generation_, owner_, gate_, now_);
        attached_ = true;
      }
    } catch (...) {
      // An uncertain acknowledgement never authorizes a second blind
      // publication. Observe the live revision before choosing another CAS.
      socket_.Reset();
      observed_at_ = 0;
      poll_at_ = now_ + kSecond;
    }
  }
  if (attached_) {
    // A revision can advance during the Guardian window. Do not admit a
    // new generation against an obsolete or unconfirmed policy. Once live,
    // the last installed limits remain enforceable without the reader.
    const bool confirmed = reader_.Ready() && Current();
    usage_.Step(now_, allow_start, confirmed);
    if (confirmed && usage_.Ready()) admitted_ = true;
  }
}

bool Admission::Freeze() {
  if (!Ready() || !usage_.Freeze()) return false;
  draining_ = true;
  socket_.Reset();
  return true;
}

bool Admission::Detach() {
  process_.Reset();
  socket_.Reset();
  bootstrap_ = active_ = pending_ = {};
  origin_ = {};
  supplied_ = {};
  crossed_ = false;
  read_floor_ = 0;
  desired_bytes_.clear();
  desired_digest_.clear();
  desired_hash_.clear();
  fresh_ = publishing_ = attached_ = admitted_ = draining_ = false;
  read_at_ = poll_at_ = deadline_ = observed_at_ = 0;
  // Keep the highest observed durable revision but never reuse a cached
  // load for the next owner. Both workers must actually leave the kernel.
  const bool done = usage_.Detach();
  retired_ = reader_.Park() && done;
  return retired_;
}
}  // namespace q4t::service::native::managed_limits
