#include "native_managed_limits.h"

namespace q4t::service::native::managed_limits {
namespace {
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBad = "invalid managed client limits";
}  // namespace

server::GatewayClientPolicy Parse(const Json& value) {
  server::GatewayClientPolicy policy;
  Check(server::ParseGatewayClientPolicy(profiles::Canonical(value), &policy)
                .ok() &&
            policy.version >= 3 && policy.gateway_token == std::string(64, '0'),
        kBad);
  return policy;
}

std::string PolicyDigest(const Json& value) {
  // The semantic digest excludes transport secrets. The enclosing state
  // hash and request fingerprint still cover the full canonical policy.
  return ClientPolicyDigest(Parse(value));
}

void CheckTransition(const Json& before, const Json& after) {
  const auto prior = Parse(before);
  const auto next = Parse(after);
  Check(next.revision == prior.revision + 1 &&
            next.fair_queue == prior.fair_queue &&
            next.clients.size() >= prior.clients.size(),
        kBad);
  // Persisted transitions are independent of a particular model's
  // capacity. The live model separately enforces its actual queue sizes.
  for (size_t i = 0; i < prior.clients.size(); ++i) {
    const auto& a = prior.clients[i];
    const auto& b = next.clients[i];
    Check(a.id == b.id && (next.version >= prior.version ||
                           a.max_file_body_bytes == b.max_body_bytes),
          kBad);
  }
}

Json Describe(const Json& value) {
  const auto policy = Parse(value);
  size_t limited = 0;
  for (const auto& c : policy.clients)
    limited += c.requests_per_minute || c.tokens_per_minute;
  return Object({{"format", String("q4t-managed-limits-v1")},
                 {"configured", Boolean(true)},
                 {"policy_version", Unsigned(policy.version)},
                 {"revision", Unsigned(policy.revision)},
                 {"sha256", String(ClientPolicyDigest(policy))},
                 {"clients", Unsigned(policy.clients.size())},
                 {"fair_queue", Boolean(policy.fair_queue)},
                 {"quota_clients", Unsigned(limited)},
                 {"credential_values_redacted", Boolean(true)}});
}
}  // namespace q4t::service::native::managed_limits
