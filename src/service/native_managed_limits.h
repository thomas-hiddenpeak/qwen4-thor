// The v28 limits journal has a different binding, transaction format and
// semantic policy digest from the local service's limits file.
#pragma once

#include "native_selection.h"
#include "q4t/server/client_policy.h"

namespace q4t::service::native::managed_limits {
server::GatewayClientPolicy Parse(const Json& value);
std::string PolicyDigest(const Json& value);
void CheckTransition(const Json& before, const Json& after);
Json Describe(const Json& value);
Json Inspect(const std::string& path, const std::string& service);
// Only the pinned private I/O helper can reconcile a pending transaction.
Json Load(const profiles::Binding& binding, const Json& request);
}  // namespace q4t::service::native::managed_limits
