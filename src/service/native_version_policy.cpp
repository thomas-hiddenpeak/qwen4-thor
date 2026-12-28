#include "native_managed_version.h"

#include "native_access.h"
#include "native_registration.h"

namespace q4t::service::native::versions {
namespace {
using profiles::Flag;
using profiles::Member;
using profiles::Sha;
using registration::Same;
using registration::Set;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kInvalid = "invalid managed version transition";

const Json& Payload(const Json& policy, const char* name) {
  return Member(Member(Member(policy, "registry"), "payloads"), name);
}

void Proof(const Json& previous, const Json& proof) {
  const auto& generations = Member(proof, "generations");
  const auto name =
      Member(previous, "switch").IsNull() ? "primary" : "fallback";
  Check(
      w::HasKeys(proof, {"desired", "boot_id", "payload_sha256", "generations",
                         "termination_requested", "independent_observation",
                         "identity_valid", "lease_continuous", "resources_safe",
                         "device_usable"}) &&
          Text(proof, "desired") == "RUNNING" &&
          !Flag(proof, "termination_requested") &&
          Text(proof, "boot_id") == Text(previous, "boot_id") &&
          Sha(proof, "payload_sha256") ==
              Sha(Payload(previous, name), "manifest_sha256") &&
          w::HasKeys(generations, {"model", "controller", "gateway"}),
      kInvalid);
  for (auto key : {"independent_observation", "identity_valid",
                   "lease_continuous", "resources_safe", "device_usable"})
    Check(Flag(proof, key), kInvalid);
  for (auto role : {"model", "controller", "gateway"})
    Integer(generations, role);
}

Json Next(const Json& old) {
  Validate(old);
  auto next = old;
  Set(next, "revision", Unsigned(Integer(old, "revision") + 1));
  return next;
}
}  // namespace

// A persisted operation may predate the current boot. Derive the only
// possible successor from the predecessor, including all spent history.
void Transition(const Json& prior, const Json& next, const std::string& id) {
  Validate(next);
  auto expected = Next(prior);
  Check(AccessUuid(id), kInvalid);
  if (!Same(Member(prior, "switch"), Member(next, "switch"))) {
    const auto& intent = Member(next, "switch");
    Check(
        Member(prior, "switch").IsNull() && Text(intent, "request_id") == id &&
            Text(Member(intent, "fault"), "boot_id") == Text(prior, "boot_id"),
        kInvalid);
    Set(expected, "switch", intent);
    Set(expected, "faults", registration::List({Member(intent, "fault")}));
  } else if (!Same(Member(prior, "completed"), Member(next, "completed"))) {
    Check(Member(prior, "completed").IsNull() &&
              Member(prior, "terminal_fault").IsNull(),
          kInvalid);
    Set(expected, "selected", String("fallback"));
    Set(expected, "completed", Member(next, "completed"));
  } else if (!Same(Member(prior, "terminal_fault"),
                   Member(next, "terminal_fault"))) {
    const auto& event = Member(next, "terminal_fault");
    Check(Member(prior, "terminal_fault").IsNull() &&
              Text(event, "boot_id") == Text(prior, "boot_id"),
          kInvalid);
    Set(expected, "terminal_fault", event);
  } else {
    Set(expected, "boot_id", Member(next, "boot_id"));
  }
  Check(Same(next, expected), kInvalid);
}

Json Advance(const Json& previous, const Json& request,
             const std::string& boot) {
  const auto id = Text(request, "id");
  const auto op = Text(request, "operation");
  const auto& args = Member(request, "args");
  Check(w::HasKeys(request, {"id", "operation", "args", "expected_revision"}) &&
            AccessUuid(boot) && AccessUuid(id) &&
            Integer(request, "expected_revision") ==
                Integer(previous, "revision"),
        kInvalid);
  auto next = Next(previous);
  if (op == "resume") {
    Check(w::HasKeys(args, {"boot_id"}) && Text(args, "boot_id") == boot,
          kInvalid);
    Set(next, "boot_id", String(boot));
  } else {
    const bool spent = !Member(previous, "switch").IsNull();
    Check(Text(previous, "boot_id") == boot &&
              Member(previous, "terminal_fault").IsNull(),
          kInvalid);
    if (op == "prepare") {
      Check(w::HasKeys(args,
                       {"root_manifest_sha256", "payload", "cleanup_complete",
                        "lease_continuous", "roles_retired"}) &&
                Sha(args, "root_manifest_sha256") ==
                    Sha(Member(previous, "registry"), "root_manifest_sha256") &&
                Text(args, "payload") == (spent ? "fallback" : "primary") &&
                Flag(args, "cleanup_complete") && Flag(args, "roles_retired") &&
                Flag(args, "lease_continuous"),
            kInvalid);
    } else {
      const auto& proof = Member(args, "proof");
      Proof(previous, proof);
      const auto& generations = Member(proof, "generations");
      if (op == "observe") {
        const auto& event = Member(args, "event");
        Check(
            w::HasKeys(args, {"proof", "event"}) &&
                Text(event, "boot_id") == boot &&
                Sha(event, "payload_sha256") == Sha(proof, "payload_sha256") &&
                Integer(event, "generation") ==
                    Integer(generations, Text(event, "role").c_str()),
            kInvalid);
        if (spent) {
          Set(next, "terminal_fault", event);
        } else {
          Set(next, "faults", registration::List({event}));
          Set(next, "switch",
              Object({{"request_id", String(id)},
                      {"fault", event},
                      {"generations", generations}}));
        }
      } else {
        Check(op == "finish" && spent &&
                  Member(previous, "completed").IsNull() &&
                  w::HasKeys(args, {"proof", "binding_sha256"}),
              kInvalid);
        Set(next, "selected", String("fallback"));
        Set(next, "completed",
            Object({{"generations", generations},
                    {"binding_sha256", Member(args, "binding_sha256")}}));
      }
    }
  }
  Transition(previous, next, id);
  return next;
}
}  // namespace q4t::service::native::versions
