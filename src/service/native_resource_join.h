// Self-entry only, after permanent privilege drop inside the outer leaf.
#pragma once

#include "native_state.h"

namespace q4t::service::native::resources {
void JoinService(const Json& record);
}  // namespace q4t::service::native::resources
