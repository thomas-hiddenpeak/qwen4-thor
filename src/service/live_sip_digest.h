#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace q4t::service {
// State belongs to one authenticated TLS dialog and one type of challenge.
struct SipDigestChallenge {
  std::string realm, nonce, opaque, algorithm, qop;
  bool session = false, userhash = false, has_opaque = false;
  uint32_t count = 0;
  static std::optional<SipDigestChallenge> Select(
      const std::vector<std::string>& headers);
  std::string Authorization(std::string_view username,
                            std::string_view password, std::string_view method,
                            std::string_view uri, std::string_view body,
                            std::string_view cnonce);
};
}  // namespace q4t::service
