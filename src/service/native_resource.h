// Read-only v2 installation verification and observation. This interface
// cannot create, enter, change, kill or remove a kernel resource domain.
#pragma once

#include <functional>

#include "native_profile_health.h"

namespace q4t::service::native::resources {
// Validate a public binding's structure. Actual use requires Inspect.
profiles::Domain Validate(const Json& binding);
Json Counters(std::string_view bytes);
// Recheck the kernel objects of an already validated installation record.
Json KernelStatus(const Json& record);

// Pin a ready standalone installation at init. A launch must also
// establish membership and continuity with the original installation.
Json Bind(const std::string& directory, const std::string& service,
          const std::string& expected);
void Successor(const Json& previous, const Json& current,
               const std::string& actual_boot);
std::string Admission(const Settings& settings, const std::string& expected);
// Compare a ready private authority to its public copy while under lock.
void MatchPublic(const Json& binding);
// Hold the approved publication across a launch. A fresh kernel sample
// alone cannot authorize execution once the publication has been replaced.
std::function<bool()> PinAdmission(const Json& binding);

// Validate a managed owner in the outer leaf, with the exact service
// leaf empty. Cleanup must still be possible after admission is revoked.
void Outer(const Json& binding, const std::string& service, bool admission);
void Service(const Json& binding, const std::string& service);

// Only call in an isolated process. An empty expected digest requests an
// inspection. A nonempty digest requests a bound sample from inside service.
Json Inspect(const std::string& directory, const std::string& service_id,
             const std::string& expected_sha256);
}  // namespace q4t::service::native::resources
