#include "native_profile_health.h"

#include <algorithm>

#include "native_access.h"

namespace q4t::service::native::profiles {
namespace {
constexpr uint64_t kSecond = 1'000'000'000;
constexpr uint64_t kAge = 2 * kSecond;
constexpr auto kInvalid = "invalid profile observation";

void CountersValid(const Json& object) {
  Check(
      object.IsObject() && !object.object.empty() && object.object.size() <= 32,
      kInvalid);
  for (const auto& [key, value] : object.object) {
    Check(
        !key.empty() && key.size() <= 64 && key.find('\0') == std::string::npos,
        kInvalid);
    Integer(object, key.c_str());
  }
}
}  // namespace

Monitor::Monitor(Runtime& runtime, std::optional<Domain> domain)
    : runtime_(runtime), domain_(std::move(domain)) {
  if (domain_)
    Check(AccessHash(domain_->binding_sha256) && domain_->high_bytes &&
              domain_->max_bytes >= domain_->high_bytes &&
              domain_->max_bytes <= INT64_MAX && domain_->max_tasks &&
              domain_->max_tasks <= INT64_MAX,
          kInvalid);
}

void Monitor::CheckSample(const Json& row, uint64_t now,
                          const std::string& digest) {
  const auto high = Integer(row, "high_bytes");
  const auto max = Integer(row, "max_bytes");
  Check(high && high <= max, kInvalid);
  Read(row, now, false, Domain{digest, high, max, 0});
}

Monitor::Counters Monitor::Read(const Json& row, uint64_t now, bool light,
                                const Domain& domain) {
  Check(
      w::HasKeys(row, {"format", "binding_sha256", "sampled_monotonic_ns",
                       "physical_ram_limit", "physical", "high_bytes",
                       "max_bytes", "memcg", "memory_events", "pids_events"}) &&
          Text(row, "format") == "q4t-native-resource-memory-v1" &&
          Sha(row, "binding_sha256") == domain.binding_sha256 &&
          Integer(row, "high_bytes") == domain.high_bytes &&
          Integer(row, "max_bytes") == domain.max_bytes &&
          Member(row, "physical_ram_limit").IsBool() &&
          !row.GetBool("physical_ram_limit"),
      kInvalid);
  const auto ns = Integer(row, "sampled_monotonic_ns");
  const auto& physical = Member(row, "physical");
  const auto total = Integer(physical, "total_bytes");
  Check(ns <= now && now - ns <= kAge && total &&
            Integer(physical, "available_bytes") <= total,
        kInvalid);
  const auto& usage = Member(row, "memcg");
  const auto& events = Member(row, "memory_events");
  const auto& tasks = Member(row, "pids_events");
  Check(w::HasKeys(usage, {"memory.current", "memory.peak",
                           "memory.swap.current", "pids.current"}),
        kInvalid);
  for (auto* group : {&usage, &events, &tasks}) CountersValid(*group);
  const auto count = Integer(usage, "pids.current");
  Check(!light || (count && count < domain.max_tasks), kInvalid);
  std::optional<uint64_t> group_kill;
  if (events.Has("oom_group_kill"))
    group_kill = Integer(events, "oom_group_kill");
  return {ns,
          Integer(usage, "memory.current"),
          Integer(events, "high"),
          Integer(events, "max"),
          Integer(events, "oom"),
          Integer(events, "oom_kill"),
          Integer(tasks, "max"),
          group_kill};
}

void Monitor::ResetGroup() {
  since_.reset();
  clear_since_.reset();
  prior_.reset();
}

void Monitor::Reset() {
  ResetGroup();
  detector_.reset();
  pending_.clear();
}

bool Monitor::ObserveGroup(const Json* row, uint64_t now, bool light) {
  if (!domain_) return false;
  if (!row) {
    ResetGroup();
    return false;
  }
  Counters next;
  try {
    next = Read(*row, now, light, *domain_);
  } catch (...) {
    ResetGroup();
    return false;
  }
  if (prior_ && prior_->ns == next.ns) {
    if (*prior_ != next) ResetGroup();
    return false;
  }
  if (prior_ && (next.ns < prior_->ns || next.ns - prior_->ns > kAge ||
                 next.high < prior_->high))
    ResetGroup();
  const bool reclaim = prior_ && next.high > prior_->high;
  // Short OOM and task allocation failures can end before the next sample.
  // These interrupt recovery but are not independent downgrade triggers.
  const bool clear = prior_ && !reclaim && prior_->max == next.max &&
                     prior_->oom == next.oom && prior_->kill == next.kill &&
                     prior_->group_kill == next.group_kill &&
                     prior_->denied == next.denied &&
                     next.used < domain_->high_bytes &&
                     extra_ < domain_->high_bytes - next.used;
  if (!clear)
    clear_since_.reset();
  else if (!clear_since_)
    clear_since_ = next.ns;
  prior_ = next;
  if (!reclaim && next.used < domain_->high_bytes) {
    since_.reset();
    return false;
  }
  if (!since_) since_ = next.ns;
  return next.ns - *since_ >= pressure_;
}

Action Monitor::Tick(uint64_t now, const Observation& input) noexcept {
  try {
    const bool receipt_known = runtime_.Ready() != nullptr;
    runtime_.Step(now);
    return Decide(now, input, receipt_known);
  } catch (...) {
    Reset();
    return Action::kHold;
  }
}

Action Monitor::Decide(uint64_t now, const Observation& input,
                       bool receipt_known) {
  const auto* policy = runtime_.Ready();
  // Preserve the clocks during an ordinary promotion write only. A lost
  // worker or an unsuccessful response invalidates the previous baseline.
  const bool writing = !policy && runtime_.resumed_ && !runtime_.resuming_ &&
                       !runtime_.transaction_.IsNull() &&
                       Member(runtime_.state_, "pending").IsNull() &&
                       Text(runtime_.state_, "selected") == "light";
  if (!policy && !writing) {
    Reset();
    return Action::kHold;
  }
  const auto& state = writing ? runtime_.state_ : *policy;
  const auto& pair = Member(state, "profiles");
  const auto& capacity = input.capacity_sha256;
  const bool light = capacity == Sha(pair, "light");
  Check((light != (capacity == Sha(pair, "primary"))) && input.generation &&
            input.generation <= INT64_MAX && input.generation >= generation_ &&
            input.generation >= Integer(state, "completed_generation"),
        kInvalid);
  if (input.generation != generation_ || runtime_.resume_sequence_ != resume_) {
    Reset();
    resume_ = runtime_.resume_sequence_;
    if (input.generation != generation_) {
      generation_ = input.generation;
      capacity_ = capacity;
    }
  }
  Check(capacity_ == capacity, kInvalid);
  const std::string active = light ? "light" : "primary";
  const auto& pending = Member(state, "pending");
  if (!pending.IsNull()) {
    Check(generation_ >= Integer(pending, "source_generation"), kInvalid);
    if (Text(pending, "target") == active) {
      Reset();
      return input.ready && runtime_.Confirm(generation_, capacity)
                 ? Action::kConfirming
                 : Action::kHold;
    }
    Check(Text(pending, "source") == active, kInvalid);
    if (!light) return input.ready ? Action::kDrain : Action::kHold;
  }
  Check(Text(state, "selected") == active, kInvalid);
  if (!detector_) {
    const auto& profiles = runtime_.binding_.profiles;
    detector_.emplace(state, profiles);
    auto required = [&](const char* name) {
      return Integer(Member(Member(profiles, name), "qualification"),
                     "startup_required_bytes");
    };
    extra_ = required("primary") - required("light");
    const auto& config = Member(state, "configuration");
    pressure_ = Integer(config, "pressure_seconds") * kSecond;
    recovery_ = Integer(config, "recovery_seconds") * kSecond;
    hold_ = std::max(Integer(config, "minimum_light_seconds"),
                     Integer(config, "cooldown_seconds")) *
            kSecond;
  }
  const bool pressure =
      ObserveGroup(input.ready ? input.group : nullptr, now, light);
  const bool observe = input.ready && (!light || !domain_ || clear_since_);
  auto plan =
      detector_->Assess(active, observe ? input.host : std::nullopt, now);
  if (!light && pressure)
    plan = Decision{false, "light", "sustained_memory_pressure"};
  if (writing) return Action::kHold;
  if (light && domain_ &&
      (!clear_since_ || prior_->ns - *clear_since_ < recovery_))
    plan.reset();
  if (!pending.IsNull()) {
    const auto id = Text(pending, "request_id");
    if (pending_ != id) {
      // The supplied time predates Step. When this tick received the
      // commit, only the next tick's time can bound concurrent samples.
      if (!receipt_known) return Action::kHold;
      pending_ = id;
      barrier_ = now;
    }
    // A replacement generation must earn its own residency. Both clocks
    // must observe fresh samples after the first read of this receipt.
    if (generation_ > Integer(pending, "source_generation") &&
        now - barrier_ < hold_)
      return Action::kHold;
    return plan && input.host->ns > barrier_ &&
                   (!domain_ || prior_->ns > barrier_)
               ? Action::kDrain
               : Action::kHold;
  }
  if (plan && runtime_.PrepareSwitch(plan->target, plan->reason, generation_))
    return Action::kPreparing;
  return Action::kHold;
}
}  // namespace q4t::service::native::profiles
