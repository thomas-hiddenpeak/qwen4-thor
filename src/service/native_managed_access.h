// Private v28 client-access journal operations. Only hashed credentials
// enter the helper protocol. The operator projection omits hashes as well.
#pragma once

#include "native_selection.h"
#include "q4t/service/ingress_access.h"

namespace q4t::service::native::managed_access {
Json Decode(const std::string& bytes);
ingress::AccessPolicy Parse(const Json& value);
std::string PolicyDigest(const Json& value);
void CheckTransition(const Json& before, const Json& after);
Json Inspect(const std::string& path, const std::string& service);
Json Load(const profiles::Binding& binding, const Json& request);

// This separate protocol never enlarges the Guardian's normal frame.
// One blocking sender in the disposable I/O child, one polling controller.
void SendSnapshot(int fd, uint64_t sequence, const Json& value);
class Snapshot {
 public:
  bool Poll(int fd, uint64_t sequence, Json& reply);

 private:
  size_t size_ = 0;
  std::string bytes_, hash_;
};
}  // namespace q4t::service::native::managed_access
