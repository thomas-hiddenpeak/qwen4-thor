// Managed model handoff. The single-threaded controller owns this object
// across generations. No model launch, signal or route authority lives here.
#pragma once

#include "native_usage_runtime.h"

namespace q4t::service::native::managed_usage {
class Handoff {
 public:
  Handoff(const std::string& path, const std::string& service, int root);
  void Attach(uint64_t generation, ProcessIdentity owner, uint64_t not_before,
              uint64_t now);
  // Step never waits for a socket response or a filesystem transaction.
  // A newer unconfirmed policy defers a new restore. Still collect any
  // pending replies and reap the journal worker while publication waits.
  void Step(uint64_t now, bool allow_start = true,
            bool allow_restore = true) noexcept;
  bool Ready() const;
  bool Exact() const { return Ready() && exact_; }
  std::string Receipt() const { return Exact() ? receipt_ : ""; }
  bool Freeze();
  bool Sealed() const { return journal_.Sealed(); }
  // Call until the journal worker has actually exited before reattaching.
  bool Detach();

 private:
  bool Alive() const;
  void SendRequest(uint64_t now);
  void Reply(const Json& response, uint64_t now);
  const std::string boot_;
  Runtime journal_;
  Settings settings_;
  ProcessIdentity owner_;
  OwnedFd process_, socket_;
  uint64_t generation_ = 0, now_ = 0, gate_ = 0, retry_ = 0;
  uint64_t deadline_ = 0, first_restore_ = 0;
  std::string payload_, receipt_;
  bool exact_ = false, restored_ = false, freezing_ = false, frozen_ = false;
};
}  // namespace q4t::service::native::managed_usage
