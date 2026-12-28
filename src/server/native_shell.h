#pragma once

#include <string>
#include <string_view>

namespace q4t::server::detail {
// Check the selected implementation before advertising the hosted tool.
bool HostedShellAvailable();
// Called only in the isolated exec worker.
bool RunIsolatedShell(std::string_view request, std::string* result);
}  // namespace q4t::server::detail
