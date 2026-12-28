// Only the private I/O child touches v28 usage files. This controller is
// single-threaded. Its plan never authorizes model launch or gateway traffic.
#pragma once

#include "native_profile_runtime.h"
#include "native_usage.h"

namespace q4t::service::native::managed_usage {
class Runtime {
 public:
  Runtime(const std::string& path, const std::string& service, int root,
          const std::string& boot);
  // Pass the Guardian deadline unchanged. It is in this boot's clock.
  void Attach(uint64_t generation, const Json& owner, uint64_t not_before,
              uint64_t now);
  void Step(uint64_t now, bool allow_start = true) noexcept;
  // Diagnostic only. A durable reply is not necessarily a usable plan.
  bool Begun() const { return begun_; }
  const UsagePlan* Plan() const;
  // Call only with the authenticated model's fully frozen snapshot.
  void Seal(const Json& snapshot);
  bool Sealed() const { return sealed_; }
  bool Detach();

 private:
  profiles::Runtime io_;
  Json request_, frozen_;
  UsagePlan plan_;
  uint64_t generation_ = 0, started_ = 0, now_ = 0, not_before_ = 0;
  bool begun_ = false;
  bool prepared_ = false, closing_ = false, sealed_ = false;
};
}  // namespace q4t::service::native::managed_usage
