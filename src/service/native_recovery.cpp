// Managed restart policy. All timestamps are exact nanoseconds. The clock
// only advances on the same boot. An operator stop never refunds attempts.
#include "native_recovery.h"

#include <algorithm>
#include <set>
#include <stdexcept>

#include "native_access.h"

namespace q4t::service::native::recovery {
namespace {
using profiles::Canonical;
using profiles::Member;
using profiles::Sha;
using w::Boolean;
using w::HasKeys;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kInvalid = "invalid managed recovery record";
constexpr auto kConflict = "managed recovery transaction conflict";
constexpr uint64_t kSecond = 1'000'000'000;
constexpr uint64_t kMinute = 60 * kSecond;
constexpr uint64_t kDay = 1440 * kMinute;
constexpr const char* kRoles[] = {"controller", "model", "gateway"};

Json& Edit(Json& value, std::string_view name) {
  for (auto& [key, item] : value.object)
    if (key == name) return item;
  throw std::runtime_error(kInvalid);
}

uint64_t Time(const Json& value) {
  Check(value.IsNumber(), kInvalid);
  return Number(value.str, INT64_MAX);
}
uint64_t Add(uint64_t now, uint64_t elapsed) {
  Check(elapsed <= INT64_MAX - now, "managed recovery counter overflow");
  return now + elapsed;
}
bool Intent(std::string_view v) {
  return v == "STOPPED" || v == "RUNNING" || v == "MAINTENANCE";
}
bool Reason(std::string_view v) {
  return v == "device_failure" || v == "identity_invalid" ||
         v == "cleanup_failed" || v == "repeated_model_fault" ||
         v == "unknown_exit_repeated" || v == "failure_history_full" ||
         v == "reconciliation_required";
}
void Owner(const Json& value) {
  Check(HasKeys(value, {"pid", "start_ticks", "boot_id"}) &&
            Integer(value, "pid") && Integer(value, "start_ticks") &&
            AccessUuid(Text(value, "boot_id")),
        kInvalid);
}

void Slot(const Json& s, const char* role, uint64_t now) {
  const auto& generations = Member(s, "generations");
  const auto generation = Integer(generations, role);
  Integer(Member(s, "not_before"), role);
  Integer(Member(s, "circuit_until"), role);
  const auto& history = Member(Member(s, "attempts"), role);
  const std::string_view name(role);
  Check(
      history.IsArray() && history.array.size() <= (name == "model" ? 6u : 3u),
      kInvalid);
  uint64_t previous = 0;
  for (const auto& at : history.array) {
    const auto time = Time(at);
    Check(previous <= time && time <= now, kInvalid);
    previous = time;
  }
  const auto& a = Member(Member(s, "active"), role);
  if (a.IsNull()) return;
  Check(HasKeys(a, {"generation", "ticket", "phase", "owner", "ready_at",
                    "controller_generation"}) &&
            generation && Integer(a, "generation") == generation &&
            AccessUuid(Text(a, "ticket")),
        kInvalid);
  const auto controller = Integer(generations, "controller");
  const auto bound = Integer(a, "controller_generation");
  Check(name == "gateway" ? bound <= controller : bound == controller,
        kInvalid);
  const auto phase = Text(a, "phase");
  if (phase == "authorized") {
    Check(Member(a, "owner").IsNull(), kInvalid);
  } else {
    Check(phase == "spawned" || phase == "ready", kInvalid);
    Owner(Member(a, "owner"));
  }
  Check(phase == "ready" ? Integer(a, "ready_at") <= now
                         : Member(a, "ready_at").IsNull(),
        kInvalid);
}

void FaultFields(const Json& args) {
  Check(Integer(args, "generation") && AccessHash(Text(args, "fingerprint")) &&
            Member(args, "unknown").IsBool(),
        kInvalid);
}
}  // namespace

void Validate(const Json& s, const std::string& service) {
  Check(HasKeys(s, {"version", "policy", "service_id", "revision", "desired",
                    "quarantine", "clock", "generations", "active", "attempts",
                    "not_before", "circuit_until", "failures", "last"}) &&
            Integer(s, "version") == 1 && AccessUuid(service) &&
            Text(s, "service_id") == service &&
            Text(s, "policy") == "q4t-recovery-v1" &&
            Intent(Text(s, "desired")) &&
            (Member(s, "quarantine").IsNull() || Reason(Text(s, "quarantine"))),
        kInvalid);
  const auto& clock = Member(s, "clock");
  Check(HasKeys(clock, {"boot_id", "monotonic_ns", "logical_ns"}) &&
            AccessUuid(Text(clock, "boot_id")),
        kInvalid);
  Integer(clock, "monotonic_ns");
  const auto now = Integer(clock, "logical_ns");
  for (auto key :
       {"generations", "active", "attempts", "not_before", "circuit_until"})
    Check(HasKeys(Member(s, key), {"controller", "model", "gateway"}),
          kInvalid);
  for (auto role : kRoles) Slot(s, role, now);
  const auto& failures = Member(s, "failures");
  Check(failures.IsArray() && failures.array.size() <= 16, kInvalid);
  for (const auto& f : failures.array) {
    Check(HasKeys(f, {"generation", "fingerprint", "unknown", "at"}) &&
              Integer(f, "generation") <=
                  Integer(Member(s, "generations"), "model") &&
              Integer(f, "at") <= now,
          kInvalid);
    FaultFields(f);
  }
  const auto& last = Member(s, "last");
  const auto revision = Integer(s, "revision");
  Check(last.IsNull() == (revision == 0), kInvalid);
  if (revision) {
    const auto& reply = Member(last, "reply");
    Check(HasKeys(last, {"id", "digest", "reply"}) &&
              AccessUuid(Text(last, "id")) &&
              HasKeys(reply, {"revision", "result"}) &&
              Integer(reply, "revision") == revision &&
              Member(reply, "result").IsObject(),
          kInvalid);
    Sha(last, "digest");
  }
  Check(Canonical(s).size() <= 65536, kInvalid);
}

namespace {
uint64_t Tick(Json& s, const profiles::Stamp& stamp) {
  auto& clock = Edit(s, "clock");
  auto now = Integer(clock, "logical_ns");
  if (Text(clock, "boot_id") == stamp.boot) {
    const auto last = Integer(clock, "monotonic_ns");
    Check(stamp.ns >= last, "managed recovery clock reversed");
    now = Add(now, stamp.ns - last);
  }
  clock = Object({{"boot_id", String(stamp.boot)},
                  {"monotonic_ns", Unsigned(stamp.ns)},
                  {"logical_ns", Unsigned(now)}});
  for (auto& [role, entries] : Edit(s, "attempts").object) {
    const auto window = role == "model" ? kDay : 15 * kMinute;
    std::erase_if(entries.array,
                  [&](const Json& v) { return now - Time(v) >= window; });
  }
  return now;
}
Json Deny(const char* reason) {
  return Object({{"allowed", Boolean(false)}, {"reason", String(reason)}});
}
Json Wait(const char* reason, uint64_t now, uint64_t until) {
  auto reply = Deny(reason);
  reply.object.emplace_back("retry_at_logical_ns", Unsigned(until));
  reply.object.emplace_back("retry_after_ns", Unsigned(until - now));
  return reply;
}
size_t Recent(const Json& times, uint64_t now) {
  return std::count_if(
      times.array.begin(), times.array.end(),
      [&](const Json& t) { return now - Time(t) < 30 * kMinute; });
}

Json Authorize(Json& s, const Json& args, uint64_t now, const std::string& id) {
  const auto& proof = Member(args, "proof");
  Check(HasKeys(args, {"role", "proof"}) &&
            HasKeys(proof,
                    {"cleanup_complete", "identity_valid", "resources_safe",
                     "device_usable", "lease_continuous"}),
        kInvalid);
  const auto role = Text(args, "role");
  auto& slots = Edit(s, "active");
  auto& slot = Edit(slots, role);
  bool safe = true;
  for (const auto& [key, flag] : proof.object) {
    Check(flag.IsBool(), kInvalid);
    const bool optional = (role != "model" && key == "device_usable") ||
                          (role == "gateway" && (key == "resources_safe" ||
                                                 key == "lease_continuous"));
    safe &= optional || flag.boolean;
  }
  if (Text(s, "desired") != "RUNNING") return Deny("operator_intent");
  if (!Member(s, "quarantine").IsNull()) return Deny("quarantined");
  if (!slot.IsNull()) return Deny("unreconciled_grant");
  if (role == "controller" && !Member(slots, "model").IsNull())
    return Deny("old_model_not_retired");
  if (role == "model") {
    const auto& controller = Member(slots, "controller");
    if (controller.IsNull() || Text(controller, "phase") == "authorized")
      return Deny("controller_not_spawned");
    if (Text(Member(controller, "owner"), "boot_id") !=
        Text(Member(s, "clock"), "boot_id"))
      return Deny("controller_not_current");
  }
  if (!safe) return Deny("preflight_incomplete");
  auto& circuit = Edit(Edit(s, "circuit_until"), role);
  const auto until =
      std::max(Time(circuit), Integer(Member(s, "not_before"), role.c_str()));
  if (now < until) return Wait("cooldown", now, until);
  auto& times = Edit(Edit(s, "attempts"), role);
  auto& entries = times.array;
  uint64_t limit = 0;
  if (role == "model") {
    if (Recent(times, now) >= 3)
      limit = Add(Time(entries[entries.size() - 3]), 30 * kMinute);
    if (entries.size() >= 6)
      limit = std::max(limit, Add(Time(entries.front()), kDay));
  } else if (entries.size() >= 3) {
    limit = Add(Time(entries.front()), 15 * kMinute);
  }
  if (limit) {
    limit = std::max(limit, Add(now, 15 * kMinute));
    circuit = Unsigned(limit);
    return Wait("budget_exhausted", now, limit);
  }
  auto& generations = Edit(s, "generations");
  auto& generation = Edit(generations, role);
  if (Time(generation)) entries.push_back(Unsigned(now));
  generation = Unsigned(Add(Time(generation), 1));
  circuit = Unsigned(0);
  slot = Object({{"generation", generation},
                 {"ticket", String(id)},
                 {"phase", String("authorized")},
                 {"owner", Json{}},
                 {"ready_at", Json{}},
                 {"controller_generation", Member(generations, "controller")}});
  return Object(
      {{"allowed", Boolean(true)}, {"role", String(role)}, {"grant", slot}});
}

void Defer(Json& s, uint64_t now) {
  auto& deadline = Edit(Edit(s, "not_before"), "model");
  const auto count = Recent(Member(Member(s, "attempts"), "model"), now);
  const auto delay = count == 0 ? 5 : count == 1 ? 20 : 60;
  deadline = Unsigned(std::max(Time(deadline), Add(now, delay * kSecond)));
}
Json Fault(Json& s, const Json& args, uint64_t now) {
  Check(HasKeys(args, {"generation", "fingerprint", "unknown"}), kInvalid);
  FaultFields(args);
  const auto generation = Integer(args, "generation");
  if (generation != Integer(Member(s, "generations"), "model"))
    return Deny("stale_generation");
  auto& failures = Edit(s, "failures").array;
  const auto fingerprint = Text(args, "fingerprint");
  for (const auto& f : failures)
    if (Integer(f, "generation") == generation &&
        Text(f, "fingerprint") == fingerprint &&
        f.GetBool("unknown") == args.GetBool("unknown"))
      return Object({{"recorded", Boolean(false)},
                     {"reason", String("duplicate_fault")}});
  auto& quarantine = Edit(s, "quarantine");
  if (failures.size() == 16) {
    quarantine = String("failure_history_full");
    return Deny("quarantined");
  }
  failures.push_back(args);
  failures.back().object.emplace_back("at", Unsigned(now));
  std::set<uint64_t> same, unknown;
  for (const auto& f : failures) {
    if (Text(f, "fingerprint") == fingerprint)
      same.insert(Integer(f, "generation"));
    if (f.GetBool("unknown")) unknown.insert(Integer(f, "generation"));
  }
  if (same.size() >= 2)
    quarantine = String("repeated_model_fault");
  else if (unknown.size() >= 2)
    quarantine = String("unknown_exit_repeated");
  Defer(s, now);
  return Object({{"recorded", Boolean(true)}, {"quarantine", quarantine}});
}

Json Lifecycle(Json& s, const std::string& op, const Json& args, uint64_t now) {
  const auto role = Text(args, "role");
  auto& slots = Edit(s, "active");
  auto& slot = Edit(slots, role);
  Check(Text(slot, "ticket") == Text(args, "ticket"), kConflict);
  const auto phase = Text(slot, "phase");
  const bool open =
      Text(s, "desired") == "RUNNING" && Member(s, "quarantine").IsNull();
  if (op == "stable") {
    Check(HasKeys(args, {"role", "ticket", "successful_request"}) &&
              role == "model" && phase == "ready" && open &&
              args.GetBool("successful_request") &&
              now - Integer(slot, "ready_at") >= 10 * kMinute,
          kConflict);
    Edit(s, "failures").array.clear();
    return Object({{"incident_closed", Boolean(true)},
                   {"budgets_preserved", Boolean(true)}});
  }
  if (op == "spawned") {
    Check(HasKeys(args, {"role", "ticket", "owner"}) && phase == "authorized",
          kConflict);
    const auto& owner = Member(args, "owner");
    Owner(owner);
    Check(Text(owner, "boot_id") == Text(Member(s, "clock"), "boot_id"),
          kConflict);
    Edit(slot, "owner") = owner;
    Edit(slot, "phase") = String("spawned");
  } else {
    const bool pressure = op == "retired" && args.Has("startup_wait");
    Check(args.GetBool("verified") &&
              (pressure ? HasKeys(args, {"role", "ticket", "verified",
                                         "startup_wait"})
                        : HasKeys(args, {"role", "ticket", "verified"})),
          kInvalid);
    if (op == "ready") {
      Check(phase == "spawned" && open, kConflict);
      Edit(slot, "phase") = String("ready");
      Edit(slot, "ready_at") = Unsigned(now);
    } else {
      Check(op == "retired" &&
                (role != "controller" || Member(slots, "model").IsNull()),
            kConflict);
      if (pressure) {
        Check(Text(args, "startup_wait") == "memory" && role == "model" &&
                  phase == "spawned",
              kConflict);
        Defer(s, now);
      }
      slot = Json{};
    }
  }
  return Object({{"recorded", Boolean(true)}});
}

Json Apply(Json& s, const Json& request, uint64_t now) {
  const auto op = Text(request, "operation");
  const auto& args = Member(request, "args");
  if (op == "desired") {
    Check(HasKeys(args, {"state"}) && Intent(Text(args, "state")), kInvalid);
    Edit(s, "desired") = Member(args, "state");
    return Object({{"desired", Member(s, "desired")}});
  }
  if (op == "authorize") return Authorize(s, args, now, Text(request, "id"));
  if (op == "fault") return Fault(s, args, now);
  if (op == "quarantine" || op == "acknowledge") {
    Check(HasKeys(args, {"reason"}) && Reason(Text(args, "reason")), kInvalid);
    auto& quarantine = Edit(s, "quarantine");
    if (op == "quarantine") {
      if (quarantine.IsNull()) quarantine = Member(args, "reason");
      return Object({{"quarantine", quarantine}});
    }
    Check(Text(s, "desired") == "STOPPED" &&
              Text(s, "quarantine") == Text(args, "reason"),
          kConflict);
    for (auto role : kRoles)
      Check(Member(Member(s, "active"), role).IsNull(), kConflict);
    quarantine = Json{};
    return Object({{"acknowledged", Boolean(true)}});
  }
  return Lifecycle(s, op, args, now);
}
}  // namespace

Json Transition(Json s, const Json& request, const profiles::Stamp& stamp) {
  const auto service = Text(s, "service_id");
  Validate(s, service);
  Check(
      AccessUuid(stamp.boot) && stamp.ns <= INT64_MAX &&
          HasKeys(request, {"id", "expected_revision", "operation", "args"}) &&
          AccessUuid(Text(request, "id")) &&
          Member(request, "operation").IsString() &&
          Member(request, "args").IsObject(),
      kInvalid);
  const auto expected = Integer(request, "expected_revision");
  const auto bytes = Canonical(request);
  Check(bytes.size() <= 4096, kInvalid);
  const auto hash = Digest(bytes);
  const auto& last = Member(s, "last");
  // Only an exact replay of the most recent transaction is idempotent.
  // Even a different boot cannot turn this receipt into a second charge.
  if (!last.IsNull() && Text(request, "id") == Text(last, "id")) {
    Check(Sha(last, "digest") == hash, kConflict);
    return s;
  }
  Check(Integer(s, "revision") == expected, kConflict);
  const auto revision = Unsigned(Add(expected, 1));
  const auto now = Tick(s, stamp);
  auto result = Apply(s, request, now);
  Edit(s, "revision") = revision;
  Edit(s, "last") =
      Object({{"id", Member(request, "id")},
              {"digest", String(hash)},
              {"reply", Object({{"revision", revision}, {"result", result}})}});
  Validate(s, service);
  return s;
}
}  // namespace q4t::service::native::recovery
