#pragma once

#include "native_access.h"
#include "native_policy_reader.h"

namespace q4t::service::ingress {

class AccessReader {
 public:
  void Initialize(const native::Settings& settings, AccessPolicy bootstrap,
                  ClientAccess& access);
  void Step(const native::Settings& settings, ClientAccess& access);

 private:
  native::PolicyReader reader_{false};
};
}  // namespace q4t::service::ingress
