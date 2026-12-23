#include "q4t/server/responses_websocket_steering.h"

#include <algorithm>
#include <map>
#include <set>

#include "object_protocol.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/responses_item_shape.h"

namespace q4t::server {
namespace {
using namespace object_detail;

Json Receipt(const ResponsesSteerInput& submission, std::string type) {
  auto identity =
      Object({{"previous_response_id", String(submission.previous)}});
  if (!submission.id.empty()) Set(&identity, "id", String(submission.id));
  return Object(
      {{"type", String(std::move(type))}, {"steer", std::move(identity)}});
}

bool UserMessage(const Json& item) {
  if (!InputFields(item, {"type", "role", "content"}) ||
      (item.Has("type") && item.GetString("type") != "message") ||
      item.GetString("role") != "user")
    return false;
  const auto* content = item.Find("content");
  if (!content || (!content->IsString() && !content->IsArray())) return false;
  if (content->IsArray() &&
      !std::ranges::all_of(content->array, [](const Json& part) {
        const auto type = part.GetString("type");
        return type == "input_text" || type == "input_image" ||
               type == "input_file";
      }))
    return false;
  ChatPlanError error;
  return ValidateResponsesItemShape(item, ResponsesItemShape::kInput, &error)
      .ok();
}

const char* OwnerField(std::string_view result_type) {
  return result_type == "mcp_approval_response" ? "approval_request_id"
                                                : "call_id";
}
}  // namespace

Json ResponsesSteerInput::Accepted() const {
  return Receipt(*this, "response.steer.accepted");
}
Json ResponsesSteerInput::Pending(const Json& required) const {
  auto event = Receipt(*this, "response.steer.pending");
  Set(&event, "reason", String("waiting_for_required_input"));
  Set(&event, "required_input", required);
  return event;
}
Json ResponsesSteerInput::Failed(std::string code, std::string message) const {
  auto event = Receipt(*this, "response.steer.failed");
  Set(&Field(event, "steer"), "input", input);
  Set(&event, "error",
      Object({{"code", String(std::move(code))},
              {"message", String(std::move(message))},
              {"type", String("invalid_request_error")}}));
  return event;
}
bool ParseResponsesSteer(Json event, ResponsesSteerInput* submission) {
  *submission = {};
  submission->previous = event.GetString("previous_response_id");
  if (event.Has("input")) submission->input = std::move(Field(event, "input"));
  const auto& input = submission->input;
  return event.GetString("type") == "response.steer" &&
         InputFields(event, {"type", "previous_response_id", "input"}) &&
         ValidApplicationId(submission->previous) &&
         (input.IsString() || (input.IsArray() && !input.array.empty() &&
                               std::ranges::all_of(input.array, UserMessage)));
}
bool SupportsResponsesSteer(const Json& request) {
  if (const auto* conversation = request.Find("conversation");
      conversation && !conversation->IsNull())
    return false;
  if (const auto* agents = request.Find("multi_agent");
      agents && agents->GetBool("enabled"))
    return false;
  if (const auto* policies = request.GetArray("context_management");
      policies && !policies->array.empty())
    return false;
  if (const auto* cache = request.Find("prompt_cache_options");
      cache && cache->GetBool("prewarm"))
    return false;
  const auto* tools = request.GetArray("tools");
  return !tools || std::ranges::none_of(tools->array, [](const Json& tool) {
    return tool.GetString("type") == "local_shell";
  });
}
void AppendResponsesSteerInput(const Json& input, Json* items) {
  if (input.IsString()) {
    items->array.push_back(
        Object({{"role", String("user")}, {"content", input}}));
  } else if (input.IsArray()) {
    items->array.insert(items->array.end(), input.array.begin(),
                        input.array.end());
  }
}
std::optional<Json> ResponsesSteerRequired(const Json& response) {
  auto required = Array();
  const auto* items = response.GetArray("output");
  if (!items) return std::nullopt;
  std::set<std::string> owners;
  for (const auto& call : items->array) {
    const auto type = ResponsesClientResultType(call);
    if (type.empty() || call.GetString("status", "completed") != "completed")
      continue;
    const bool approval = type == "mcp_approval_response";
    const auto owner = call.GetString(approval ? "id" : "call_id");
    if (type == "local_shell_call_output" || !ValidApplicationId(owner) ||
        !owners.insert(owner).second)
      return std::nullopt;
    auto stub =
        Object({{"type", String(type)}, {OwnerField(type), String(owner)}});
    if (type == "function_call_output")
      Set(&stub, "name", String(call.GetString("name")));
    if (type == "tool_search_output") Set(&stub, "execution", String("client"));
    required.array.push_back(std::move(stub));
  }
  return required;
}
bool HasResponsesSteerResults(const Json& required, const Json& input) {
  if (!input.IsArray()) return false;
  std::map<std::pair<std::string, std::string>, bool> matches;
  for (const auto& stub : required.array) {
    const auto type = stub.GetString("type");
    matches.emplace(std::pair(type, stub.GetString(OwnerField(type))), false);
  }
  size_t found = 0;
  for (const auto& item : input.array) {
    const auto type = item.GetString("type");
    const auto match = matches.find({type, item.GetString(OwnerField(type))});
    if (match == matches.end()) continue;
    if (match->second) return false;
    match->second = true;
    ++found;
  }
  return found == matches.size();
}
}  // namespace q4t::server
