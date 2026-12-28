#pragma once

#include "q4t/server/http_request.h"
#include "q4t/server/object_store.h"
#include "q4t/server/responses_websocket_steering.h"

namespace q4t::server {
// One WebSocket create still goes through the ordinary Responses executor.
// The empty lane denotes the implicit, unnamed stream.
struct ResponsesWebSocketCommand {
  std::string lane;
  io::Json request;
  std::optional<ResponsesSteerInput> steer;
};
ObjectReply ParseResponsesWebSocketCommand(std::string_view message,
                                           ResponsesWebSocketCommand* create);
io::Json ResponsesWebSocketError(const ObjectReply& failure,
                                 std::string_view lane);
io::Json ResponsesWebSocketEvent(const io::Json& event, std::string_view lane);

// Only the owning connection can supply this immutable prior. Serialized
// storage charges its actual retained capacity, including cross-lane readers.
struct ResponsesWebSocketParent {
  // A validated lineage can contain several individual request bodies.
  static constexpr size_t kMaxValues = 1024 * 1024;
  explicit ResponsesWebSocketParent(HttpBodyBudget& budget) : bytes(budget) {}
  HttpBodyLease bytes;
  std::string scope, id, data;
};
struct ResponsesWebSocketHistory {
  HttpBodyBudget& budget;
  std::shared_ptr<const ResponsesWebSocketParent> previous;
  std::shared_ptr<const ResponsesWebSocketParent> next;
};
}  // namespace q4t::server
