#include "responses_computer.h"

#include <algorithm>
#include <unordered_map>
#include <unordered_set>

#include "q4t/server/application_routes.h"
#include "q4t/server/http_response.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_item_shape.h"
#include "responses_json.h"

namespace q4t::server {
namespace {
using namespace responses_detail;

Status Invalid(ChatPlanError* error, const std::string& path,
               std::string message) {
  *error = {"invalid_request", path};
  return Status::Fail(std::move(message));
}

// Preserve the same integer domain as both SDK readers, including when the
// number spelling would round to an integer on conversion to double.
bool Pixel(const Json* value) {
  constexpr double limit = 9007199254740992.0;
  return value && IsInputInteger(*value) && value->number > -limit &&
         value->number < limit;
}

bool ValidPoint(const Json& point, int64_t width, int64_t height) {
  const auto* x = point.Find("x");
  const auto* y = point.Find("y");
  return Pixel(x) && Pixel(y) && x->number >= 0 && y->number >= 0 &&
         (!width || (x->number < width && y->number < height));
}

// Structural fields, enum values and disjoint action types come from the SDK
// graph. These are the cross-field and numeric conditions it cannot express.
bool ValidAction(const Json& action, int64_t width, int64_t height) {
  const auto type = action.GetString("type");
  if (const auto* keys = action.GetArray("keys")) {
    if ((type == "keypress" && keys->array.empty()) ||
        std::ranges::any_of(keys->array,
                            [](const Json& key) { return key.str.empty(); }))
      return false;
  }
  if (type == "scroll" &&
      (!Pixel(action.Find("scroll_x")) || !Pixel(action.Find("scroll_y"))))
    return false;
  if (const auto* points = action.GetArray("path"))
    return !points->array.empty() &&
           std::ranges::all_of(points->array, [&](const Json& point) {
             return ValidPoint(point, width, height);
           });
  return !action.Has("x") || ValidPoint(action, width, height);
}

Status CheckPayload(const Json& item, int64_t width, int64_t height,
                    const std::string& path, ChatPlanError* error) {
  const auto* action = item.Find("action");
  const auto* actions = item.GetArray("actions");
  if (!ValidApplicationId(item.GetString("call_id")))
    return Invalid(error, path + ".call_id", "Invalid computer call ID");
  if (!ValidApplicationId(item.GetString("id")))
    return Invalid(error, path + ".id", "Invalid computer item ID");
  if (item.Has("actions") == item.Has("action") ||
      (!action && (!actions || actions->array.empty())))
    return Invalid(error, path, "Expected one computer action or action list");
  if (action && !ValidAction(*action, width, height))
    return Invalid(error, path + ".action", "Invalid computer action");
  if (actions) {
    for (size_t i = 0; i < actions->array.size(); ++i)
      if (!ValidAction(actions->array[i], width, height))
        return Invalid(error, path + ".actions[" + std::to_string(i) + "]",
                       "Invalid computer action");
  }
  std::unordered_set<std::string> ids;
  for (const auto& check : item.GetArray("pending_safety_checks")->array) {
    const auto id = check.GetString("id");
    if (id.empty() || id.size() > 1024 || !ids.emplace(id).second)
      return Invalid(error, path + ".pending_safety_checks",
                     "Invalid or duplicate safety check ID");
  }
  return {};
}

bool NeedsReview(const Json& action) {
  const auto type = action.GetString("type");
  return type != "screenshot" && type != "wait";
}
}  // namespace

Status PlanComputerTool(const Json& tool, ResponsesToolIdentity* identity,
                        ChatPlanError* error) {
  const auto& path = identity->path;
  if (identity->type == "computer")
    return InputFields(tool, {"type"}, &error->param, path);
  auto status = InputFields(
      tool, {"type", "display_width", "display_height", "environment"},
      &error->param, path);
  if (!status) return status;
  for (const auto* name : {"display_width", "display_height"})
    if (!Pixel(tool.Find(name)) || tool.GetInt(name) <= 0)
      return Invalid(error, path + "." + name,
                     "Expected positive display size");
  constexpr std::string_view environments[] = {"windows", "mac", "linux",
                                               "ubuntu", "browser"};
  if (!std::ranges::contains(environments, tool.GetString("environment")))
    return Invalid(error, path + ".environment",
                   "Invalid computer environment");
  identity->display_width = tool.GetInt("display_width");
  identity->display_height = tool.GetInt("display_height");
  return {};
}

Json ComputerFunction(const Json& tool) {
  const bool preview = tool.GetString("type") == "computer_use_preview";
  const auto field = preview ? "action" : "actions";
  const auto integer = Object({{"type", String("integer")}});
  const auto text = Object({{"type", String("string")}});
  auto types = Array();
  for (const auto* type : {"screenshot", "wait", "click", "double_click",
                           "move", "scroll", "drag", "keypress", "type"})
    types.array.push_back(String(type));
  const auto point =
      Object({{"type", String("object")},
              {"properties", Object({{"x", integer}, {"y", integer}})},
              {"required", Array({String("x"), String("y")})},
              {"additionalProperties", Boolean(false)}});
  auto properties = Object(
      {{"type",
        Object({{"type", String("string")}, {"enum", std::move(types)}})},
       {"x", integer},
       {"y", integer},
       {"scroll_x", integer},
       {"scroll_y", integer},
       {"keys", Object({{"type", String("array")}, {"items", text}})},
       {"button", text},
       {"text", text},
       {"path", Object({{"type", String("array")}, {"items", point}})}});
  auto schema = Object({{"type", String("object")},
                        {"properties", std::move(properties)},
                        {"required", Array({String("type")})},
                        {"additionalProperties", Boolean(false)}});
  if (!preview)
    schema = Object({{"type", String("array")},
                     {"minItems", Number(1)},
                     {"items", std::move(schema)}});
  auto parameters =
      Object({{"type", String("object")},
              {"properties", Object({{field, std::move(schema)}})},
              {"required", Array({String(field)})},
              {"additionalProperties", Boolean(false)}});
  std::string description =
      preview ? "Propose one action for a " + tool.GetString("environment") +
                    " display of " +
                    std::to_string(tool.GetInt("display_width")) + " by " +
                    std::to_string(tool.GetInt("display_height")) + " pixels. "
              : "Propose an ordered list of actions for the client. ";
  description +=
      "Wait for its screenshot. Use only fields for each type. screenshot and "
      "wait take no arguments. click needs button and x,y. double_click needs "
      "x,y,keys. move needs x,y. scroll needs x,y,scroll_x,scroll_y. drag "
      "needs a path of points. keypress needs keys. type needs text.";
  return Object({{"name", String(kComputerToolName)},
                 {"description", String(std::move(description))},
                 {"parameters", std::move(parameters)},
                 {"strict", Boolean(false)}});
}

Status CompleteComputerCall(const ResponsesToolIdentity& identity,
                            const std::string& arguments, Json* item) {
  Json body;
  const bool preview = identity.type == "computer_use_preview";
  const auto field = preview ? "action" : "actions";
  if (!io::ParseJson(arguments, &body, true, kSchemaJsonLimits) ||
      !body.IsObject() || body.object.size() != 1 || !body.Has(field))
    return Status::Fail("Invalid generated computer payload");
  // Neither check IDs nor acknowledgements are model-controlled fields.
  auto candidate = *item;
  Set(&candidate, field, std::move(Field(body, field)));
  const auto& payload = Field(candidate, field);
  const bool review = preview ? NeedsReview(payload)
                              : std::ranges::any_of(payload.array, NeedsReview);
  if (review) {
    auto check =
        Object({{"id", String(detail::NewRequestId("check_"))},
                {"code", String("confirm_computer_actions")},
                {"message", String("Review and approve these actions "
                                   "before interacting with the display.")}});
    Set(&candidate, "pending_safety_checks", Array({std::move(check)}));
  }
  ChatPlanError error;
  auto status = ValidateResponsesItemShape(
      candidate, ResponsesItemShape::kOutput, &error, "item");
  if (status)
    status = CheckPayload(candidate, identity.display_width,
                          identity.display_height, "item", &error);
  if (status) *item = std::move(candidate);
  return status;
}

Status CheckComputerCall(const Json& item, const std::string& path,
                         ChatPlanError* error) {
  if (item.GetString("status") != "completed")
    return Invalid(error, path + ".status", "Computer action is unfinished");
  // A later declaration may have different dimensions or be absent.
  return CheckPayload(item, 0, 0, path, error);
}

Status CheckComputerResult(const Json& call, const Json& output,
                           const std::string& path, ChatPlanError* error) {
  if (Nonnull(output, "status") && output.GetString("status") != "completed")
    return Invalid(error, path + ".status", "Computer result is unfinished");
  std::unordered_map<std::string, const Json*> pending;
  for (const auto& check : call.GetArray("pending_safety_checks")->array)
    pending.emplace(check.GetString("id"), &check);
  const auto at = path + ".acknowledged_safety_checks";
  if (const auto* checks = output.GetArray("acknowledged_safety_checks")) {
    for (const auto& check : checks->array) {
      const auto found = pending.find(check.GetString("id"));
      if (found == pending.end())
        return Invalid(error, at, "Unknown or repeated computer safety check");
      for (const auto* key : {"code", "message"})
        if (Nonnull(check, key) &&
            (!Nonnull(*found->second, key) ||
             check.GetString(key) != found->second->GetString(key)))
          return Invalid(error, at, "Computer safety check differs from call");
      pending.erase(found);
    }
  }
  if (!pending.empty())
    return Invalid(error, at, "Computer actions require explicit approval");
  return {};
}
}  // namespace q4t::server
