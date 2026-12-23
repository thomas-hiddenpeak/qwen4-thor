// Common public egress policy for verified HTTP and SIP destinations.
#pragma once

#include "q4t/service/ingress_address.h"

namespace q4t::service {
inline ingress::Address CanonicalNetworkAddress(const ingress::Address& raw) {
  auto address = raw;
  const unsigned char mapped[12] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 255, 255};
  if (address.family == AF_INET6 &&
      std::memcmp(address.bytes.data(), mapped, 12) == 0) {
    std::memmove(address.bytes.data(), address.bytes.data() + 12, 4);
    address.family = AF_INET;
  }
  return address;
}

inline bool PublicNetworkAddress(const ingress::Address& raw) {
  const auto address = CanonicalNetworkAddress(raw);
  if (address.family != AF_INET && address.family != AF_INET6) return false;
  const auto in = [&](const char* cidr) {
    ingress::Network network;
    return network.Parse(cidr) && network.Contains(address);
  };
  if (address.family == AF_INET) {
    for (const auto* cidr :
         {"0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
          "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
          "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15",
          "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4"})
      if (in(cidr)) return false;
    return true;
  }
  // Conservative global unicast, excluding special/transition/documentation
  // ranges. Administrators can explicitly grant a required special network.
  return in("2000::/3") && !in("2001::/23") && !in("2001:db8::/32") &&
         !in("2002::/16") && !in("3fff::/20");
}
}  // namespace q4t::service
