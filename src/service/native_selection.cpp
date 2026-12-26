#include "native_selection.h"

#include <algorithm>
#include <set>
#include <stdexcept>

#include "native_access.h"

namespace q4t::service::native::profiles {
namespace {
using w::Object;
using w::String;
using w::Unsigned;
constexpr uint64_t kSecond = 1000000000;
constexpr uint64_t kHour = 3600 * kSecond, kDay = 24 * kHour;
constexpr auto kV1 = "q4t-profile-selection-v1";
constexpr auto kV2 = "q4t-profile-selection-v2";
constexpr auto kInvalid = "invalid recovery selection";
constexpr auto kHistory = "invalid recovery history";
constexpr auto kClock = "invalid recovery clock";

bool Known(const std::string& name) {
  return name == "primary" || name == "light";
}
bool ValidReason(const std::string& target, const std::string& reason) {
  return target == "primary" ? reason == "sustained_memory_recovery"
                             : reason == "cold_memory_capacity" ||
                                   reason == "sustained_memory_pressure" ||
                                   reason == "confirmed_memory_fault";
}
void Pair(const Json& value) {
  Check(w::HasKeys(value, {"primary", "light"}), kInvalid);
  Sha(value, "primary");
  Sha(value, "light");
}
void Set(Json& object, const char* name, Json value) {
  for (auto& [key, prior] : object.object) {
    if (key == name) {
      prior = std::move(value);
      return;
    }
  }
  throw std::runtime_error(kInvalid);
}
uint64_t Add(uint64_t a, uint64_t b) {
  Check(b <= INT64_MAX && a <= INT64_MAX - b,
        "recovery clock or revision overflow");
  return a + b;
}
uint64_t Time(const Json& value) {
  return Integer(Member(value, "clock"), "logical_ns");
}
bool Historical(const Json& value) { return Text(value, "format") == kV2; }

void ValidateHistory(const Json& value, uint64_t now, uint64_t completed) {
  const auto& rows = Member(value, "history");
  const auto& pending = Member(value, "pending");
  const auto* bindings = value.Find("history_bindings");
  Check(rows.IsArray() && rows.array.size() <= 4 &&
            (!bindings || (bindings->IsObject() &&
                           bindings->object.size() == rows.array.size())),
        kHistory);
  std::set<std::string> ids;
  uint64_t prior = 0;
  if (!pending.IsNull()) {
    Check(!rows.array.empty() &&
              Canonical(pending) == Canonical(rows.array.back()) &&
              Text(pending, "source") == Text(value, "selected") &&
              Integer(pending, "source_generation") >= completed,
          kHistory);
  }
  for (const auto& row : rows.array) {
    const auto id = Text(row, "request_id");
    const auto source = Text(row, "source");
    const auto target = Text(row, "target");
    const auto at = Integer(row, "at_logical_ns");
    const auto generation = Integer(row, "source_generation");
    Check(w::HasKeys(row,
                     {"request_id", "source", "target", "reason",
                      "source_generation", "at_logical_ns", "target_sha256"}) &&
              AccessUuid(id) && ids.insert(id).second && Known(source) &&
              Known(target) && source != target &&
              ValidReason(target, Text(row, "reason")) && prior <= at &&
              at <= now,
          kHistory);
    prior = at;
    const auto& original = bindings ? Member(*bindings, id.c_str()) : value;
    const auto& pair = Member(original, "profiles");
    Pair(pair);
    Check(Sha(row, "target_sha256") == Sha(pair, target.c_str()), kHistory);
    if (!bindings) continue;
    const auto registry = Sha(original, "registry_sha256");
    const auto& execution = Member(original, "execution");
    Check(w::HasKeys(original, {"registry_sha256", "profiles", "execution"}) &&
              execution.IsNull() ==
                  (!pending.IsNull() && &row == &rows.array.back()),
          kHistory);
    if (execution.IsNull()) continue;
    const auto capacity = Sha(execution, "capacity_sha256");
    Check(w::HasKeys(execution,
                     {"registry_sha256", "capacity_sha256", "generation"}) &&
              (Sha(execution, "registry_sha256") != registry ||
               capacity == Sha(row, "target_sha256")),
          kHistory);
    // Migrated v1 history has no per-row generation proof.
    if (!Member(execution, "generation").IsNull()) {
      const auto actual = Integer(execution, "generation");
      Check(actual > generation && actual <= completed, kHistory);
    }
  }
}

// Only live observation time earns budget. A new controller must persist
// Resume first, including when the old worker died within this same boot.
uint64_t Advance(Json& value, const Stamp& stamp, bool resume) {
  ValidatePolicy(value);
  const auto& clock = Member(value, "clock");
  const bool same = Text(clock, "boot_id") == stamp.boot;
  const auto before = Integer(clock, "monotonic_ns");
  Check(AccessUuid(stamp.boot) && stamp.ns <= INT64_MAX &&
            (!same || stamp.ns >= before),
        kClock);
  const auto now = Add(Time(value), same && !resume ? stamp.ns - before : 0);
  Set(value, "clock",
      Object({{"boot_id", String(stamp.boot)},
              {"monotonic_ns", Unsigned(stamp.ns)},
              {"logical_ns", Unsigned(now)}}));
  Set(value, "revision", Unsigned(Add(Integer(value, "revision"), 1)));
  return now;
}

uint64_t Required(const Json& bindings, const char* name) {
  return Integer(Member(Member(bindings, name), "qualification"),
                 "startup_required_bytes");
}
bool Available(Sample sample) {
  return sample.total > 0 && sample.total <= INT64_MAX &&
         sample.available <= sample.total;
}
}  // namespace

void ValidatePolicy(const Json& v) {
  const bool historical = Historical(v);
  // Every named field below is mandatory. The size check forbids extensions.
  Check(v.IsObject() && v.object.size() == (historical ? 13u : 12u) &&
            (historical || Text(v, "format") == kV1) &&
            v.Has("history_bindings") == historical,
        kInvalid);
  Integer(v, "revision");
  Integer(v, "not_before_ns");
  Sha(v, "registry_sha256");
  Policy(Member(v, "configuration"));
  Pair(Member(v, "profiles"));
  const auto& clock = Member(v, "clock");
  Check(w::HasKeys(clock, {"boot_id", "monotonic_ns", "logical_ns"}) &&
            AccessUuid(Text(clock, "boot_id")),
        kClock);
  Integer(clock, "monotonic_ns");
  const auto now = Time(v);
  const auto selected = Text(v, "selected");
  Check(Known(selected) &&
            (selected == "primary" ? Member(v, "light_since_ns").IsNull()
                                   : Integer(v, "light_since_ns") <= now),
        kInvalid);
  ValidateHistory(v, now, Integer(v, "completed_generation"));
  Check(Canonical(v).size() <= 32 * 1024, kInvalid);
}

void CheckBindings(const Json& v, const Json& b) {
  ValidatePolicy(v);
  Check(Text(b, "format") == "q4t-profile-bindings-v1" &&
            Sha(v, "registry_sha256") == Sha(b, "registry_sha256") &&
            Digest(Canonical(Member(v, "configuration"))) ==
                Sha(b, "policy_sha256"),
        "recovery registry or policy changed");
  for (auto name : {"primary", "light"}) {
    const auto& q = Member(Member(b, name), "qualification");
    Check(Text(q, "profile") == name &&
              Sha(Member(v, "profiles"), name) == Sha(q, "capacity_sha256"),
          "recovery capacity changed");
  }
  Check(Required(b, "primary") > Required(b, "light") && Required(b, "light"),
        "invalid recovery startup floors");
}

std::string LaunchProfile(const Json& value) {
  ValidatePolicy(value);
  const auto& pending = Member(value, "pending");
  return pending.IsNull() ? Text(value, "selected") : Text(pending, "target");
}

Json Resume(Json value, const Stamp& stamp) {
  Advance(value, stamp, true);
  ValidatePolicy(value);
  return value;
}

Json Prepare(Json value, const Stamp& stamp, const std::string& target,
             const std::string& reason, const std::string& id,
             uint64_t generation) {
  const auto now = Advance(value, stamp, false);
  const auto& config = Member(value, "configuration");
  const auto source = Text(value, "selected");
  Check(Member(value, "pending").IsNull(), "profile_intent_pending");
  Check(Known(target), "unknown_profile");
  Check(source != target, "profile_already_selected");
  Check(now >= Integer(value, "not_before_ns"), "profile_cooldown");
  if (target == "primary")
    Check(now - Integer(value, "light_since_ns") >=
              Integer(config, "minimum_light_seconds") * kSecond,
          "minimum_light_residency");
  auto history = Member(value, "history");
  Json bindings = Object({});
  uint64_t hourly = 0;
  std::erase_if(history.array, [&](const Json& row) {
    const auto row_id = Text(row, "request_id");
    Check(row_id != id, kHistory);
    const auto age = now - Integer(row, "at_logical_ns");
    if (age >= kDay) return true;
    if (age < kHour) ++hourly;
    if (Historical(value))
      bindings.object.emplace_back(
          row_id, Member(Member(value, "history_bindings"), row_id.c_str()));
    return false;
  });
  Check(hourly < Integer(config, "switches_per_hour"), "profile_hour_budget");
  Check(history.array.size() < Integer(config, "switches_per_day"),
        "profile_day_budget");
  Check(ValidReason(target, reason) && AccessUuid(id) &&
            generation >= Integer(value, "completed_generation") &&
            generation <= INT64_MAX,
        kHistory);
  const auto& profiles = Member(value, "profiles");
  auto row = Object({{"request_id", String(id)},
                     {"source", String(source)},
                     {"target", String(target)},
                     {"reason", String(reason)},
                     {"source_generation", Unsigned(generation)},
                     {"at_logical_ns", Unsigned(now)},
                     {"target_sha256", Member(profiles, target.c_str())}});
  if (Historical(value)) {
    bindings.object.emplace_back(
        id, Object({{"registry_sha256", Member(value, "registry_sha256")},
                    {"profiles", profiles},
                    {"execution", Json{}}}));
    Set(value, "history_bindings", std::move(bindings));
  }
  history.array.push_back(row);
  Set(value, "pending", std::move(row));
  Set(value, "history", std::move(history));
  Set(value, "not_before_ns",
      Unsigned(Add(now, Integer(config, "cooldown_seconds") * kSecond)));
  ValidatePolicy(value);
  return value;
}

Json Finish(Json value, const Stamp& stamp, uint64_t generation,
            const std::string& capacity) {
  const auto now = Advance(value, stamp, false);
  const auto& pending = Member(value, "pending");
  Check(!pending.IsNull(), "no pending profile intention");
  const auto target = Text(pending, "target");
  // A deployment can explicitly requalify v2 without rewriting the
  // historical intention. Record the actual execution under the new pair.
  Check(generation > Integer(pending, "source_generation") &&
            generation <= INT64_MAX &&
            capacity == Sha(Member(value, "profiles"), target.c_str()),
        "unconfirmed recovery generation");
  if (Historical(value)) {
    auto bindings = Member(value, "history_bindings");
    const auto id = Text(pending, "request_id");
    auto entry = Member(bindings, id.c_str());
    Set(entry, "execution",
        Object({{"registry_sha256", Member(value, "registry_sha256")},
                {"capacity_sha256", String(capacity)},
                {"generation", Unsigned(generation)}}));
    Set(bindings, id.c_str(), std::move(entry));
    Set(value, "history_bindings", std::move(bindings));
  }
  Set(value, "selected", String(target));
  Set(value, "pending", {});
  Set(value, "completed_generation", Unsigned(generation));
  Set(value, "light_since_ns", target == "light" ? Unsigned(now) : Json{});
  ValidatePolicy(value);
  return value;
}

void CheckTransition(const Json& old, const Json& next) {
  ValidatePolicy(old);
  ValidatePolicy(next);
  const auto& clock = Member(next, "clock");
  Stamp stamp{Text(clock, "boot_id"), Integer(clock, "monotonic_ns")};
  const auto& pending = Member(next, "pending");
  const auto& previous = Member(old, "pending");
  Json expected;
  if (Canonical(pending) == Canonical(previous) &&
      Text(next, "selected") == Text(old, "selected")) {
    expected = Resume(old, stamp);
  } else if (previous.IsNull()) {
    expected = Prepare(old, stamp, Text(pending, "target"),
                       Text(pending, "reason"), Text(pending, "request_id"),
                       Integer(pending, "source_generation"));
  } else {
    expected =
        Finish(old, stamp, Integer(next, "completed_generation"),
               Sha(Member(next, "profiles"), Text(next, "selected").c_str()));
  }
  Check(Canonical(expected) == Canonical(next), "protected selection changed");
}

Decision Cold(const Json& policy, const Json& bindings, Sample observation,
              Floors measured, bool memory_fault) {
  CheckBindings(policy, bindings);
  if (!Available(observation)) return {false, {}, "memory_unknown"};
  const auto selected = LaunchProfile(policy);
  const bool promoting =
      selected == "primary" && !Member(policy, "pending").IsNull();
  const auto floor = [&](const char* name, uint64_t measured_floor) {
    const auto required = Required(bindings, name);
    const auto base = promoting && measured.total == observation.total
                          ? std::max(required, measured_floor)
                          : required;
    return Add(base, measured.bootstrap);
  };
  const auto low = floor("light", measured.light);
  const auto need =
      selected == "primary" ? floor("primary", measured.primary) : low;
  if (observation.available >= need && !(promoting && memory_fault))
    return {true, selected, "qualified_capacity"};
  if (selected == "primary" && observation.available >= low) {
    if (promoting) return {true, "light", "resume_light"};
    return {false, "light", "cold_memory_capacity"};
  }
  return {false, {}, "memory_headroom"};
}

Detector::Detector(const Json& policy, const Json& bindings) {
  CheckBindings(policy, bindings);
  const auto& config = Member(policy, "configuration");
  low_ = Integer(config, "degrade_below_mib") << 20;
  high_ = Add(Integer(config, "recover_above_mib") << 20,
              Required(bindings, "primary") - Required(bindings, "light"));
  pressure_ = Integer(config, "pressure_seconds") * kSecond;
  recovery_ = Integer(config, "recovery_seconds") * kSecond;
}

std::optional<Decision> Detector::Assess(const std::string& selected,
                                         std::optional<Sample> sample,
                                         uint64_t now) {
  Check(Known(selected) && now <= INT64_MAX, "invalid recovery observation");
  constexpr auto gap = 2 * kSecond;
  if (!sample || !Available(*sample) || sample->ns > now ||
      now - sample->ns > gap) {
    last_.reset();
    since_.reset();
    return {};
  }
  if (last_ && sample->ns == *last_) return {};
  if (last_ && (sample->ns < *last_ || sample->ns - *last_ > gap))
    since_.reset();
  last_ = sample->ns;
  const bool reduce = selected == "primary";
  if (reduce ? sample->available >= low_ : sample->available < high_) {
    since_.reset();
    return {};
  }
  if (!since_ || direction_ != selected) {
    direction_ = selected;
    since_ = last_;
  }
  if (*last_ - *since_ < (reduce ? pressure_ : recovery_)) return {};
  if (reduce) return Decision{false, "light", "sustained_memory_pressure"};
  return Decision{false, "primary", "sustained_memory_recovery"};
}
}  // namespace q4t::service::native::profiles
