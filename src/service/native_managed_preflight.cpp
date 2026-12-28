#include "native_managed_preflight.h"

#include "q4t/runtime/system_memory.h"

namespace q4t::service::native::managed {
namespace {
constexpr auto kInvalid = "invalid managed launch attempt";
constexpr auto kWait = "waiting_for_launch_preflight";
}  // namespace

profiles::Sample LaunchAttempt::ReadHost() {
  const auto sampled = Now();
  const auto host = runtime::ReadSystemMemory();
  if (!host.valid) return {};
  return {host.total_bytes, host.available_bytes, sampled};
}

LaunchAttempt::LaunchAttempt(PublishedInputs& inputs, uint64_t previous,
                             profiles::Floors floors, bool memory_fault,
                             Reader reader)
    : inputs_(inputs),
      worker_({inputs.Plan().state, inputs.Plan().service, inputs.Profiles(),
               inputs.Plan().root.Get()},
              SystemId("boot_id")),
      previous_(previous),
      floors_(floors),
      memory_fault_(memory_fault),
      read_(std::move(reader)) {
  Check(read_ && previous_ < INT64_MAX, kInvalid);
}

bool LaunchAttempt::Close() {
  closed_ = true;
  return worker_.Close();
}

profiles::Decision LaunchAttempt::Recheck(const Guard& live) {
  const profiles::Decision wait{false, {}, kWait};
  if (!prepared_at_ || closed_ || !live || !live()) return wait;
  const auto sample = read_();
  // A device or resource observation can expire during the read itself.
  if (!live()) return wait;
  sampled_at_ = sample.ns;
  if (!Fresh()) return wait;
  auto current = profiles::Cold(policy_, inputs_.Profiles(), sample, floors_,
                                memory_fault_);
  // A deferred grant owns exactly one capacity and credential. Never
  // retarget a pending primary grant to light or reverse a resume_light.
  if (!current.ready || current.target != target_) return wait;
  return current;
}

bool LaunchAttempt::Fresh() const {
  const auto now = Now();
  return sampled_at_ > prepared_at_ && sampled_at_ <= now &&
         now - sampled_at_ <= 2'000'000'000;
}

bool LaunchAttempt::BeforeGrant(const Guard& live) {
  if (!prepared_at_ || !live || !live()) return false;
  inputs_.VerifySelection(policy_);
  bool empty = false;
  return NoChildren(&empty).ok() && empty && Recheck(live).ready;
}

bool LaunchAttempt::Prepare(const Guard& live) {
  Check(!closed_ && !generation_ && live, kInvalid);
  prepared_at_ = 0;
  target_.clear();
  if (!live()) return false;
  const auto sample = read_();
  if (!live()) return false;
  const auto selected = worker_.Preflight(Now(), sample, floors_, memory_fault_,
                                          previous_, &policy_);
  if (!selected.ready) return false;
  prepared_at_ = Now();
  target_ = selected.target;
  return BeforeGrant(live);
}

bool LaunchAttempt::Step(Session& session, const Guard& launch,
                         const managed_limits::Migration& migration,
                         const Guard& probe, const Guard& checkpoint) {
  Check(!closed_ && launch && session.Uses(inputs_.Plan()) &&
            (!owner_ || owner_ == &session),
        kInvalid);
  owner_ = &session;
  session.Heartbeat();
  if (!generation_) {
    Check(!session.Granted() && session.Generation() == previous_, kInvalid);
    // A lost prerequisite must not pause the timeout or reaping of an
    // existing reader. Starting a new one still requires a live guard.
    worker_.Step(Now(), false);
    const auto fault = session.Fault();
    const bool required = session.NeedsProbeCheck();
    if (!required && fault != FaultResult::kNone &&
        fault != FaultResult::kRecorded && fault != FaultResult::kProbePassed)
      return false;
    if (required && !probe) return false;
    if (!Prepare(required ? probe : launch)) return false;
    if (required &&
        !session.AdvanceProbe([&] { return BeforeGrant(probe); }, checkpoint))
      return false;
    if (!session.Authorize([&] { return BeforeGrant(launch); })) return false;
    generation_ = session.Generation();
  }
  Check(session.Granted() && session.Generation() == generation_, kInvalid);
  const bool launched = inputs_.Start(
      session, policy_, [&] { return Recheck(launch); }, migration,
      [&] { return launch() && Fresh(); });
  if (launched) closed_ = true;
  return launched;
}
}  // namespace q4t::service::native::managed
