#pragma once

#include <string>
#include <string_view>

#include "q4t/io/json.h"
#include "q4t/server/chat_plan.h"

namespace q4t::server {
// The caller owns the request JSON until the signaling worker consumes it.
struct OutboundSipRequest {
  std::string host;
  int port = 5061;
  std::string_view destination, caller_number, username, password;
};

Status ParseOutboundSipTransport(const io::Json& transport,
                                 OutboundSipRequest* out, ChatPlanError* error);
}  // namespace q4t::server
