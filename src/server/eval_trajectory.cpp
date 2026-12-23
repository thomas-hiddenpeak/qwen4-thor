#include "eval_trajectory.h"

#include <algorithm>
#include <unordered_map>

#include "eval_run_state.h"
#include "q4t/server/legacy_tools.h"
#include "q4t/server/file_input.h"
#include "q4t/server/reasoning_options.h"

namespace q4t::server::eval_detail {
namespace {
using namespace object_detail;

ObjectReply Content(Json* content) {
  if (content->IsObject()) *content = Array({*content});
  for (auto& part : content->array) {
    const auto type = part.GetString("type");
    if (part.IsString()) {
      part = Object({{"type", String("input_text")}, {"text", part}});
    } else if (type == "text") {
      Set(&part, "type", String("input_text"));
    } else if (type == "image_url" || type == "file") {
      auto projected = ProjectChatMediaPart(part, &part);
      if (!projected.ok()) return projected;
    }
  }
  return {};
}

ObjectReply ExpandCall(const Json& call, Json* item) {
  const auto type = call.GetString("type");
  const bool custom = type == "custom";
  const auto id = call.GetString("id");
  const auto* payload = call.Find(type);
  const auto key = custom ? "input" : "arguments";
  if ((!custom && type != "function") || id.empty() || !payload ||
      payload->GetString("name").empty() || !payload->Find(key) ||
      !payload->Find(key)->IsString())
    return BadInput("input_messages", "Invalid historical Chat tool call");
  *item =
      Object({{"type", String(custom ? "custom_tool_call" : "function_call")},
              {"call_id", String(id)},
              {"name", *payload->Find("name")},
              {key, *payload->Find(key)}});
  return {};
}
}  // namespace

ObjectReply NormalizeEvalTrajectory(Json* input,
                                    std::vector<size_t>* positions) {
  if (positions) positions->clear();
  if (!input->IsArray()) return {};
  const bool legacy =
      std::any_of(input->array.begin(), input->array.end(), [](const Json& m) {
        return m.Has("function_call") || m.GetString("role") == "function";
      });
  if (legacy) {
    LegacyToolRequest normalized;
    auto status =
        NormalizeLegacyTools(Object({{"messages", *input}}), &normalized);
    if (!status) return BadInput("input_messages", status.message());
    *input = std::move(Field(normalized.request, "messages"));
  }
  auto result = Array();
  std::unordered_map<std::string, bool> custom;
  for (size_t i = 0; i < input->array.size(); ++i) {
    auto& message = input->array[i];
    if (positions) positions->push_back(result.array.size());
    const auto type = message.GetString("type");
    if (type == "function_call" || type == "custom_tool_call")
      custom.emplace(message.GetString("call_id"), type == "custom_tool_call");
    if (message.Has("content")) {
      auto converted = Content(&Field(message, "content"));
      if (!converted.ok()) return converted;
    }
    const auto role = message.GetString("role");
    std::string_view reasoning;
    if (!role.empty()) {
      auto status = ResolveMessageReasoning(message, i, &reasoning);
      if (!status) return BadInput("input_messages", status.message());
    }
    if (role == "tool") {
      const auto id = message.GetString("tool_call_id");
      const auto found = custom.find(id);
      const auto* output = message.Find("content");
      if (found == custom.end() || !output)
        return BadInput("input_messages",
                        "Historical result has no matching tool call");
      result.array.push_back(
          Object({{"type", String(found->second ? "custom_tool_call_output"
                                                : "function_call_output")},
                  {"call_id", String(id)},
                  {"output", *output}}));
      continue;
    }
    if (role == "assistant") {
      if (!reasoning.empty()) {
        auto part = Object({{"type", String("reasoning_text")},
                            {"text", String(std::string(reasoning))}});
        result.array.push_back(Object(
            {{"type", String("reasoning")},
             {"id", String("rs_eval_" + std::to_string(result.array.size()))},
             {"summary", Array()},
             {"content", Array({std::move(part)})}}));
      }
      if (const auto* refused = message.Find("refusal");
          refused && refused->IsString() && !refused->str.empty()) {
        const auto* content = message.Find("content");
        auto parts = content && content->IsArray() ? *content : Array();
        if (content && content->IsString() && !content->str.empty())
          parts.array.push_back(
              Object({{"type", String("output_text")}, {"text", *content}}));
        parts.array.push_back(
            Object({{"type", String("refusal")}, {"refusal", *refused}}));
        Set(&message, "content", std::move(parts));
      }
      std::erase_if(message.object, [](const auto& field) {
        return field.first == "reasoning" ||
               field.first == "reasoning_content" || field.first == "refusal";
      });
    }
    const auto* array = message.GetArray("tool_calls");
    if (!array || role != "assistant") {
      result.array.push_back(std::move(message));
      continue;
    }
    auto calls = std::move(Field(message, "tool_calls"));
    std::erase_if(message.object,
                  [](const auto& f) { return f.first == "tool_calls"; });
    const auto* content = message.Find("content");
    if (content && !content->IsNull() &&
        (!content->IsString() || !content->str.empty()))
      result.array.push_back(std::move(message));
    for (const auto& call : calls.array) {
      Json item;
      auto expanded = ExpandCall(call, &item);
      if (!expanded.ok()) return expanded;
      if (!custom
               .emplace(item.GetString("call_id"),
                        item.GetString("type") == "custom_tool_call")
               .second)
        return BadInput("input_messages", "Duplicate historical tool call ID");
      result.array.push_back(std::move(item));
    }
  }
  *input = std::move(result);
  return {};
}

ObjectReply EvalChatTool(const Json& item, Json* tool) {
  const bool custom = item.GetString("type") == "custom_tool_call";
  const auto type = custom ? "custom" : "function";
  const auto key = custom ? "input" : "arguments";
  const auto* value = item.Find(key);
  if ((!custom && item.GetString("type") != "function_call") ||
      item.GetString("call_id").empty() || item.GetString("name").empty() ||
      !value || !value->IsString())
    return InvalidRecord();
  *tool =
      Object({{"type", String(type)},
              {"id", *item.Find("call_id")},
              {type, Object({{"name", *item.Find("name")}, {key, *value}})}});
  return {};
}
}  // namespace q4t::server::eval_detail
