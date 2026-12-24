// Durable backend limits and the generation-scoped model publication protocol.
#pragma once

#include "native_access.h"
#include "native_usage.h"
#include "q4t/server/client_policy.h"

namespace q4t::service::native {

struct Limits {
  Json value, bridge;
  server::GatewayClientPolicy policy;
};

void WriteLimitsRecord(const Settings& s, const Json& value);
void InitializeLimits(const Settings& s);
Limits ReadLimits(const Settings& s);
std::string ReadLimitsSnapshot(const Settings& s);
Limits DecodeLimitsSnapshot(const Settings& s, const std::string& bytes);
void CheckLimitSlots(const Settings& s,
                     const std::vector<ingress::AccessClient>& clients,
                     bool publishing);
bool KnownLimits(const Settings& s, uint64_t revision,
                 const std::string& digest);
UsagePolicy Meter(const Limits& limits);

Json ProposeLimits(const Settings& s, const std::string& file,
                   const std::string& path, const std::string& request);
Json ApplyLimits(const Settings& s, const std::string& path);
Json DescribeLimits(const Settings& s, const std::string& id);
Json ObserveLimits(const Settings& s, ProcessIdentity model,
                   uint64_t generation);
bool PublishLimits(const Settings& s, ProcessIdentity model,
                   uint64_t generation, const std::string& token,
                   const Limits& limits, bool startup);
}  // namespace q4t::service::native
