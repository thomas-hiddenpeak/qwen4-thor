// Test-only peers. The execution child only checks for EOF.
#pragma once

#include "native_managed_guard.h"

namespace guard_fixture {
int Observe();
void Run(const std::string& mode,
         q4t::service::native::managed::PublishedInputs& inputs,
         q4t::service::native::managed::Session& session, uint64_t high);
}  // namespace guard_fixture
