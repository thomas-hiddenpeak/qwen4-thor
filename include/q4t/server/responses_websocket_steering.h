// Connection-owned input for an official Responses WebSocket successor.
#pragma once

#include <optional>

#include "q4t/io/json.h"

namespace q4t::server {
struct ResponsesSteerInput {
  std::string previous, id;
  io::Json input;
  io::Json Accepted() const;
  io::Json Pending(const io::Json& required) const;
  io::Json Failed(std::string code, std::string message) const;
};

// On refusal the original input can still be returned to the caller.
bool ParseResponsesSteer(io::Json event, ResponsesSteerInput* submission);
bool SupportsResponsesSteer(const io::Json& request);
void AppendResponsesSteerInput(const io::Json& input, io::Json* items);
// A missing value means the call cannot be represented by a public stub.
std::optional<io::Json> ResponsesSteerRequired(const io::Json& response);
bool HasResponsesSteerResults(const io::Json& required, const io::Json& input);
}  // namespace q4t::server
