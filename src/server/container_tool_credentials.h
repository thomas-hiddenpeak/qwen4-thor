#pragma once

#include "q4t/io/json.h"

namespace q4t::server {
// Only typed tool declarations carry authority. Metadata, function schemas,
// tool logs and user-authored evaluation data remain ordinary application data.
const char* ContainerToolOptionsField(const io::Json& tool);
bool DomainSecretsMatchAllowlist(const io::Json& policy);
bool RemovePrivateToolFields(io::Json& tools, io::Json* saved = nullptr);
bool BindPrivateToolFields(io::Json& tools, const io::Json& saved);
bool RemovePrivateDiscoveryFields(io::Json& history);
bool RemoveContainerToolSecrets(io::Json& request);
bool RemoveDiscoveredContainerSecrets(io::Json& item);
void RemoveContainerHistorySecrets(io::Json& history);
}  // namespace q4t::server
