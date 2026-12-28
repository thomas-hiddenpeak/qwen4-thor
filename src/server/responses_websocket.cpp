#include "q4t/server/responses_websocket.h"

#include <algorithm>

#include "object_protocol.h"
#include "q4t/server/request_json.h"

namespace q4t::server {
namespace {
using namespace object_detail;
ObjectReply Invalid(std::string code, std::string param, std::string message) {
  auto failure = Error(400, std::move(code), std::move(message));
  failure.value = Object({{"param", String(std::move(param))}});
  return failure;
}
bool ValidLane(const Json& value) {
  return value.IsString() && !value.str.empty() && value.str.size() <= 256 &&
         std::ranges::all_of(value.str, [](char c) {
           return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                  (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.';
         });
}
void Tag(Json* event, std::string_view lane) {
  if (!lane.empty()) Set(event, "stream_id", String(std::string(lane)));
}
}  // namespace

ObjectReply ParseResponsesWebSocketCommand(std::string_view message,
                                           ResponsesWebSocketCommand* create) {
  *create = {};
  Json body;
  if (!io::ParseJson(std::string(message), &body, true,
                     kApplicationJsonLimits) ||
      !body.IsObject())
    return Invalid("invalid_json", "event", "Expected a JSON event object");
  if (body.GetString("type") == "response.steer") {
    if (!ParseResponsesSteer(std::move(body), &create->steer.emplace()))
      return Invalid("invalid_input", "input", "Invalid steering event");
    return {};
  }
  if (const auto* lane = body.Find("stream_id")) {
    if (!ValidLane(*lane))
      return Invalid("invalid_stream_id", "stream_id",
                     "Expected 1 to 256 ASCII letters, digits, _, - or .");
    create->lane = lane->str;
  }
  if (body.GetString("type") != "response.create")
    return Invalid("invalid_request", "type",
                   "Expected response.create or response.steer");
  for (const auto* field : {"stream", "background", "background_options"})
    if (body.Has(field))
      return Invalid("invalid_request", field,
                     std::string(field) + " is not a WebSocket create option");
  if (const auto* generate = body.Find("generate")) {
    if (!generate->IsBool())
      return Invalid("invalid_request", "generate", "Expected a boolean");
    if (!generate->boolean) {
      // Keep the normal prefill, accounting and response identity. The model
      // emits no output tokens and no synthetic completion is constructed.
      if (const auto* opts = body.Find("prompt_cache_options")) {
        if (!opts->IsNull() && !opts->IsObject())
          return Invalid("invalid_request", "prompt_cache_options",
                         "Expected a cache options object");
        const auto* prewarm = opts->Find("prewarm");
        if (prewarm && !prewarm->IsBool())
          return Invalid("invalid_request", "prompt_cache_options.prewarm",
                         "Expected a boolean");
      }
      auto& opts = Field(body, "prompt_cache_options");
      if (opts.IsNull()) opts = Object();
      Set(&opts, "prewarm", Boolean(true));
    }
  }
  std::erase_if(body.object, [](const auto& field) {
    return field.first == "type" || field.first == "stream_id" ||
           field.first == "generate";
  });
  Set(&body, "stream", Boolean(true));
  create->request = std::move(body);
  return {};
}

Json ResponsesWebSocketError(const ObjectReply& failure,
                             std::string_view lane) {
  const auto* native = failure.value.Find("error");
  const int status = failure.http_status;
  auto error = native && native->IsObject() ? *native : Object();
  if (!error.Has("type"))
    Set(&error, "type",
        String(status == 429   ? "rate_limit_error"
               : status == 401 ? "authentication_error"
               : status == 403 ? "permission_error"
               : status >= 500 ? "server_error"
                               : "invalid_request_error"));
  Set(&error, "code", String(std::string(failure.ClientCode())));
  Set(&error, "message", String(failure.ClientMessage()));
  if (!error.Has("param") && failure.value.Has("param"))
    Set(&error, "param", *failure.value.Find("param"));
  auto event = Object({{"type", String("error")},
                       {"status", Number(status)},
                       {"error", std::move(error)}});
  Tag(&event, lane);
  return event;
}

Json ResponsesWebSocketEvent(const Json& event, std::string_view lane) {
  if (event.GetString("type") == "error") {
    auto failure =
        Error(500, event.GetString("code"), event.GetString("message"));
    failure.value = event;
    return ResponsesWebSocketError(failure, lane);
  }
  auto result = event;
  Tag(&result, lane);
  return result;
}
}  // namespace q4t::server
