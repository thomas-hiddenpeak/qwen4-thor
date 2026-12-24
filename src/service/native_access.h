// Native API key store. No plaintext credentials cross the proposal boundary.
#pragma once

#include "native_state.h"
#include "q4t/service/ingress_access.h"

namespace q4t::service::native {

bool AccessUuid(std::string_view text);
bool AccessHash(std::string_view text);
void InitializeAccess(const Settings& s);
void WriteAccessRecord(const Settings& s, const std::string& data);
ingress::AccessPolicy ReadAccess(const Settings& s);
std::string EncodeAccess(const ingress::AccessPolicy& policy);
Json DescribeAccess(const Settings& s, const std::string& request);
Json ProposeAccess(const Settings& s, const std::string& keys,
                   const std::string& path, const std::string& request_id);
Json ApplyAccess(const Settings& s, const std::string& path);
}  // namespace q4t::service::native
