#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace q4t::service {

// On a stream, only a complete, unambiguous Content-Length delimits a frame.
// Return zero for incomplete input and nullopt for a framing error.
std::optional<size_t> SipFrameSize(std::string_view bytes, size_t limit = 65535,
                                   size_t max_body = 65535);

struct SipMessage {
  int status = 0;  // Zero identifies a request.
  uint32_t cseq = 0;
  bool exhausted = false;
  std::string required;
  std::string method, uri, from, to, call_id, from_tag, to_tag;
  std::string via, branch, sent_by, record_route, contact;
  std::string event, event_id, state, expires, content_type;
  std::vector<std::string> authenticate, proxy_authenticate;
  std::vector<std::string> routes;
  std::string headers;  // Original field bytes minus both authorization fields.
  std::string_view body;  // Valid only for the lifetime of the input frame.

  bool Route(bool outbound, std::string* target, std::string* lines) const;
  std::string Reply(int code, std::string_view tag = {},
                    std::string_view local = {},
                    std::string_view answer = {}) const;
};

std::optional<SipMessage> ParseSip(std::string_view frame);
std::optional<std::string> SipInviteOffer(const SipMessage& sip);
}  // namespace q4t::service
