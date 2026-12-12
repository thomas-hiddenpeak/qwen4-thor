#pragma once

#include "q4t/io/json.h"

namespace q4t::server {
// Strip only credentials from shell declarations in an API request or a tool
// discovery item. Client metadata, JSON schemas and command output are data.
bool RemoveShellDomainSecrets(io::Json& request);
bool RemoveDiscoveredShellSecrets(io::Json& item);
void RemoveShellHistorySecrets(io::Json& history);
}  // namespace q4t::server
