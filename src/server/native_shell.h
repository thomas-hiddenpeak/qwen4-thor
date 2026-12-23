#pragma once

#include <string>
#include <string_view>

namespace q4t::server::detail {
// Checks the same digest and executable-relative asset as the worker.
bool HostedShellAvailable();
// Called only in the exec worker. The runtime path belongs to the executable.
bool RunIsolatedShell(std::string_view request, std::string* result);
}  // namespace q4t::server::detail
