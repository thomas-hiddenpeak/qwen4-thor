// Native loopback control. The on-disk envelope is deliberately distinct from
// a qualified package. The Guardian receives the existing core wire protocol.
#include "native_state.h"

#include <algorithm>
#include <stdexcept>

namespace q4t::service::native {
namespace {
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1'000'000'000;
constexpr uint64_t kMinute = 60 * kSecond;
constexpr uint64_t kDay = 1440 * kMinute;

Json& Field(Json& value, const std::string& key) {
  for (auto& [name, item] : value.object)
    if (name == key) return item;
  throw std::runtime_error("missing ledger field");
}
Json Slots(const Settings& settings, const Json& value) {
  auto result = Object({{"controller", value}, {"model", value}});
  if (!settings.ingress_path.empty())
    result.object.emplace_back("gateway", value);
  return result;
}
Json List() {
  Json array;
  array.type = Json::Type::kArray;
  return array;
}
uint64_t Time(const Json& value) {
  Check(value.IsNumber(), "invalid attempt timestamp");
  return Number(value.str, INT64_MAX);
}
uint64_t Advance(Json& state, uint64_t at, const std::string& boot) {
  const auto last = Integer(state, "at");
  auto now = Integer(state, "logical");
  if (Text(state, "boot") == boot) {
    Check(at >= last && at - last <= INT64_MAX - now, "clock regression");
    now += at - last;
  }
  Check(now <= INT64_MAX - kDay, "ledger time exhausted");
  Field(state, "at") = Unsigned(at);
  Field(state, "boot") = String(boot);
  Field(state, "logical") = Unsigned(now);
  for (auto& [role, times] : Field(state, "attempts").object) {
    const auto window = role == "model" ? kDay : 15 * kMinute;
    std::erase_if(times.array,
                  [&](const Json& v) { return now - Time(v) >= window; });
  }
  return now;
}
// Keep spent authorizations and any later deadline, including across a
// controller replacement. The first cold launch is not a restart attempt.
void DeferModel(Json& state, uint64_t now) {
  const auto& times = Field(Field(state, "attempts"), "model").array;
  const auto count = std::count_if(
      times.begin(), times.end(),
      [&](const Json& t) { return now - Time(t) < 30 * kMinute; });
  auto& deadline = Field(Field(state, "not_before"), "model");
  const auto delay = count == 0 ? 5 : count == 1 ? 20 : 60;
  deadline = Unsigned(std::max(Time(deadline), now + delay * kSecond));
}

Json Grant(Json& state, const Json& args, const std::string& role,
           const std::string& ticket, uint64_t now) {
  const bool model = role == "model";
  const bool gateway = role == "gateway";
  Check(w::HasKeys(args, {"role", "proof"}), "invalid grant");
  const auto& proof = *args.Find("proof");
  Check(
      w::HasKeys(proof, {"cleanup_complete", "resources_safe", "identity_valid",
                         "lease_continuous", "device_usable"}),
      "missing proof");
  bool valid = true;
  for (const auto& [key, value] : proof.object)
    valid &=
        value.IsBool() &&
        (value.boolean || (!model && key == "device_usable") ||
         (gateway && (key == "resources_safe" || key == "lease_continuous")));
  auto& slots = Field(state, "active");
  auto& active = Field(slots, role);
  auto& generation = Field(Field(state, "generations"), role);
  auto& times = Field(Field(state, "attempts"), role).array;
  auto& deadline = Field(Field(state, "not_before"), role);
  if (!valid || !active.IsNull() || !Field(state, "quarantine").IsNull() ||
      Text(state, "desired") != "RUNNING" ||
      (model ? Field(slots, "controller").GetString("phase") != "ready"
             : !gateway && !Field(slots, "model").IsNull()))
    return Object({{"allowed", Boolean(false)}, {"reason", String("closed")}});
  uint64_t until = Time(deadline);
  if (now >= until) {
    if (times.size() >= 3) {
      auto earliest =
          Time(times[times.size() - 3]) + (model ? 30 : 15) * kMinute;
      if (earliest > now) until = std::max(earliest, now + 15 * kMinute);
    }
    if (model && times.size() >= 6)
      until = std::max({until, Time(times.front()) + kDay, now + 15 * kMinute});
    deadline = Unsigned(until);
  }
  if (until > now) {
    return Object(
        {{"allowed", Boolean(false)},
         {"reason",
          String(until - now > 60 * kSecond ? "budget_exhausted" : "cooldown")},
         {"retry_after_ns", Unsigned(until - now)}});
  }
  const auto current = Time(generation);
  Check(current < INT64_MAX, "generation exhausted");
  if (current) times.push_back(Unsigned(now));
  generation = Unsigned(current + 1);
  active = Object({{"generation", generation},
                   {"ticket", String(ticket)},
                   {"phase", String("authorized")},
                   {"owner", Json{}}});
  return Object(
      {{"allowed", Boolean(true)}, {"role", String(role)}, {"grant", active}});
}
}  // namespace

Json InitialState(const Settings& settings) {
  return Object({{"policy", String("q4t-recovery-v1")},
                 {"service_id", String(settings.id)},
                 {"revision", Unsigned(0)},
                 {"desired", String("STOPPED")},
                 {"quarantine", Json{}},
                 {"boot", String(SystemId("boot_id"))},
                 {"at", Unsigned(Now())},
                 {"logical", Unsigned(0)},
                 {"active", Slots(settings, Json{})},
                 {"generations", Slots(settings, Unsigned(0))},
                 {"attempts", Slots(settings, List())},
                 {"not_before", Slots(settings, Unsigned(0))},
                 {"last_failure", Json{}}});
}
void Validate(const Settings& settings, const Json& state) {
  Check(w::HasKeys(state,
                   {"policy", "service_id", "revision", "desired", "quarantine",
                    "boot", "at", "logical", "active", "generations",
                    "attempts", "not_before", "last_failure"}) &&
            Text(state, "policy") == "q4t-recovery-v1" &&
            Text(state, "service_id") == settings.id &&
            (Text(state, "desired") == "STOPPED" ||
             Text(state, "desired") == "RUNNING") &&
            Text(state, "boot").size() == 36 &&
            (state.Find("quarantine")->IsNull() ||
             state.Find("quarantine")->IsString()),
        "invalid ledger");
  for (auto key : {"revision", "at", "logical"})
    Check(Integer(state, key) <= INT64_MAX, "invalid ledger counter");
  for (auto key : {"active", "generations", "attempts", "not_before"})
    Check(
        settings.ingress_path.empty()
            ? w::HasKeys(*state.Find(key), {"model", "controller"})
            : w::HasKeys(*state.Find(key), {"model", "controller", "gateway"}),
        "invalid role set");
  for (auto role : {"controller", "model", "gateway"}) {
    if (std::string_view(role) == "gateway" && settings.ingress_path.empty())
      continue;
    auto generation = Integer(*state.Find("generations"), role);
    Check(generation <= Integer(state, "revision") &&
              Integer(*state.Find("not_before"), role) <= INT64_MAX,
          "invalid generation");
    const auto& slot = *state.Find("active")->Find(role);
    if (!slot.IsNull()) {
      Check(w::HasKeys(slot, {"ticket", "generation", "phase", "owner"}) &&
                Text(slot, "ticket").size() == 36 && generation > 0 &&
                Integer(slot, "generation") == generation,
            "invalid active grant");
      const auto phase = Text(slot, "phase");
      const auto& owner = *slot.Find("owner");
      Check(
          (phase == "authorized" && owner.IsNull()) ||
              ((phase == "ready" || phase == "spawned") &&
               w::HasKeys(owner, {"pid", "start_ticks", "boot_id"}) &&
               Integer(owner, "pid") > 0 && Integer(owner, "start_ticks") > 0 &&
               Text(owner, "boot_id") == Text(state, "boot")),
          "invalid grant owner");
    }
    const auto& times = *state.Find("attempts")->Find(role);
    Check(times.IsArray() &&
              times.array.size() <= (std::string(role) == "model" ? 6U : 3U),
          "invalid attempts");
    uint64_t last = 0;
    for (const auto& t : times.array) {
      Check(Time(t) >= last && Time(t) <= Integer(state, "logical"),
            "invalid attempt time");
      last = Time(t);
    }
  }
  const auto& fault = *state.Find("last_failure");
  Check(fault.IsNull() ||
            (fault.IsNumber() && Time(fault) > 0 &&
             Time(fault) <= Integer(*state.Find("generations"), "model")),
        "invalid fault");
}
Json Apply(Json& state, const Json& request, uint64_t at,
           const std::string& boot) {
  Check(
      w::HasKeys(request, {"id", "expected_revision", "operation", "args"}) &&
          Integer(request, "expected_revision") == Integer(state, "revision") &&
          Integer(state, "revision") < INT64_MAX &&
          Text(request, "id").size() == 36,
      "stale transaction");
  const auto operation = Text(request, "operation");
  const auto& args = *request.Find("args");
  const auto now = Advance(state, at, boot);
  Field(state, "revision") = Unsigned(Integer(state, "revision") + 1);
  if (operation == "desired") {
    const auto desired = Text(args, "state");
    Check(w::HasKeys(args, {"state"}) &&
              (desired == "STOPPED" ||
               (desired == "RUNNING" && Field(state, "quarantine").IsNull())),
          "invalid desired state");
    Field(state, "desired") = String(desired);
    return Object({{"desired", String(desired)}});
  }
  if (operation == "quarantine" || operation == "fault") {
    auto& quarantine = Field(state, "quarantine");
    if (operation == "quarantine") {
      const auto reason = Text(args, "reason");
      Check(w::HasKeys(args, {"reason"}) && QuarantineReason(reason),
            "invalid quarantine");
      if (quarantine.IsNull()) quarantine = String(reason);
    } else {
      const auto generation = Integer(args, "generation");
      auto& failure = Field(state, "last_failure");
      Check(w::HasKeys(args, {"generation", "fingerprint", "unknown"}) &&
                args.GetBool("unknown") &&
                Text(args, "fingerprint").size() == 64 &&
                generation == Integer(Field(Field(state, "active"), "model"),
                                      "generation") &&
                (failure.IsNull() || generation > Time(failure)),
            "invalid model fault");
      if (!failure.IsNull() && quarantine.IsNull())
        quarantine = String("unknown_exit_repeated");
      failure = Unsigned(generation);
      DeferModel(state, now);
    }
    return Object({{"quarantine", quarantine}});
  }
  const auto role = Text(args, "role");
  Check(role == "model" || role == "controller" ||
            (role == "gateway" && Field(state, "active").Has("gateway")),
        "invalid role");
  if (operation == "authorize")
    return Grant(state, args, role, Text(request, "id"), now);
  auto& active = Field(Field(state, "active"), role);
  Check(Text(active, "ticket") == Text(args, "ticket"), "invalid ticket");
  if (operation == "spawned") {
    Check(w::HasKeys(args, {"role", "ticket", "owner"}) &&
              Text(active, "phase") == "authorized",
          "grant consumed");
    Field(active, "owner") = *args.Find("owner");
    Field(active, "phase") = String("spawned");
  } else if (operation == "retired" && args.Has("startup_wait")) {
    Check(role == "model" && Text(active, "phase") == "spawned" &&
              w::HasKeys(args, {"role", "ticket", "verified", "startup_wait",
                                "startup_floor_mib"}) &&
              args.GetBool("verified") &&
              Text(args, "startup_wait") == "memory" &&
              Integer(args, "startup_floor_mib") <= (uint64_t{1} << 44),
          "invalid startup deferral");
    DeferModel(state, now);
    active = Json{};
  } else {
    Check(w::HasKeys(args, {"role", "ticket", "verified"}) &&
              args.GetBool("verified"),
          "missing verification");
    if (operation == "ready") {
      Check(Text(active, "phase") == "spawned" &&
                Text(state, "desired") == "RUNNING" &&
                Field(state, "quarantine").IsNull(),
            "not ready");
      Field(active, "phase") = String("ready");
    } else {
      Check(operation == "retired" &&
                (role != "controller" ||
                 Field(Field(state, "active"), "model").IsNull()),
            "retirement denied");
      active = Json{};
    }
  }
  return Object({{"recorded", Boolean(true)}});
}
}  // namespace q4t::service::native
