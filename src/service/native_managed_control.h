// Operator commands for a selected managed release. Never start a service
// or promote an unselected package from a control request.
#pragma once

#include "native_deployment.h"

namespace q4t::service::native {
Json ManagedControl(const std::string& state, const std::string& service,
                    const std::string& package, const std::string& approved,
                    bool stop);
}  // namespace q4t::service::native
