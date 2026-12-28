// Private state of one supervised model generation. No gateway credentials.
#pragma once

#include <string_view>

#include "native_state.h"

namespace q4t::service::native {

struct UsagePolicy {
  uint32_t version = 0;
  uint64_t revision = 0;
  std::string digest;
  std::vector<std::string> clients;
  bool Handoff() const { return version >= 3; }
};

struct UsagePlan {
  std::string payload = "null";
  bool exact = false;
};

OwnedFd OpenPrivateAdmin(const std::string& name, ProcessIdentity owner);
OwnedFd PinChild(ProcessIdentity owner);
OwnedFd OpenAdmin(const Settings& settings, ProcessIdentity owner,
                  uint64_t generation);
// Pin a direct child and the service/generation-specific administrator.
OwnedFd PinAdmin(const Settings& settings, ProcessIdentity owner,
                 uint64_t generation);
bool ReceiveAdmin(int fd, Json& reply, size_t limit = 65536);
void SendAdminBody(int fd, std::string_view bytes);
Json ObserveUsage(const Settings& settings, ProcessIdentity owner,
                  uint64_t generation);
Json DescribeUsage(const Settings& s, const Json& status);
UsagePolicy ReadUsagePolicy(const Settings& settings);
// The durable model grant consumes its immediate predecessor. Generations
// never decrease, including after failed launches, rollback and host reboot.
UsagePlan PlanUsage(const Settings& settings, const UsagePolicy& policy,
                    uint64_t generation, const std::string& boot, uint64_t at);
bool RestoreUsage(const Settings& settings, ProcessIdentity owner,
                  uint64_t generation, const UsagePlan& plan);
bool SealUsage(const Settings& settings, ProcessIdentity owner,
               const UsagePolicy& policy, uint64_t generation,
               const std::string& boot, const UsagePlan& plan,
               const UsagePolicy* in_flight);

}  // namespace q4t::service::native
