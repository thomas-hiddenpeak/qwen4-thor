#include "native_managed_usage.h"

#include <algorithm>
#include <array>
#include <string_view>

#include "../server/crypto_blocks.h"
#include "native_access.h"
#include "q4t/server/client_rate_state.h"

namespace q4t::service::native::managed_usage {
namespace {
using profiles::Canonical;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBad = "invalid managed usage journal";
constexpr auto kConflict = "managed usage generation conflict";

uint64_t Clock(const Json& value, const char* key) {
  const auto raw = Text(value, key);
  const auto n = Number(raw, INT64_MAX);
  Check(raw == std::to_string(n), kBad);
  return n;
}

void Owner(const Json& owner) {
  Check(w::HasKeys(owner, {"pid", "start_ticks", "boot_id"}) &&
            Integer(owner, "pid") && Integer(owner, "start_ticks") &&
            AccessUuid(Text(owner, "boot_id")),
        kBad);
}

void Snapshot(const Json& snapshot) {
  server::ClientRateState parsed;
  Check(server::ParseClientRateState(Canonical(snapshot), &parsed).ok(), kBad);
}

bool Matches(const Json& state, const Json& request, bool seal) {
  return Integer(state, "generation") == Integer(request, "generation") &&
         Canonical(Member(state, "owner")) ==
             Canonical(Member(request, "owner")) &&
         Text(state, "phase") == (seal ? "sealed" : "active");
}

Json Begin(const Json& prior, uint64_t generation, const Json& owner,
           uint64_t now) {
  Owner(owner);
  const auto& previous = Member(prior, "owner");
  Check(generation > Integer(prior, "generation") &&
            (previous.IsNull() ||
             Text(previous, "boot_id") != Text(owner, "boot_id") ||
             now >= Clock(prior, "started_ns")),
        kConflict);
  Json source, snapshot;
  // Only an immediate sealed predecessor can contribute a window. A gap
  // or crash consumes the opportunity permanently, including on a retry.
  if (Text(prior, "phase") == "sealed" &&
      Integer(prior, "generation") + 1 == generation) {
    source = Object({{"generation", Member(prior, "generation")},
                     {"boot_id", Member(previous, "boot_id")}});
    snapshot = Member(prior, "snapshot");
  }
  return Object({{"version", Unsigned(1)},
                 {"revision", Unsigned(Integer(prior, "revision") + 1)},
                 {"generation", Unsigned(generation)},
                 {"owner", owner},
                 {"phase", String("active")},
                 {"started_ns", String(std::to_string(now))},
                 {"source", std::move(source)},
                 {"snapshot", std::move(snapshot)}});
}

Json Seal(Json state, const Json& request) {
  Check(Matches(state, request, false), kConflict);
  const auto revision = Integer(state, "revision");
  for (auto& [key, value] : state.object) {
    if (key == "snapshot") value = Member(request, "snapshot");
    if (key == "revision") value = Unsigned(revision + 1);
    if (key == "phase") value = String("sealed");
  }
  return state;
}

void Clear(Json& window) {
  for (auto& [key, value] : window.object) {
    if (key == "window_started") value = Boolean(false);
    if (key == "requests" || key == "tokens" || key == "window_ns")
      value = String("0");
    if (key == "batch") Clear(value);
  }
}
}  // namespace

void Validate(const Json& state) {
  Check(w::HasKeys(state, {"version", "revision", "phase", "generation",
                           "owner", "started_ns", "source", "snapshot"}) &&
            Integer(state, "version") == 1 &&
            Canonical(state).size() <= 64 * 1024,
        kBad);
  const auto revision = Integer(state, "revision");
  const auto phase = Text(state, "phase");
  const auto generation = Integer(state, "generation");
  const auto started = Clock(state, "started_ns");
  const auto& owner = Member(state, "owner");
  const auto& source = Member(state, "source");
  const auto& snapshot = Member(state, "snapshot");
  if (phase == "empty") {
    Check(!revision && !generation && !started && owner.IsNull() &&
              source.IsNull() && snapshot.IsNull(),
          kBad);
    return;
  }
  Owner(owner);
  Check(generation && revision && revision <= server::kMaxClientRevision &&
            started,
        kBad);
  if (!source.IsNull())
    Check(w::HasKeys(source, {"generation", "boot_id"}) &&
              Integer(source, "generation") &&
              Integer(source, "generation") + 1 == generation &&
              AccessUuid(Text(source, "boot_id")),
          kBad);
  if (!snapshot.IsNull()) Snapshot(snapshot);
  if (phase == "active") {
    Check(source.IsNull() == snapshot.IsNull() &&
              (source.IsNull() ||
               Text(source, "boot_id") != Text(owner, "boot_id") ||
               Clock(snapshot, "captured_ns") <= started),
          kBad);
  } else {
    Check(phase == "sealed" && !snapshot.IsNull() &&
              Clock(snapshot, "captured_ns") >= started,
          kBad);
  }
}

void CheckTransition(const Json& previous, const Json& next) {
  Validate(previous);
  Validate(next);
  const auto expected =
      Text(next, "phase") == "active"
          ? Begin(previous, Integer(next, "generation"), Member(next, "owner"),
                  Clock(next, "started_ns"))
          : Seal(previous, next);
  Check(Canonical(expected) == Canonical(next), kConflict);
}

// UUIDv5 is the existing writer's idempotency key, never a credential.
// The 16-byte namespace and this bounded ASCII name fit in one SHA-1 block.
std::string Receipt(const std::string& service, const Json& state) {
  Check(AccessUuid(service), kBad);
  const auto phase = Text(state, "phase");
  Check(phase == "active" || phase == "sealed", kBad);
  const auto name =
      "client-usage:" + std::to_string(Integer(state, "generation")) +
      (phase == "active" ? ":begin" : ":seal");
  constexpr std::string_view hex = "0123456789abcdef";
  std::array<uint8_t, 64> block{};
  size_t digits = 0;
  for (const auto c : service) {
    if (c == '-') continue;
    auto& byte = block[digits++ / 2];
    byte = (byte << 4) | hex.find(c);
  }
  const size_t bytes = 16 + name.size();
  Check(bytes <= 55, kBad);
  std::copy(name.begin(), name.end(), block.begin() + 16);
  block[bytes] = 0x80;
  block[62] = bytes >> 5;
  block[63] = bytes << 3;
  auto sha = crypto::kSha1Initial;
  crypto::Sha1Compress(sha, block.data());
  std::string result;
  for (size_t i = 0; i < 16; ++i) {
    if (i == 4 || i == 6 || i == 8 || i == 10) result += '-';
    uint8_t byte = sha[i / 4] >> (24 - (i % 4) * 8);
    if (i == 6) byte = (byte & 0x0f) | 0x50;
    if (i == 8) byte = (byte & 0x3f) | 0x80;
    result += hex[byte >> 4];
    result += hex[byte & 15];
  }
  return result;
}

Json Next(const Json& previous, const Json& request, uint64_t now) {
  Validate(previous);
  const auto op = Text(request, "op");
  Check(Integer(request, "sequence"), kBad);
  if (op == "load") {
    Check(w::HasKeys(request, {"sequence", "op"}), kBad);
    return previous;
  }
  const bool seal = op == "seal";
  Check(now && now <= INT64_MAX &&
            (seal ? w::HasKeys(request, {"sequence", "op", "generation",
                                         "owner", "snapshot"})
                  : op == "begin" &&
                        w::HasKeys(request,
                                   {"sequence", "op", "generation", "owner"})),
        kBad);
  const auto generation = Integer(request, "generation");
  const auto& owner = Member(request, "owner");
  Owner(owner);
  Check(generation, kBad);
  if (seal) Snapshot(Member(request, "snapshot"));
  if (Matches(previous, request, seal)) {
    CheckResult(request, previous);
    return previous;
  }
  if (seal)
    Check(Clock(Member(request, "snapshot"), "captured_ns") <= now, kBad);
  auto next =
      seal ? Seal(previous, request) : Begin(previous, generation, owner, now);
  Validate(next);
  return next;
}

void CheckResult(const Json& request, const Json& state) {
  Validate(state);
  const bool seal = Text(request, "op") == "seal";
  Check((seal || Text(request, "op") == "begin") &&
            Matches(state, request, seal) &&
            (!seal || Canonical(Member(request, "snapshot")) ==
                          Canonical(Member(state, "snapshot"))),
        kConflict);
}

Json Restore(const Json& state, const std::string& boot, uint64_t now) {
  Validate(state);
  Check(Text(state, "phase") == "active" &&
            Text(Member(state, "owner"), "boot_id") == boot &&
            now <= INT64_MAX && Clock(state, "started_ns") <= now,
        kConflict);
  auto snapshot = Member(state, "snapshot");
  const char* mode = "unknown";
  if (!snapshot.IsNull()) {
    mode = "exact";
    if (Text(Member(state, "source"), "boot_id") != boot) {
      mode = "cross_boot";
      // Keep original schema and lifetime totals even for an empty v2
      // batch pool. The new clock comes from durable activation, not retry.
      for (auto& [key, value] : snapshot.object) {
        if (key == "captured_ns") value = Member(state, "started_ns");
        if (key == "clients")
          for (auto& client : value.array) Clear(client);
      }
      Snapshot(snapshot);
    }
  }
  return Object({{"mode", String(mode)}, {"snapshot", std::move(snapshot)}});
}
}  // namespace q4t::service::native::managed_usage
