#include "native_usage_runtime.h"

#include <exception>

#include "native_managed_usage.h"
#include "q4t/server/client_rate_state.h"

namespace q4t::service::native::managed_usage {
namespace {
using profiles::Canonical;
using profiles::Member;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBad = "invalid managed usage session";
}  // namespace

Runtime::Runtime(const std::string& path, const std::string& service, int root,
                 const std::string& boot)
    : io_({path, service, {}, root}, boot,
          profiles::Runtime::IoDomain::kUsage) {}

void Runtime::Attach(uint64_t generation, const Json& owner,
                     uint64_t not_before, uint64_t now) {
  Check(request_.IsNull() && generation > generation_ &&
            generation <= INT64_MAX && now && now >= now_ && now <= INT64_MAX &&
            not_before <= INT64_MAX && io_.child_ < 0 && !io_.closed_ &&
            w::HasKeys(owner, {"pid", "start_ticks", "boot_id"}) &&
            Integer(owner, "pid") && Integer(owner, "start_ticks") &&
            Text(owner, "boot_id") == io_.boot_,
        kBad);
  io_.Unpark();
  request_ = Object({{"op", String("begin")},
                     {"owner", owner},
                     {"generation", Unsigned(generation)}});
  io_.transaction_ = request_;
  generation_ = generation;
  started_ = now_ = now;
  not_before_ = not_before;
}

void Runtime::Step(uint64_t now, bool allow_start) noexcept {
  if (request_.IsNull() || sealed_ || now < now_ || now > INT64_MAX) return;
  now_ = now;
  io_.Step(now, allow_start);
  try {
    const auto* state = io_.Ready();
    if (closing_) {
      if (state) sealed_ = true;
      return;
    }
    if (state) begun_ = true;
    if (!prepared_ && state) {
      try {
        const auto result = Restore(*state, io_.boot_, now);
        plan_ = {Canonical(Member(result, "snapshot")),
                 Text(result, "mode") == "exact"};
        prepared_ = true;
      } catch (const std::exception&) {
        // A replayed activation can lie ahead of this clock. It cannot
        // authorize exact restore or postpone fallback indefinitely.
      }
    }
    if (!prepared_ && now - started_ >= 5'000'000'000) {
      // An uncertain write must never release the conservative gate.
      plan_ = {};
      prepared_ = true;
    }
    // A late begin can permit sealing but must never change a restore
    // payload after an uncertain delivery to the model.
    if (state && !frozen_.IsNull()) {
      io_.transaction_ = Object({{"op", String("seal")},
                                 {"owner", Member(request_, "owner")},
                                 {"generation", Unsigned(generation_)},
                                 {"snapshot", frozen_}});
      io_.Drop();
      closing_ = true;
    }
  } catch (...) {
    // No stop signal or launch authority belongs to a usage helper.
    // Leave uncertain state unavailable to the caller.
  }
}

const UsagePlan* Runtime::Plan() const {
  return !request_.IsNull() && prepared_ &&
                 (plan_.exact || now_ >= not_before_) && frozen_.IsNull()
             ? &plan_
             : nullptr;
}

void Runtime::Seal(const Json& snapshot) {
  server::ClientRateState checked;
  Check(Plan() &&
            server::ParseClientRateState(Canonical(snapshot), &checked).ok() &&
            uint64_t(checked.captured_ns) <= now_,
        kBad);
  frozen_ = snapshot;
}

bool Runtime::Detach() {
  request_ = {};
  frozen_ = {};
  begun_ = prepared_ = closing_ = sealed_ = false;
  plan_ = {};
  return io_.Park();
}
}  // namespace q4t::service::native::managed_usage
