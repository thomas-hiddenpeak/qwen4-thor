// q4t-outer-recovery-v1. Only an owned runtime can supply live proof.
// Observation loss is deliberately absent from this decision interface.
#include "native_outer.h"

#include <stdexcept>

#include "native_access.h"
#include "native_recovery.h"
#include "native_resource.h"

namespace q4t::service::native::outer {
namespace {
using profiles::Canonical;
using profiles::Member;
using profiles::Sha;
using profiles::Stamp;
using w::Boolean;
using w::HasKeys;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kFormat = "q4t-outer-recovery-v1";
constexpr auto kInvalid = "invalid outer recovery state";
constexpr auto kChanged = "outer recovery binding changed";
constexpr auto kConflict = "outer recovery transaction conflict";
constexpr uint64_t kWindow = 900'000'000'000;
constexpr uint64_t kCooldown = 30'000'000'000;
constexpr const char* kRoles[] = {"controller", "model", "gateway"};

Json& Edit(Json& value, std::string_view field) {
  for (auto& [key, item] : value.object)
    if (key == field) return item;
  throw std::runtime_error(kInvalid);
}
bool Flag(const Json& value, const char* field) {
  const auto& flag = Member(value, field);
  Check(flag.IsBool(), kInvalid);
  return flag.boolean;
}
bool Roles(const Json& value) {
  return HasKeys(value, {"controller", "model", "gateway"});
}
bool Empty(const Json& core) {
  for (auto role : kRoles)
    if (!Member(Member(core, "active"), role).IsNull()) return false;
  return true;
}
bool Operation(std::string_view op) {
  return op == "configure" || op == "request" || op == "spawned" ||
         op == "retired" || op == "prepare_reboot" || op == "advance_reboot" ||
         op == "acknowledge";
}
void Owner(const Json& v, const std::string& boot) {
  Check(HasKeys(v, {"pid", "start_ticks", "boot_id"}) && Integer(v, "pid") &&
            Integer(v, "start_ticks") && Text(v, "boot_id") == boot,
        kInvalid);
}
void Custody(const Json& v, const std::string& boot) {
  Check(HasKeys(v, {"supervisor", "instance_token", "tree_scope"}) &&
            AccessUuid(Text(v, "instance_token")) &&
            AccessUuid(Text(v, "tree_scope")),
        kInvalid);
  Owner(Member(v, "supervisor"), boot);
}
void Resource(const Json& v, const std::string& service,
              const std::string& boot) {
  resources::Validate(v);
  const auto& p = Member(v, "publication");
  Check(Text(p, "service_id") == service &&
            Text(Member(p, "record"), "boot_id") == boot,
        kChanged);
}

void Pending(const Json& p, const std::string& service, uint64_t total) {
  if (p.IsNull()) return;
  const auto boot = Text(p, "boot_id");
  const auto& generations = Member(p, "core_generations");
  Check(p.IsObject() && p.object.size() == 10u + p.Has("resource") &&
            AccessUuid(boot) && AccessUuid(Text(p, "ticket")) &&
            Integer(p, "serial") == total && total && Roles(generations),
        kInvalid);
  Sha(p, "manifest_sha256");
  Sha(p, "core_sha256");
  const auto revision = Integer(p, "core_revision");
  for (auto role : kRoles) Integer(generations, role);
  Custody(Member(p, "custody"), boot);
  if (p.Has("resource")) Resource(Member(p, "resource"), service, boot);
  if (!Member(p, "owner").IsNull()) Owner(Member(p, "owner"), boot);
  const auto& c = Member(p, "cleanup");
  if (c.IsNull()) return;
  const auto epoch = Text(c, "boot_id");
  const auto& after = Member(c, "core_generations");
  const auto& slots = Member(c, "slots");
  Check(c.IsObject() && c.object.size() == 4u + c.Has("resource") &&
            AccessUuid(epoch) && epoch != boot &&
            Integer(c, "core_revision") >= revision && Roles(after) &&
            Roles(slots),
        kInvalid);
  for (auto role : kRoles) {
    const auto generation = Integer(after, role);
    Check(generation >= Integer(generations, role), kChanged);
    const auto& slot = Member(slots, role);
    if (slot.IsNull()) continue;
    Check(HasKeys(slot, {"ticket", "generation", "owner"}) &&
              AccessUuid(Text(slot, "ticket")) &&
              generation > Integer(generations, role) &&
              Integer(slot, "generation") == generation,
          kChanged);
    if (!Member(slot, "owner").IsNull()) Owner(Member(slot, "owner"), boot);
  }
  if (c.Has("resource"))
    resources::Successor(Member(p, "resource"), Member(c, "resource"), epoch);
}
Json Clock(const Stamp& stamp, uint64_t logical) {
  Check(AccessUuid(stamp.boot) && stamp.ns <= INT64_MAX, kInvalid);
  return Object({{"boot_id", String(stamp.boot)},
                 {"monotonic_ns", Unsigned(stamp.ns)},
                 {"logical_ns", Unsigned(logical)}});
}
}  // namespace

Json Initial(const std::string& service, const Stamp& stamp) {
  Check(AccessUuid(service), kInvalid);
  Json starts;
  starts.type = Json::Type::kArray;
  return Object({{"format", String(kFormat)},
                 {"revision", Unsigned(0)},
                 {"service_id", String(service)},
                 {"enabled", Boolean(false)},
                 {"clock", Clock(stamp, 0)},
                 {"total", Unsigned(0)},
                 {"starts", starts},
                 {"pending", Json{}},
                 {"protected", Boolean(false)},
                 {"last", Json{}}});
}

void Validate(const Json& v, const std::string& service) {
  Check(HasKeys(v, {"format", "revision", "service_id", "enabled", "clock",
                    "total", "starts", "pending", "protected", "last"}) &&
            Text(v, "format") == kFormat && AccessUuid(service) &&
            Text(v, "service_id") == service,
        kInvalid);
  const auto total = Integer(v, "total");
  const auto revision = Integer(v, "revision");
  Flag(v, "protected");
  Flag(v, "enabled");
  const auto& clock = Member(v, "clock");
  Check(total <= revision &&
            HasKeys(clock, {"boot_id", "monotonic_ns", "logical_ns"}) &&
            AccessUuid(Text(clock, "boot_id")),
        kInvalid);
  Integer(clock, "monotonic_ns");
  const auto now = Integer(clock, "logical_ns");
  const auto& starts = Member(v, "starts");
  Check(starts.IsArray() && starts.array.size() <= 3, kInvalid);
  uint64_t serial = 0, previous = 0;
  for (const auto& entry : starts.array) {
    const auto at = Integer(entry, "at");
    const auto n = Integer(entry, "serial");
    Check(HasKeys(entry, {"serial", "at", "ticket"}) &&
              AccessUuid(Text(entry, "ticket")) && n && n <= total &&
              at <= now && now - at < kWindow &&
              (!serial || (n == serial + 1 && at >= previous &&
                           at - previous >= kCooldown)),
          kInvalid);
    serial = n;
    previous = at;
  }
  Check(!serial || serial == total, kInvalid);
  Pending(Member(v, "pending"), service, total);
  const auto& last = Member(v, "last");
  Check(last.IsNull() == (revision == 0), kInvalid);
  if (revision)
    Check(HasKeys(last, {"operation", "args", "result"}) &&
              Operation(Text(last, "operation")) &&
              Member(last, "args").IsObject() &&
              Member(last, "result").IsObject(),
          kInvalid);
  Check(Canonical(v).size() <= w::kMaxFrame, kInvalid);
}

namespace {
uint64_t Tick(Json& v, const Stamp& stamp) {
  auto& clock = Edit(v, "clock");
  auto now = Integer(clock, "logical_ns");
  if (Text(clock, "boot_id") == stamp.boot) {
    const auto prior = Integer(clock, "monotonic_ns");
    Check(stamp.ns >= prior && stamp.ns - prior <= INT64_MAX - now, kConflict);
    now += stamp.ns - prior;
  }
  clock = Clock(stamp, now);
  std::erase_if(Edit(v, "starts").array, [&](const auto& e) {
    return now - Integer(e, "at") >= kWindow;
  });
  return now;
}
Json Denied(const char* reason) {
  return Object({{"allowed", Boolean(false)}, {"reason", String(reason)}});
}
Json Request(Json& v, const Json& args, const Stamp& stamp, uint64_t now) {
  const auto& core = Member(args, "core");
  const auto ticket = Text(args, "ticket");
  Check(args.IsObject() && args.object.size() == 6u + args.Has("resource") &&
            AccessUuid(ticket),
        kInvalid);
  Sha(args, "manifest_sha256");
  const bool clean = Flag(args, "cleanup_verified");
  const bool valid = Flag(args, "identity_valid");
  Custody(Member(args, "custody"), stamp.boot);
  if (args.Has("resource"))
    Resource(Member(args, "resource"), Text(v, "service_id"), stamp.boot);
  if (!Flag(v, "enabled")) return Denied("disabled");
  if (Text(core, "desired") != "RUNNING") return Denied("operator_intent");
  if (!Member(core, "quarantine").IsNull()) return Denied("core_protected");
  if (!Empty(core) || !Member(v, "pending").IsNull())
    return Denied("unreconciled_attempt");
  if (!clean || !valid) return Denied("preflight_incomplete");
  if (Flag(v, "protected")) return Denied("outer_protected");
  auto& starts = Edit(v, "starts").array;
  if (starts.size() >= 3) {
    Edit(v, "protected") = Boolean(true);
    return Denied("start_limit");
  }
  if (!starts.empty() && now - Integer(starts.back(), "at") < kCooldown)
    return Denied("cooldown");
  for (const auto& entry : starts)
    Check(Text(entry, "ticket") != ticket, kConflict);
  const auto serial = Unsigned(Integer(v, "total") + 1);
  Edit(v, "total") = serial;
  starts.push_back(Object(
      {{"serial", serial}, {"at", Unsigned(now)}, {"ticket", String(ticket)}}));
  auto& pending = Edit(v, "pending");
  pending = Object({{"ticket", String(ticket)},
                    {"serial", serial},
                    {"boot_id", String(stamp.boot)},
                    {"manifest_sha256", Member(args, "manifest_sha256")},
                    {"core_sha256", String(Digest(Canonical(core)))},
                    {"core_revision", Member(core, "revision")},
                    {"core_generations", Member(core, "generations")},
                    {"custody", Member(args, "custody")},
                    {"owner", Json{}},
                    {"cleanup", Json{}}});
  if (args.Has("resource"))
    pending.object.emplace_back("resource", Member(args, "resource"));
  return Object({{"allowed", Boolean(true)},
                 {"ticket", String(ticket)},
                 {"serial", serial}});
}

Json Project(const Json& slot) {
  return Object({{"ticket", Member(slot, "ticket")},
                 {"generation", Member(slot, "generation")},
                 {"owner", Member(slot, "owner")}});
}
Json Reboot(Json& pending, const Json& args, const Stamp& stamp, bool advance) {
  const auto& core = Member(args, "core");
  const auto& gens = Member(core, "generations");
  const auto& active = Member(core, "active");
  const auto old = Text(pending, "boot_id");
  const auto revision = Integer(core, "revision");
  Check(args.IsObject() && args.object.size() == 2u + args.Has("resource") &&
            old != stamp.boot &&
            args.Has("resource") == pending.Has("resource"),
        kChanged);
  if (args.Has("resource"))
    resources::Successor(Member(pending, "resource"), Member(args, "resource"),
                         stamp.boot);
  auto& cleanup = Edit(pending, "cleanup");
  if (advance) {
    Check(Text(cleanup, "boot_id") != stamp.boot &&
              revision >= Integer(cleanup, "core_revision") &&
              Canonical(gens) == Canonical(Member(cleanup, "core_generations")),
          kChanged);
    for (auto role : kRoles) {
      const auto& slot = Member(active, role);
      if (!slot.IsNull())
        Check(Canonical(Project(slot)) ==
                  Canonical(Member(Member(cleanup, "slots"), role)),
              kChanged);
    }
    Edit(cleanup, "boot_id") = String(stamp.boot);
  } else {
    const auto prior = Integer(pending, "core_revision");
    Check(cleanup.IsNull() &&
              (revision > prior ||
               (revision == prior &&
                Digest(Canonical(core)) == Sha(pending, "core_sha256"))),
          kChanged);
    Json slots = Object({});
    for (auto role : kRoles) {
      const auto generation =
          Integer(Member(pending, "core_generations"), role);
      Check(Integer(gens, role) >= generation, kChanged);
      const auto& slot = Member(active, role);
      if (!slot.IsNull()) {
        const auto& owner = Member(slot, "owner");
        Check(Integer(slot, "generation") > generation &&
                  (owner.IsNull()
                       ? (Text(Member(core, "clock"), "boot_id") == old ||
                          args.Has("resource"))
                       : Text(owner, "boot_id") == old),
              kChanged);
      }
      slots.object.emplace_back(role, slot.IsNull() ? Json{} : Project(slot));
    }
    cleanup = Object({{"boot_id", String(stamp.boot)},
                      {"core_revision", Unsigned(revision)},
                      {"core_generations", gens},
                      {"slots", slots}});
  }
  if (args.Has("resource")) {
    if (cleanup.Has("resource"))
      Edit(cleanup, "resource") = Member(args, "resource");
    else
      cleanup.object.emplace_back("resource", Member(args, "resource"));
  }
  return Object({{advance ? "advanced" : "prepared", Boolean(true)},
                 {"device_authorized", Boolean(false)},
                 {"model_actions", Boolean(false)}});
}

Json Apply(Json& v, const std::string& op, const Json& args, const Stamp& stamp,
           uint64_t now) {
  if (op == "configure") {
    Check(HasKeys(args, {"enabled"}), kInvalid);
    Edit(v, "enabled") = Boolean(Flag(args, "enabled"));
    return Object({{"enabled", Member(v, "enabled")},
                   {"automatic_start", Boolean(false)}});
  }
  if (op == "request" || op == "acknowledge" || op == "prepare_reboot" ||
      op == "advance_reboot")
    recovery::Validate(Member(args, "core"), Text(v, "service_id"));
  if (op == "request") return Request(v, args, stamp, now);
  auto& pending = Edit(v, "pending");
  if (op == "acknowledge") {
    const auto& core = Member(args, "core");
    Check(HasKeys(args, {"core"}) && !Flag(v, "enabled") &&
              Flag(v, "protected") && pending.IsNull() &&
              Text(core, "desired") == "STOPPED" && Empty(core),
          kConflict);
    Edit(v, "protected") = Boolean(false);
    return Object(
        {{"acknowledged", Boolean(true)}, {"budget_preserved", Boolean(true)}});
  }
  Check(Text(args, "ticket") == Text(pending, "ticket"), kChanged);
  if (op == "prepare_reboot" || op == "advance_reboot")
    return Reboot(pending, args, stamp, op == "advance_reboot");
  if (op == "spawned") {
    Check(HasKeys(args, {"ticket", "owner"}) &&
              Member(pending, "owner").IsNull() &&
              Text(pending, "boot_id") == stamp.boot,
          kConflict);
    Owner(Member(args, "owner"), stamp.boot);
    Edit(pending, "owner") = Member(args, "owner");
  } else {
    Check(op == "retired" && HasKeys(args, {"ticket", "verified"}) &&
              Flag(args, "verified"),
          kConflict);
    pending = Json{};
  }
  return Object({{"recorded", Boolean(true)}});
}
}  // namespace

Json Change(Json v, const std::string& op, const Json& args,
            const Stamp& stamp) {
  const auto service = Text(v, "service_id");
  Validate(v, service);
  const auto revision = Integer(v, "revision");
  Check(revision < INT64_MAX && Operation(op), kInvalid);
  const auto now = Tick(v, stamp);
  auto result = Apply(v, op, args, stamp, now);
  Edit(v, "revision") = Unsigned(revision + 1);
  Edit(v, "last") =
      Object({{"operation", String(op)}, {"args", args}, {"result", result}});
  Validate(v, service);
  return v;
}

void CheckTransition(const Json& previous, const Json& next) {
  Validate(next, Text(previous, "service_id"));
  const auto& last = Member(next, "last");
  const auto& clock = Member(next, "clock");
  const auto expected =
      Change(previous, Text(last, "operation"), Member(last, "args"),
             {Text(clock, "boot_id"), Integer(clock, "monotonic_ns")});
  Check(Canonical(expected) == Canonical(next), kConflict);
}
}  // namespace q4t::service::native::outer
