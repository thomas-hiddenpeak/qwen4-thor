// Deployment-private signing material for managed, durable ChatKit grants.
#pragma once

#include "q4t/server/native_crypto.h"

namespace q4t::server {
inline constexpr char kManagedChatKitKeyFile[] =
    "Q4T_MANAGED_CLIENT_TICKET_KEY_FILE";

// Only an issuer may initialize an absent key. Both peers read the same
// committed key. Callers wipe the output after computing their MAC.
bool LoadManagedChatKitKey(const char* path, bool issue, CryptoKey* key);
}  // namespace q4t::server
