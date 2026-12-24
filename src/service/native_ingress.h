// Private configuration shared by service init and the supervised ingress.
#pragma once

#include "ingress_config.h"
#include "native_state.h"

namespace q4t::service::native {
struct Ingress {
  ingress::Config config;
  std::string binary;
  std::string binary_sha256;
};
OwnedFd OpenIngressExecutable(const Ingress& input);
Ingress LoadIngress(const Settings& settings, ProcessIdentity parent,
                    uint64_t generation);
Json ModelBinding(const Settings& settings, const std::string& protocol);
}  // namespace q4t::service::native
