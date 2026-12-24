// v28 client-usage journal. This is separate from the local usage file and
// from both client limits and the Guardian's authorization to serve traffic.
#pragma once

#include "native_selection.h"

namespace q4t::service::native::managed_usage {
void Validate(const Json& state);
void CheckTransition(const Json& previous, const Json& next);
std::string Receipt(const std::string& service, const Json& state);
Json Next(const Json& previous, const Json& request, uint64_t now);
void CheckResult(const Json& request, const Json& state);
Json Restore(const Json& state, const std::string& boot, uint64_t now);

// Inspect never promotes a pending write, even if the primary head is absent.
Json Inspect(const std::string& path, const std::string& service);
// Only for the owned I/O worker with a pinned installation.
Json Execute(const profiles::Binding& binding, const Json& request,
             uint64_t now);
}  // namespace q4t::service::native::managed_usage
