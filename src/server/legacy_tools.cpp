#include "q4t/server/legacy_tools.h"

#include <algorithm>

#include "q4t/server/input_contract.h"

namespace q4t::server {
namespace {
io::Json String(std::string value) {
  io::Json out;
  out.type = io::Json::Type::kString;
  out.str = std::move(value);
  return out;
}
io::Json Object(
    std::initializer_list<std::pair<std::string, io::Json>> fields) {
  io::Json out;
  out.type = io::Json::Type::kObject;
  out.object = fields;
  return out;
}
io::Json Array() {
  io::Json out;
  out.type = io::Json::Type::kArray;
  return out;
}
void Erase(io::Json* value, std::string_view field) {
  std::erase_if(value->object,
                [&](const auto& pair) { return pair.first == field; });
}
void Set(io::Json* value, std::string name, io::Json field) {
  Erase(value, name);
  value->object.emplace_back(std::move(name), std::move(field));
}
bool Nonnull(const io::Json& value, const char* field) {
  const auto* item = value.Find(field);
  return item && !item->IsNull();
}
bool FunctionName(const std::string& name) {
  return !name.empty() && name.size() <= 64 &&
         std::all_of(name.begin(), name.end(), [](unsigned char c) {
           return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                  (c >= '0' && c <= '9') || c == '_' || c == '-';
         });
}
}  // namespace

bool HasLegacyTools(const io::Json& request) {
  if (request.Has("functions") || request.Has("function_call")) return true;
  const auto* messages = request.GetArray("messages");
  return messages &&
         std::any_of(messages->array.begin(), messages->array.end(),
                     [](const auto& message) {
                       return message.Has("function_call") ||
                              message.GetString("role") == "function";
                     });
}

Status NormalizeLegacyTools(const io::Json& original, LegacyToolRequest* out,
                            std::string* error_param) {
  *out = {};
  if (error_param) error_param->clear();
  const auto invalid = [&](std::string path, std::string message) {
    if (error_param) *error_param = std::move(path);
    return Status::Fail(std::move(message));
  };
  out->request = original;
  auto& result = out->request;
  const bool legacy_controls =
      Nonnull(original, "functions") || Nonnull(original, "function_call");
  if (legacy_controls &&
      (Nonnull(original, "tools") || Nonnull(original, "tool_choice")))
    return invalid(Nonnull(original, "tools") ? "tools" : "tool_choice",
                   "legacy and current tool controls cannot be mixed");
  if (legacy_controls) {
    if (const auto* choice = result.Find("tool_choice");
        choice && choice->IsNull())
      Erase(&result, "tool_choice");
    // Select the wire format before streaming the first delta. Even one
    // call needs an ID if the client opted into parallel results.
    const auto* parallel = original.Find("parallel_tool_calls");
    if (parallel && !parallel->IsBool())
      return invalid("parallel_tool_calls", "expected boolean");
    out->legacy_output = !parallel || !parallel->boolean;
    if (!parallel) {
      io::Json single;
      single.type = io::Json::Type::kBool;
      single.boolean = false;
      Set(&result, "parallel_tool_calls", single);
    }
  }
  if (const auto* functions = original.Find("functions");
      functions && !functions->IsNull()) {
    if (!functions->IsArray()) return invalid("functions", "expected array");
    if (functions->array.empty() || functions->array.size() > 128)
      return invalid("functions", "functions requires 1 to 128 definitions");
    auto tools = Array();
    for (size_t i = 0; i < functions->array.size(); ++i) {
      const auto& function = functions->array[i];
      const auto path = "functions[" + std::to_string(i) + ']';
      // Forward strict to the same schema planner and final validator as
      // tools[].function. Only the response dialect and call count differ.
      const auto status =
          InputFields(function, {"name", "description", "parameters", "strict"},
                      error_param, path);
      if (!status) return status;
      if (!FunctionName(function.GetString("name")))
        return invalid(path + ".name", "invalid function name");
      tools.array.push_back(
          Object({{"type", String("function")}, {"function", function}}));
    }
    Set(&result, "tools", std::move(tools));
  }
  if (const auto* choice = original.Find("function_call");
      choice && !choice->IsNull()) {
    if (choice->IsString()) {
      if (choice->str != "none" && choice->str != "auto")
        return invalid("function_call",
                       "expected none, auto or a named function");
      Set(&result, "tool_choice", *choice);
    } else {
      const auto status =
          InputFields(*choice, {"name"}, error_param, "function_call");
      if (!status) return status;
      if (!FunctionName(choice->GetString("name")))
        return invalid("function_call.name", "invalid function name");
      Set(&result, "tool_choice",
          Object({{"type", String("function")}, {"function", *choice}}));
    }
  }
  Erase(&result, "functions");
  Erase(&result, "function_call");
  std::string pending_id, pending_name;
  for (auto& [field, messages] : result.object) {
    if (field != "messages" || !messages.IsArray()) continue;
    for (size_t i = 0; i < messages.array.size(); ++i) {
      auto& message = messages.array[i];
      const auto path = "messages[" + std::to_string(i) + ']';
      const auto role = message.GetString("role");
      if (role == "function") {
        if (pending_id.empty())
          return invalid(path + ".role", "orphan function result");
        auto status = InputFields(message, {"role", "name", "content"},
                                  error_param, path);
        if (!status) return status;
        if (message.GetString("name") != pending_name)
          return invalid(path + ".name", "function result does not match call");
        const auto* content = message.Find("content");
        if (!content || (!content->IsString() && !content->IsNull()))
          return invalid(path + ".content",
                         "function result needs text or null");
        const bool empty = content->IsNull();
        Set(&message, "role", String("tool"));
        Set(&message, "tool_call_id", String(pending_id));
        if (empty) Set(&message, "content", String(""));
        pending_id.clear();
        pending_name.clear();
        continue;
      }
      if (!pending_id.empty())
        return invalid(path + ".role", "function result must follow its call");
      const auto* function = message.Find("function_call");
      if (!function) continue;
      if (role != "assistant")
        return invalid(path + ".function_call",
                       "function_call needs assistant role");
      if (!function->IsNull()) {
        // Some clients serialize an unused modern call list as [].
        // Only a real second call or an invalid list is ambiguous.
        if (const auto* modern = message.Find("tool_calls");
            modern && !modern->IsNull() &&
            (!modern->IsArray() || !modern->array.empty()))
          return invalid(path + ".tool_calls",
                         "two call dialects in one message");
        auto status = InputFields(*function, {"name", "arguments"}, error_param,
                                  path + ".function_call");
        if (!status) return status;
        pending_name = function->GetString("name");
        const auto* arguments = function->Find("arguments");
        if (!FunctionName(pending_name))
          return invalid(path + ".function_call.name", "invalid function name");
        if (!arguments || !arguments->IsString())
          return invalid(path + ".function_call.arguments",
                         "expected JSON text");
        if (i + 1 == messages.array.size())
          return invalid(path + ".function_call", "function result missing");
        pending_id = "q4t_legacy_" + std::to_string(i);
        auto calls = Array();
        calls.array.push_back(Object({{"id", String(pending_id)},
                                      {"type", String("function")},
                                      {"function", *function}}));
        Set(&message, "tool_calls", std::move(calls));
      }
      Erase(&message, "function_call");
    }
  }
  return Status();
}

void LegacyToolErrorParam(const io::Json& original, std::string* param) {
  if (!param) return;
  if (Nonnull(original, "functions") && param->starts_with("tools[")) {
    param->replace(0, 5, "functions");
    const auto field = param->find("].function");
    if (field != param->npos) param->erase(field + 1, 9);
  } else if (Nonnull(original, "function_call") &&
             (*param == "tool_choice" || param->starts_with("tool_choice."))) {
    if (param->starts_with("tool_choice.function")) param->erase(11, 9);
    param->replace(0, 11, "function_call");
  }
  const auto* messages = original.GetArray("messages");
  if (!messages) return;
  for (size_t i = 0; i < messages->array.size(); ++i) {
    if (!Nonnull(messages->array[i], "function_call")) continue;
    const auto path = "messages[" + std::to_string(i) + ']';
    const auto calls = path + ".tool_calls";
    const auto call = calls + "[0]";
    if (*param != calls && !param->starts_with(call)) continue;
    // Only this generated call belongs to the deprecated source field.
    // Normalization supplies its ID and type, which both refer to the call.
    const auto function = call + ".function";
    if (param->starts_with(function + '.')) {
      param->replace(0, function.size(), path + ".function_call");
    } else {
      *param = path + ".function_call";
    }
    return;
  }
}

}  // namespace q4t::server
