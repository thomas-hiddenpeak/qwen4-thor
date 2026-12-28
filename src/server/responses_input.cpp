#include "q4t/server/responses_python.h"
#include "q4t/server/responses_input.h"

#include <algorithm>
#include <charconv>
#include <deque>
#include <optional>
#include <unordered_map>
#include <unordered_set>

#include "q4t/server/chat_tool_history.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/local_shell_history.h"
#include "q4t/server/file_input.h"
#include "q4t/server/file_video.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/schema_graph.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_file_search.h"
#include "q4t/server/responses_web_search.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_mcp_binding.h"
#include "q4t/server/responses_program.h"
#include "q4t/server/responses_tool_search.h"
#include "q4t/server/tool_result_contracts.h"
#include "q4t/trace/sha256.h"
#include "native_shell.h"
#include "q4t/server/shell_network.h"
#include "responses_computer.h"
#include "responses_json.h"

namespace q4t::server {
namespace {
using namespace responses_detail;
Status Invalid(ChatPlanError* error, std::string path, std::string message) {
  *error = {"invalid_request", std::move(path)};
  return Status::Fail(std::move(message));
}
Status Unresolved(ChatPlanError* error, std::string path) {
  *error = {"responses_input_resolution_required", std::move(path), 503};
  return Status::Fail("Responses input requires client-scoped resolution");
}
Status DirectCaller(const Json& item, const std::string& path,
                    ChatPlanError* error) {
  const auto* caller = item.Find("caller");
  if (!caller || caller->IsNull()) return {};
  if (!caller->IsObject() || caller->GetString("type").empty())
    return Invalid(error, path + ".caller", "invalid tool caller");
  if (caller->GetString("type") != "direct")
    return Unresolved(error, path + ".caller");
  return InputFields(*caller, {"type"}, &error->param, path + ".caller");
}
Status TextField(const Json& value, const char* key, std::string_view path,
                 ChatPlanError* error) {
  const auto* field = value.Find(key);
  if (!field || !field->IsString())
    return Invalid(error, std::string(path) + '.' + key,
                   "expected a text field");
  return {};
}
bool IsLocalShell(const Json& tool) {
  const auto* environment = tool.Find("environment");
  return environment && environment->GetString("type") == "local";
}
Status ValidateShellDeclaration(const Json& tool, const std::string& path,
                                ChatPlanError* error) {
  auto status = InputFields(tool, {"type", "environment", "allowed_callers"},
                            &error->param, path);
  if (status) status = ValidateResponsesAllowedCallers(tool, error, path);
  if (!status) return status;
  const auto* env = tool.Find("environment");
  if (!env || env->IsNull()) return {};
  const auto at = path + ".environment";
  if (!IsLocalShell(tool))
    return ValidateHostedShellEnvironment(*env, error, at);
  status = InputFields(*env, {"type", "skills"}, &error->param, at);
  if (!status) return status;
  if (const auto* skills = env->Find("skills")) {
    if (!skills->IsArray() || skills->array.size() > 200)
      return Invalid(error, at + ".skills", "Expected up to 200 local skills");
    for (size_t i = 0; i < skills->array.size(); ++i) {
      const auto& skill = skills->array[i];
      const auto key = at + ".skills[" + std::to_string(i) + "]";
      status = InputFields(skill, {"name", "description", "path"},
                           &error->param, key);
      for (const auto* field : {"name", "description", "path"})
        if (status) status = TextField(skill, field, key, error);
      if (!status) return status;
    }
  }
  return {};
}
Status RequireShellRuntime(const Json* tools, const std::string& path,
                           ChatPlanError* error,
                           const ShellNetworkPolicy* deployment) {
  if (!tools || !tools->IsArray()) return {};
  for (size_t i = 0; i < tools->array.size(); ++i) {
    const auto& tool = tools->array[i];
    if (tool.GetString("type") != "shell" || IsLocalShell(tool)) continue;
    const auto key = path + '[' + std::to_string(i) + ']';
    auto status = ValidateShellDeclaration(tool, key, error);
    if (!status) return status;
    const auto* env = tool.Find("environment");
    const auto* network = env ? env->Find("network_policy") : nullptr;
    if (network && !network->IsNull() &&
        network->GetString("type") != "disabled") {
      if (!deployment) return Unresolved(error, key + ".environment");
      auto allowed = CheckShellNetworkPolicy(*network, deployment);
      if (!allowed.ok()) {
        *error = {allowed.code,
                  key + ".environment.network_policy.allowed_domains",
                  allowed.http_status};
        return Status::Fail(allowed.message);
      }
    }
    if (!detail::HostedShellAvailable())
      return Unresolved(error, key + ".environment");
  }
  return {};
}
Status ItemMetadata(const Json& item, std::string_view path,
                    ChatPlanError* error) {
  // These variants have their own status/nullable contract in the SDK graph.
  const auto kind = item.GetString("type");
  if (kind == "computer_call" || kind == "computer_call_output" ||
      kind == "apply_patch_call" || kind == "apply_patch_call_output" ||
      kind == "shell_call" || kind == "shell_call_output") {
    if (Nonnull(item, "id") &&
        (item.GetString("id").empty() || item.GetString("id").size() > 256))
      return Invalid(error, std::string(path) + ".id", "invalid item ID");
    return ValidateResponsesItemShape(item, ResponsesItemShape::kInput, error,
                                      path);
  }
  if (kind.starts_with("mcp_"))
    return ValidateResponsesItemShape(item, ResponsesItemShape::kInput, error,
                                      path);
  if (const auto* type = item.Find("type"); type && !type->IsString())
    return Invalid(error, std::string(path) + ".type", "invalid item type");
  if (const auto* id = item.Find("id");
      id && (!id->IsString() || id->str.empty() || id->str.size() > 256))
    return Invalid(error, std::string(path) + ".id", "invalid item ID");
  // Hosted tools have their own lifecycle states in the public item graph.
  if (kind == "local_shell_call" || kind == "local_shell_call_output" ||
      kind == "web_search_call" || kind == "file_search_call" ||
      kind == "code_interpreter_call")
    return ValidateResponsesItemShape(item, ResponsesItemShape::kInput, error,
                                      path);
  if (const auto* status = item.Find("status");
      status && (!status->IsString() ||
                 (status->str != "in_progress" && status->str != "completed" &&
                  status->str != "incomplete")))
    return Invalid(error, std::string(path) + ".status", "invalid item status");
  return {};
}

// Omitted Responses strict attempts compatible normalization. Never overwrite
// an explicit open map or discard an unsupported keyword just to make it pass.
bool StrictDefaults(Json* schema, size_t depth = 0) {
  if (!schema->IsObject() || depth > 64) return false;
  const auto* type = schema->Find("type");
  bool object = schema->Has("properties") ||
                (type && type->IsString() && type->str == "object");
  if (type && type->IsArray())
    for (const auto& item : type->array)
      object = object || (item.IsString() && item.str == "object");
  if (object) {
    const auto* additional = schema->Find("additionalProperties");
    if (additional && (!additional->IsBool() || additional->boolean))
      return false;
    Set(schema, "additionalProperties", Boolean(false));
    if (!schema->Has("properties")) Set(schema, "properties", Object());
    const auto* properties = schema->Find("properties");
    if (!properties->IsObject()) return false;
    Json required = Array();
    for (const auto& [name, ignored] : properties->object) {
      (void)ignored;
      required.array.push_back(String(name));
    }
    Set(schema, "required", std::move(required));
  }
  for (auto& [key, value] : schema->object) {
    if (key == "properties" || key == "$defs") {
      if (!value.IsObject()) return false;
      for (auto& [name, child] : value.object) {
        (void)name;
        if (!StrictDefaults(&child, depth + 1)) return false;
      }
    } else if (key == "items") {
      if (!StrictDefaults(&value, depth + 1)) return false;
    } else if (key == "anyOf" || key == "allOf" || key == "oneOf") {
      if (!value.IsArray()) return false;
      for (auto& child : value.array)
        if (!StrictDefaults(&child, depth + 1)) return false;
    }
  }
  return true;
}
Status Parts(const Json& value, const std::string& role, std::string_view path,
             Json* content, ChatPlanError* error, bool preparing_files,
             bool prepared_file_media) {
  if (value.IsString()) {
    *content = value;
    return {};
  }
  if (!value.IsArray())
    return Invalid(error, std::string(path), "content requires text or parts");
  if (value.array.empty()) {
    *content = String("");
    return {};
  }
  *content = Array();
  for (size_t i = 0; i < value.array.size(); ++i) {
    const auto& part = value.array[i];
    const auto at = std::string(path) + '[' + std::to_string(i) + ']';
    const auto type = part.GetString("type");
    Status status;
    bool cache_boundary = false;
    int cache_ttl = 0;
    status = ParsePromptCacheBreakpoint(
        part.Find("prompt_cache_breakpoint"), at + ".prompt_cache_breakpoint",
        &cache_boundary, &cache_ttl, &error->param);
    if (!status) return status;
    if (part.Has("prompt_cache_breakpoint") && type != "input_text" &&
        type != "input_image" && type != "input_file" &&
        !(prepared_file_media && type == "input_video_frames"))
      return Invalid(error, at + ".prompt_cache_breakpoint",
                     "Cache breakpoints require an input content block");
    Json mapped;
    if (preparing_files && (type == "input_file" || type == "input_image")) {
      FileInputSource source;
      const auto checked =
          type == "input_file"
              ? ParseFileInputSource(part, FileInputProfile::kResponsesStored,
                                     at, &source)
              : ParseImageInputSource(part, FileInputProfile::kResponsesStored,
                                      at, &source);
      if (!checked.ok()) {
        *error = {checked.code, checked.value.GetString("param"),
                  checked.http_status};
        return Status::Fail(checked.message);
      }
      // This is the actual unresolved part, not a surrogate text prompt.
      mapped = part;
    } else if (type == "input_text" || type == "output_text") {
      status = InputFields(part,
                           {"type", "text", "annotations", "logprobs",
                            "prompt_cache_breakpoint"},
                           &error->param, at);
      if (status) status = TextField(part, "text", at, error);
      if (!status) return status;
      if (type == "output_text" && role != "assistant")
        return Invalid(error, at + ".type", "output_text requires assistant");
      if (type == "input_text" &&
          (part.Has("annotations") || part.Has("logprobs")))
        return Invalid(error, at, "input_text has no output metadata");
      for (const auto* field : {"annotations", "logprobs"})
        if (const auto* data = part.Find(field); data && !data->IsArray())
          return Invalid(error, at + '.' + field,
                         "output metadata is an array");
      std::string text = part.GetString("text");
      if (const auto* annotations = part.GetArray("annotations");
          annotations && !annotations->array.empty())
        text += "\n[Response annotations: " + OutputJson(*annotations) + "]";
      mapped = Object({{"type", String("text")}, {"text", String(text)}});
    } else if (type == "refusal") {
      status = InputFields(part, {"type", "refusal"}, &error->param, at);
      if (status) status = TextField(part, "refusal", at, error);
      if (!status) return status;
      if (role != "assistant")
        return Invalid(error, at + ".type", "refusal requires assistant");
      mapped = part;
    } else if (type == "input_image") {
      status = InputFields(
          part,
          {"type", "detail", "image_url", "file_id", "prompt_cache_breakpoint"},
          &error->param, at);
      if (!status) return status;
      if (Nonnull(part, "file_id")) {
        if (!part.Find("file_id")->IsString() ||
            part.GetString("file_id").empty() || Nonnull(part, "image_url"))
          return Invalid(error, at, "image requires one URL or file ID");
        return Unresolved(error, at + ".file_id");
      }
      status = TextField(part, "image_url", at, error);
      if (!status) return status;
      const auto detail = part.GetString("detail", "auto");
      if (const auto* field = part.Find("detail");
          field &&
          (!field->IsString() || (detail != "auto" && detail != "low" &&
                                  detail != "high" && detail != "original")))
        return Invalid(error, at + ".detail", "invalid input image detail");
      // Preserve requested detail; the model/media planner must implement it,
      // never silently rewrite low/high/original to auto.
      mapped = Object({{"type", String("image_url")},
                       {"image_url", Object({{"url", *part.Find("image_url")},
                                             {"detail", String(detail)}})}});
    } else if (type == "input_video_frames" && prepared_file_media) {
      status = MapPreparedVideoContent(part, &mapped, &error->param);
      if (!status) return Invalid(error, at, status.message());
    } else if (type == "input_file") {
      return Unresolved(error, at);
    } else {
      return Invalid(error, at + ".type", "unresolved Responses content type");
    }
    if (cache_boundary)
      Set(&mapped, "prompt_cache_breakpoint",
          *part.Find("prompt_cache_breakpoint"));
    content->array.push_back(std::move(mapped));
  }
  return {};
}

bool PrivateToolName(std::string_view name) {
  return name.starts_with("q4t_ns_") || name.starts_with("q4t_builtin_");
}

Status ToolSelection(const Json& original, Json* choice, std::string_view path,
                     const std::vector<ResponsesToolIdentity>& identities,
                     ChatPlanError* error, bool public_selector = false) {
  if (original.IsString()) {
    if (original.str != "none" && original.str != "auto" &&
        original.str != "required")
      return Invalid(error, std::string(path), "invalid tool choice mode");
    *choice = original;
    return {};
  }
  if (!original.IsObject())
    return Invalid(error, std::string(path),
                   "tool choice requires text or object");
  const auto type = original.GetString("type");
  if (type == "function" || type == "custom") {
    auto status = InputFields(original, {"type", "name"}, &error->param, path);
    if (!status) return status;
    if (!ValidInputName(original.GetString("name")))
      return Invalid(error, std::string(path) + ".name", "invalid tool name");
    auto name = original.GetString("name");
    const ResponsesToolIdentity* selected = nullptr;
    // Exact global names take precedence. Qualified names are an explicit
    // selector spelling; an unqualified duplicate never picks an arbitrary
    // namespace. The SDK selector has no separate namespace field.
    for (int pass = 0; pass < 3 && !selected; ++pass) {
      for (const auto& identity : identities) {
        if (identity.type != type) continue;
        const bool matches =
            pass == 0   ? identity.name_space.empty() && identity.name == name
            : pass == 1 ? !identity.name_space.empty() &&
                              identity.name_space + '.' + identity.name == name
                        : identity.name == name;
        if (!matches) continue;
        if (selected)
          return Invalid(error, std::string(path) + ".name",
                         "ambiguous tool selector; use a qualified name");
        selected = &identity;
      }
    }
    // Public declarations may themselves use reserved spellings. Only a
    // resolved declaration may select one before adapter expansion.
    if (!selected && public_selector && PrivateToolName(name))
      return Invalid(error, std::string(path) + ".name",
                     "Unknown public tool selector");
    if (selected) name = selected->model_name;
    *choice = Object({{"type", String(type)},
                      {type, Object({{"name", String(std::move(name))}})}});
    return {};
  }
  if (type != "allowed_tools") return Unresolved(error, std::string(path));
  auto status =
      InputFields(original, {"type", "mode", "tools"}, &error->param, path);
  if (!status) return status;
  const auto mode = original.GetString("mode");
  const auto* tools = original.GetArray("tools");
  if ((mode != "auto" && mode != "required") || !tools || tools->array.empty())
    return Invalid(error, std::string(path), "invalid allowed_tools choice");
  auto items = Array();
  for (size_t i = 0; i < tools->array.size(); ++i) {
    const auto& item = tools->array[i];
    if (item.GetString("type") != "function" &&
        item.GetString("type") != "custom")
      return Unresolved(
          error, std::string(path) + ".tools[" + std::to_string(i) + ']');
    Json converted;
    status =
        ToolSelection(item, &converted,
                      std::string(path) + ".tools[" + std::to_string(i) + ']',
                      identities, error, public_selector);
    if (!status) return status;
    items.array.push_back(std::move(converted));
  }
  *choice =
      Object({{"type", String(type)},
              {"allowed_tools",
               Object({{"mode", String(mode)}, {"tools", std::move(items)}})}});
  return {};
}

Status MapNamespaceChoice(const Json& original,
                          const std::vector<ResponsesToolIdentity>& identities,
                          const std::unordered_set<std::string_view>& searches,
                          Json* mapped, ChatPlanError* error,
                          std::string_view path = "tool_choice") {
  *mapped = original;
  const auto type = original.GetString("type");
  if (IsComputerTool(type) || type == "local_shell" ||
      type == "apply_patch" || type == "shell") {
    auto status = InputFields(original, {"type"}, &error->param, path);
    if (!status) return status;
    const auto found = std::ranges::find_if(identities, [&](const auto& tool) {
      return tool.type == type && tool.direct;
    });
    if (found == identities.end())
      return Invalid(error, std::string(path),
                     "Selected client tool is not enabled for direct calls");
    *mapped = Object(
        {{"type", String("function")}, {"name", String(found->model_name)}});
  } else if (type == "function" || type == "custom") {
    Json selected;
    auto status = ToolSelection(original, &selected, path, identities, error,
                                /*public_selector=*/true);
    if (!status) return status;
    // Resolve public names before expanding search choices. A declared
    // collision has its own model name and forces a different search alias.
    const auto& name = *selected.Find(type)->Find("name");
    if (type == "function" && searches.contains(name.str))
      return Invalid(error, std::string(path) + ".name",
                     "Unknown public tool selector");
    Set(mapped, "name", name);
  } else if (type == "allowed_tools") {
    const auto* selected = original.GetArray("tools");
    if (!selected) return {};
    auto items = Array();
    for (size_t i = 0; i < selected->array.size(); ++i) {
      Json item;
      auto status = MapNamespaceChoice(
          selected->array[i], identities, searches, &item, error,
          std::string(path) + ".tools[" + std::to_string(i) + ']');
      if (!status) return status;
      items.array.push_back(std::move(item));
    }
    Set(mapped, "tools", std::move(items));
  }
  return {};
}
}  // namespace

io::Json ResponsesShellFunction(const Json& tool) {
  const auto text = Object({{"type", String("string")}});
  const auto commands = Object({{"type", String("array")}, {"items", text}});
  const auto limit =
      Object({{"type", Array({String("integer"), String("null")})}});
  const auto properties = Object({{"commands", commands},
                                  {"timeout_ms", limit},
                                  {"max_output_length", limit}});
  const auto* env = tool.Find("environment");
  const bool local = env && env->GetString("type") == "local";
  auto description = std::string(
      local ? "Request commands in the client's local shell. "
              "Return commands in order. The client runs them and supplies the "
              "output."
            : "Run the commands in order in the hosted shell. "
              "The working directory is /mnt/data. Use stdout and stderr "
              "and the exit outcome to answer the user.");
  if (local) {
    if (const auto* skills = env->GetArray("skills");
        skills && !skills->array.empty())
      description += " Available local skills: " + OutputJson(*skills);
  }
  return Object(
      {{"name", String(kShellToolName)},
       {"description", String(description)},
       {"parameters", Object({{"type", String("object")},
                              {"properties", properties},
                              {"required", Array({String("commands")})},
                              {"additionalProperties", Boolean(false)}})},
       {"strict", Boolean(false)}});
}

Status ParseResponsesShellAction(const std::string& arguments, Json* action) {
  Json parsed;
  if (!io::ParseJson(arguments, &parsed, true, kSchemaJsonLimits) ||
      !InputFields(parsed, {"commands", "timeout_ms", "max_output_length"}))
    return Status::Fail("Invalid generated shell action");
  const auto* commands = parsed.GetArray("commands");
  if (!commands || !std::ranges::all_of(commands->array, &Json::IsString))
    return Status::Fail("Shell action requires a list of command strings");
  auto next = Object({{"commands", *commands}});
  for (const auto* name : {"timeout_ms", "max_output_length"}) {
    const auto* value = parsed.Find(name);
    if (value && !value->IsNull() && !IsInputInteger(*value))
      return Status::Fail("Invalid shell action limit");
    Set(&next, name, value ? *value : Json());
  }
  *action = std::move(next);
  return {};
}

io::Json ResponsesPatchFunction() {
  auto kinds = Array(
      {String("create_file"), String("update_file"), String("delete_file")});
  auto properties = Object({{"type", Object({{"type", String("string")},
                                             {"enum", std::move(kinds)}})},
                            {"path", Object({{"type", String("string")}})},
                            {"diff", Object({{"type", String("string")}})}});
  auto parameters =
      Object({{"type", String("object")},
              {"properties", std::move(properties)},
              {"required", Array({String("type"), String("path")})},
              {"additionalProperties", Boolean(false)}});
  return Object(
      {{"name", String(kApplyPatchToolName)},
       {"description", String("Request a patch in the client workspace. "
                              "Include diff for create and update, and only "
                              "the path for delete. Wait for the result.")},
       {"parameters", std::move(parameters)},
       {"strict", Boolean(false)}});
}

std::string ResponsesToolModelName(std::string_view name_space,
                                   std::string_view name,
                                   std::string_view type) {
  constexpr std::string_view prefix = "q4t_ns_";
  if (name_space.empty() && !PrivateToolName(name)) return std::string(name);
  const auto key =
      OutputJson(Array({String(std::string(name_space)),
                        String(std::string(name)), String(std::string(type))}));
  const auto hash =
      trace::Sha256({reinterpret_cast<const uint8_t*>(key.data()), key.size()});
  return std::string(prefix) + trace::HexDigest(hash).substr(0, 56);
}

Status PlanResponsesToolIdentities(
    const Json& request, std::vector<ResponsesToolIdentity>* identities,
    ChatPlanError* error) {
  identities->clear();
  *error = {};
  const auto* tools = request.Find("tools");
  if (!tools) return {};
  if (!tools->IsArray() || tools->array.size() > 128)
    return Invalid(error, "tools", "tools must be an array up to 128 items");
  std::unordered_set<std::string> namespaces, public_names, model_names;
  size_t count = 0;
  const auto add = [&](const Json& tool, const std::string& space,
                       const std::string& path) -> Status {
    if (++count > 128) {
      *error = {"tool_resource_exhausted", path, 503};
      return Status::Fail("expanded tools exceed the 128-callable budget");
    }
    const auto type = tool.GetString("type");
    if (type == "shell") {
      auto status = ValidateShellDeclaration(tool, path, error);
      if (!status) return status;
      if (!space.empty() || !model_names.insert(kShellToolName).second)
        return Invalid(error, path, "Invalid or duplicate shell tool");
      identities->push_back({type, type, "", kShellToolName, path, false,
                             ResponsesToolAllows(tool, "direct"),
                             ResponsesToolAllows(tool, "programmatic")});
      return {};
    }
    if (type == "apply_patch") {
      auto status =
          InputFields(tool, {"type", "allowed_callers"}, &error->param, path);
      if (status) status = ValidateResponsesAllowedCallers(tool, error, path);
      if (!status) return status;
      if (!space.empty() || !model_names.insert(kApplyPatchToolName).second)
        return Invalid(error, path, "Invalid or duplicate patch tool");
      identities->push_back({type, type, "", kApplyPatchToolName, path, false,
                             ResponsesToolAllows(tool, "direct"),
                             ResponsesToolAllows(tool, "programmatic")});
      return {};
    }
    if (IsComputerTool(type)) {
      if (!model_names.insert(kComputerToolName).second)
        return Invalid(error, path, "Duplicate computer tool");
      ResponsesToolIdentity identity{type, type, "", kComputerToolName, path};
      auto status = PlanComputerTool(tool, &identity, error);
      if (status) identities->push_back(std::move(identity));
      return status;
    }
    if (type == "local_shell") {
      auto status = InputFields(tool, {"type"}, &error->param, path);
      if (!status) return status;
      if (!model_names.insert(kLocalShellToolName).second)
        return Invalid(error, path, "Duplicate local shell tool");
      identities->push_back(
          {type, type, "", kLocalShellToolName, path, false, true, false});
      return {};
    }
    if (type != "function" && type != "custom") return {};
    const auto name = tool.GetString("name");
    if (!ValidInputName(name))
      return Invalid(error, path + ".name", "invalid tool name");
    const auto key = OutputJson(Array({String(space), String(name)}));
    if (!public_names.insert(key).second)
      return Invalid(error, path + ".name", "duplicate tool in namespace");
    const auto model_name = ResponsesToolModelName(space, name, type);
    if (!model_names.insert(model_name).second)
      return Invalid(error, path + ".name", "model tool identity collision");
    const auto* async = tool.Find("async");
    if (async && !async->IsBool())
      return Invalid(error, path + ".async", "async must be boolean");
    auto callers = ValidateResponsesAllowedCallers(tool, error, path);
    if (!callers) return callers;
    identities->push_back({type, name, space, model_name, path,
                           tool.GetBool("async"),
                           ResponsesToolAllows(tool, "direct"),
                           ResponsesToolAllows(tool, "programmatic")});
    return {};
  };
  for (size_t i = 0; i < tools->array.size(); ++i) {
    const auto& tool = tools->array[i];
    const auto path = "tools[" + std::to_string(i) + ']';
    if (tool.GetString("type") != "namespace") {
      auto status = add(tool, "", path);
      if (!status) return status;
      continue;
    }
    auto status = InputFields(tool, {"type", "name", "description", "tools"},
                              &error->param, path);
    if (!status) return status;
    const auto space = tool.GetString("name");
    if (!ValidInputName(space) || !namespaces.insert(space).second)
      return Invalid(error, path + ".name", "invalid or duplicate namespace");
    if (!tool.Find("description") || !tool.Find("description")->IsString())
      return Invalid(error, path + ".description",
                     "namespace description required");
    const auto* children = tool.GetArray("tools");
    if (!children || children->array.empty())
      return Invalid(error, path + ".tools", "namespace requires tools");
    for (size_t j = 0; j < children->array.size(); ++j) {
      const auto& child = children->array[j];
      const auto at = path + ".tools[" + std::to_string(j) + ']';
      if (child.GetString("type") != "function" &&
          child.GetString("type") != "custom")
        return Invalid(error, at + ".type",
                       "namespace children require function or custom tools");
      status = add(child, space, at);
      if (!status) return status;
    }
  }
  return {};
}

Status NormalizeResponsesInput(const io::Json& request,
                               ResponsesInputPlan* result, ChatPlanError* error,
                               bool allow_empty, bool preparing_files,
                               bool preparing_mcp, const Json* mcp_content,
                               bool prepared_file_media,
                               const Json* web_content, bool multi_agent,
                               std::vector<ResponsesReasoningOrigin>*
                                   reasoning_origins) {
  if (reasoning_origins) reasoning_origins->clear();
  *result = {};
  *error = {};
  ResponsesInputPlan plan;
  plan.items = Array();
  plan.messages = Array();
  const auto append = [&](Json message, std::string path) {
    // Record cache boundaries after phase insertion and tool reordering,
    // then remove the transport fields from the model input.
    if (const auto* value = message.Find("content");
        value && value->IsArray()) {
      auto& content = Field(message, "content");
      for (size_t i = 0; i < content.array.size(); ++i) {
        auto& part = content.array[i];
        if (const auto* boundary = part.Find("prompt_cache_breakpoint")) {
          const auto ttl = boundary->GetString("ttl");
          plan.cache_boundaries.push_back(
              {plan.messages.array.size(), i,
               ttl.empty() ? 0 : (ttl == "12h" ? 43200 : 1800)});
          std::erase_if(part.object, [](const auto& field) {
            return field.first == "prompt_cache_breakpoint";
          });
        }
      }
    }
    plan.messages.array.push_back(std::move(message));
    plan.message_paths.push_back(std::move(path));
  };
  if (const auto* instructions = request.Find("instructions");
      instructions && !instructions->IsNull()) {
    if (!instructions->IsString())
      return Invalid(error, "instructions",
                     "instructions requires text or null");
    append(Object({{"role", String("developer")}, {"content", *instructions}}),
           "instructions");
  }
  const auto* input = request.Find("input");
  if (input && input->IsString()) {
    plan.items.array.push_back(Object({{"type", String("message")},
                                       {"role", String("user")},
                                       {"content", *input}}));
  } else if (input && input->IsArray()) {
    plan.items = *input;
  } else if (input) {
    return Invalid(error, "input", "input requires text or an array of items");
  }
  if (plan.items.array.size() > 4096)
    return Invalid(error, "input", "input exceeds 4096 items");
  auto binding = ResolveFunctionOutputIds({}, plan.items.array, "input");
  if (!binding.ok())
    return Invalid(error, binding.value.GetString("param"), binding.message);

  ResponsesToolHistory discovery;
  const auto* declared = request.Find("tools");
  const bool dynamic =
      HasResponsesToolDiscovery(declared ? *declared : Json(), plan.items);
  std::unordered_map<std::string, bool> call_formats;
  const auto remember_formats = [&](const Json& tools) {
    for (const auto& tool : tools.array)
      if (const auto* function = tool.Find("function"))
        call_formats[function->GetString("name")] =
            NeedsJsonToolArguments(*function);
  };
  if (dynamic) {
    auto status = ResolveResponsesToolHistory(declared ? *declared : Array(),
                                              plan.items, &discovery, error);
    if (!status) return status;
    auto initial = discovery.initial.eager;
    if (!discovery.initial.search.IsNull())
      initial.array.push_back(discovery.initial.search);
    Json native, ignored;
    status = NormalizeActiveResponsesTools(
        Object({{"tools", initial}, {"input", plan.items}}), discovery.initial,
        &native, &ignored, error, preparing_mcp);
    if (!status) return status;
    remember_formats(native);
  }
  size_t activation = 0;
  std::deque<std::string> server_searches;
  LocalShellHistory local_shell;
  std::unordered_map<std::string, const Json*> computers;
  std::unordered_map<std::string, std::string> client_result_types;

  Json assistant =
      Object({{"role", String("assistant")}, {"content", String("")}});
  Json calls = Array();
  std::vector<std::pair<Json, std::string>> results;
  std::vector<std::pair<Json, std::string>> intervening;
  std::unordered_map<std::string, bool> expected;
  std::unordered_map<std::string, std::pair<std::string, std::string>> names;
  std::unordered_set<std::string> returned, call_ids, item_ids, async_ids;
  // Internal Chat call IDs must also avoid public IDs in later input items.
  std::unordered_set<std::string_view> input_call_ids;
  for (const auto& item : plan.items.array) {
    if (const auto* id = item.Find("call_id"); id && id->IsString())
      input_call_ids.insert(id->str);
  }
  const auto id_in_use = [&](const std::string& id) {
    return input_call_ids.contains(id) || call_ids.contains(id) ||
           expected.contains(id);
  };
  std::vector<size_t> async_function_inputs;
  std::unordered_set<std::string> program_ids, program_results;
  std::unordered_map<std::string, std::pair<std::string, Json>> agent_actions;
  // A hosted wait can publish the child's final message before its result.
  // Match at most one child message to each unfinished wait, in call order.
  std::unordered_map<std::string, std::deque<std::string>> agent_waits;
  struct ProgramChild {
    std::string parent;
    std::string output_type;
  };
  std::unordered_map<std::string, ProgramChild> program_children;
  std::unordered_set<std::string> program_child_results;
  std::string reasoning, assistant_path;
  std::vector<size_t> reasoning_sources;
  size_t automatic_returns = 0;
  // Reasoning and parallel calls share one assistant message. A missing
  // result belongs to the first unanswered synchronous invocation, which
  // can be different from the message's first source item.
  std::vector<size_t> call_sources;
  const auto pending_source = [&]() -> std::optional<size_t> {
    for (size_t i = 0; i < calls.array.size(); ++i) {
      const auto id = calls.array[i].GetString("id");
      if (!returned.contains(id) && !async_ids.contains(id))
        return call_sources[i];
    }
    return std::nullopt;
  };
  const auto missing_output = [&](size_t index) {
    return Invalid(error, "input[" + std::to_string(index) + "]",
                   "missing output for a tool call");
  };
  const auto flush = [&]() -> Status {
    if (const auto pending = pending_source()) return missing_output(*pending);
    if (!reasoning.empty() || !calls.array.empty() ||
        !assistant.GetString("content").empty()) {
      if (!reasoning.empty()) {
        Set(&assistant, "reasoning", String(reasoning));
        // Defer assigning the message until calls and steering are ordered.
        if (reasoning_origins) {
          for (const auto source : reasoning_sources)
            reasoning_origins->push_back({source, plan.messages.array.size()});
          reasoning_sources.clear();
        }
      }
      if (!calls.array.empty()) Set(&assistant, "tool_calls", calls);
      append(assistant, assistant_path);
    }
    for (auto& [message, path] : results)
      append(std::move(message), std::move(path));
    // Only Chat needs adjacent calls and results. Keep intervening approval
    // metadata and steering in source order, with their original roles.
    for (auto& [message, path] : intervening)
      append(std::move(message), std::move(path));
    assistant =
        Object({{"role", String("assistant")}, {"content", String("")}});
    calls = Array();
    call_sources.clear();
    results.clear();
    intervening.clear();
    automatic_returns = 0;
    reasoning.clear();
    assistant_path.clear();
    return {};
  };

  for (size_t i = 0; i < plan.items.array.size(); ++i) {
    const auto& item = plan.items.array[i];
    const auto path = input && input->IsString()
                          ? "input"
                          : "input[" + std::to_string(i) + ']';
    if (!item.IsObject())
      return Invalid(error, path, "input item must be object");
    const auto type = item.GetString("type", "message");
    const auto add_call = [&](Json call) {
      calls.array.push_back(std::move(call));
      call_sources.push_back(i);
    };
    const bool user_message = type == "message" &&
                              item.GetString("role") == "user" &&
                              !item.Has("agent");
    const auto* source =
        multi_agent && type == "message" ? item.Find("agent") : nullptr;
    bool wait_child = false;
    if (source && source->IsObject() && item.GetString("role") == "assistant" &&
        (item.GetString("status") == "completed" ||
         item.GetString("status") == "incomplete")) {
      const auto wait = agent_waits.find(source->GetString("agent_name"));
      if (wait != agent_waits.end()) {
        auto& ids = wait->second;
        while (!ids.empty() && returned.contains(ids.front())) ids.pop_front();
        wait_child = !ids.empty();
        if (wait_child) ids.pop_front();
      }
    }
    if (!intervening.empty()) {
      if (const auto pending = pending_source(); !pending) {
        auto ready = flush();
        if (!ready) return ready;
      } else if (intervening.back().first.GetString("role") == "user" &&
                 !user_message && !wait_child &&
                 !type.ends_with("_call_output") &&
                 type != "tool_search_output" &&
                 type != "mcp_approval_response") {
        // Proposals may occur between parallel calls. User input or a
        // decision closes that batch to further assistant calls.
        return missing_output(*pending);
      }
    }
    const bool agent_call = type == "multi_agent_call";
    const bool agent_item =
        multi_agent && (agent_call || type == "multi_agent_call_output");
    auto status = agent_item
        ? ValidateMultiAgentShape(item, agent_call ? MultiAgentShape::kInputCall
                                                   : MultiAgentShape::kInputResult,
                                  error, path)
        : ItemMetadata(item, path, error);
    // References, prior turns and conversation items may predate the current
    // admission checks. Validate the original text before adding annotations.
    if (status) status = ValidateResponsesHistoryMetadata(item, path, error);
    if (!status) return status;
    if (Nonnull(item, "id") && !item_ids.insert(item.GetString("id")).second)
      return Invalid(error, path + ".id", "duplicate input item ID");
    if (agent_item) {
      const auto id = item.GetString("call_id");
      const auto action = item.GetString("action");
      if (Nonnull(item, "id") &&
          (item.GetString("id").empty() || item.GetString("id").size() > 256))
        return Invalid(error, path + ".id", "Invalid input item ID");
      if (id.empty() || id.size() > 256)
        return Invalid(error, path + ".call_id", "Invalid multi-agent call ID");
      if (agent_call) {
        if (!results.empty() && calls.array.size() == results.size()) {
          status = flush();
          if (!status) return status;
        }
        Json arguments;
        if (!io::ParseJson(item.GetString("arguments"), &arguments, true,
                           kSchemaJsonLimits) || !arguments.IsObject())
          return Invalid(error, path + ".arguments", "Invalid action arguments");
        if (!call_ids.insert(id).second)
          return Invalid(error, path + ".call_id", "Duplicate multi-agent call");
        const auto* owner = item.Find("agent");
        agent_actions.try_emplace(id, action, owner ? *owner : Json());
        if (action == "wait_agent") {
          const auto target = arguments.GetString("target");
          const auto parent = owner && owner->IsObject()
                                  ? owner->GetString("agent_name")
                                  : "root";
          if (!parent.empty() && target.size() > parent.size() + 1 &&
              target.starts_with(parent + "/"))
            agent_waits[target].push_back(id);
        }
        if (assistant_path.empty()) assistant_path = path;
        add_call(Object(
            {{"id", String(id)},
             {"type", String("function")},
             {"function", Object({{"name", String("multi_agent_" + action)},
                                  {"arguments", *item.Find("arguments")}})}}));
      } else {
        const auto match = agent_actions.find(id);
        if (match == agent_actions.end() || match->second.first != action ||
            !returned.insert(id).second)
          return Invalid(error, path + ".call_id",
                         "Unmatched or duplicate multi-agent result");
        // Storage assigns fresh item IDs to independent count/create calls.
        // Only the public action, participants and result enter the prompt.
        auto record = Object({{"action", String(action)},
                              {"output", *item.Find("output")}});
        if (const auto* agent = item.Find("agent"))
          Set(&record, "agent", *agent);
        if (!match->second.second.IsNull())
          Set(&record, "call_agent", match->second.second);
        results.emplace_back(Object({{"role", String("tool")},
                                     {"tool_call_id", String(id)},
                                     {"content", String(OutputJson(record))}}),
                             path);
        ++automatic_returns;
      }
    } else if (type == "mcp_list_tools") {
      // The request owner authenticates this catalog. The actual definitions
      // are rendered by the model tool adapter, not as a privileged message.
      // Preserve listing failures as data instead of claiming an empty list.
      if (Nonnull(item, "error")) {
        if (assistant_path.empty()) assistant_path = path;
        Set(&assistant, "content",
            String(assistant.GetString("content") +
                   "\n[MCP tool listing failed]\n" + OutputJson(item)));
      }
    } else if (type == "mcp_approval_request" ||
               type == "mcp_approval_response") {
      // Permission metadata is not a completed tool execution. Keep the
      // actual decision/arguments in their participant role, never synthesize
      // a successful tool result or dispatch from this pure projection.
      auto message = Object(
          {{"role", String(type == "mcp_approval_request" ? "assistant"
                                                         : "user")},
           {"content", String("[MCP approval]\n" + OutputJson(item))}});
      if (pending_source()) {
        intervening.emplace_back(std::move(message), path);
      } else {
        status = flush();
        if (!status) return status;
        append(std::move(message), path);
      }
    } else if (type == "mcp_call") {
      const auto terminal = item.GetString("status");
      if (terminal != "completed" && terminal != "failed") {
        if (assistant_path.empty()) assistant_path = path;
        Set(&assistant, "content",
            String(assistant.GetString("content") +
                   "\n[Unfinished MCP call; no result]\n" + OutputJson(item)));
        continue;
      }
      if (results.size() > automatic_returns) {
        status = flush();
        if (!status) return status;
      }
      const auto id = item.GetString("id");
      if (!call_ids.insert(id).second)
        return Invalid(error, path + ".id", "Duplicate MCP call identity");
      Json arguments;
      if (!io::ParseJson(item.GetString("arguments"), &arguments, true,
                         kSchemaJsonLimits) ||
          !arguments.IsObject())
        return Invalid(error, path + ".arguments", "Invalid MCP arguments");
      const auto model_name = ResponsesMcpModelName(
          item.GetString("server_label"), item.GetString("name"));
      if (assistant_path.empty()) assistant_path = path;
      add_call(Object(
          {{"id", String(id)},
           {"type", String("function")},
           {"function", Object({{"name", String(model_name)},
                                {"arguments", *item.Find("arguments")}})}}));
      // A result remains source data. The private invocation owner, not this
      // projection, validates original input/output schemas and execution.
      auto result = Object({{"status", String(terminal)},
                            {"output", Json()},
                            {"error", Json()}});
      for (const auto* key : {"output", "error"})
        if (const auto* value = item.Find(key)) Set(&result, key, *value);
      Json content = String(OutputJson(result));
      if (mcp_content) {
        const auto* prepared = mcp_content->Find(id);
        if (!prepared || !prepared->IsArray())
          return Unresolved(error, path + ".output");
        status = Parts(*prepared, "tool", path + ".output", &content, error,
                       preparing_files, true);
        if (!status) return status;
      }
      results.emplace_back(Object({{"role", String("tool")},
                                   {"tool_call_id", String(id)},
                                   {"content", std::move(content)}}),
                           path);
      expected.emplace(id, false);
      returned.insert(id);
      ++automatic_returns;
    } else if (type == "program" || type == "program_output") {
      status = ValidateResponsesItemShape(item, ResponsesItemShape::kInput,
                                          error, path);
      if (!status) return status;
      const auto id = item.GetString("call_id");
      if (id.empty() || id.size() > 256)
        return Invalid(error, path + ".call_id", "Invalid program call ID");
      if (type == "program") {
        if (!results.empty()) {
          status = flush();
          if (!status) return status;
        }
        if (!call_ids.insert(id).second || !program_ids.insert(id).second)
          return Invalid(error, path, "Duplicate program call");
        // The execution owner authenticates the fingerprint before any
        // dispatch. Template history contains code/result, never sealed state
        // or intermediate client outputs intended only for program execution.
        if (assistant_path.empty()) assistant_path = path;
        add_call(Object(
            {{"id", String(id)},
             {"type", String("function")},
             {"function", Object({{"name", String(kResponsesProgramModelName)},
                                  {"arguments",
                                   String(OutputJson(Object(
                                       {{"code", *item.Find("code")}})))}})}}));
        expected.emplace(id, false);
        async_ids.insert(id);
        plan.async_tool_call_ids.push_back(id);
      } else {
        if (!program_ids.contains(id) || !program_results.insert(id).second)
          return Invalid(error, path, "Orphan or duplicate program output");
        returned.insert(id);
        Json content, mapped;
        status =
            DecodeResponsesProgramOutput(item.GetString("result"), &content);
        if (status)
          status = Parts(content, "tool", path + ".result", &mapped, error,
                         preparing_files, true);
        if (!status) return status;
        results.emplace_back(Object({{"role", String("tool")},
                                     {"tool_call_id", String(id)},
                                     {"content", std::move(mapped)}}),
                             path);
        ++automatic_returns;
      }
    } else if (const auto* caller = item.Find("caller");
               caller && caller->GetString("type") == "program") {
      status = InputFields(*caller, {"type", "caller_id"}, &error->param,
                           path + ".caller");
      if (!status) return status;
      const auto parent = caller->GetString("caller_id");
      const auto id = item.GetString("call_id");
      if (!program_ids.contains(parent) || program_results.contains(parent) ||
          id.empty() || id.size() > 256)
        return Invalid(error, path, "Invalid program child relationship");
      const bool invocation =
          type == "function_call" || type == "custom_tool_call" ||
          type == "apply_patch_call" || type == "shell_call";
      const bool result =
          type == "function_call_output" || type == "custom_tool_call_output" ||
          type == "apply_patch_call_output" || type == "shell_call_output";
      if (!invocation && !result)
        return Invalid(error, path, "Invalid program caller item");
      auto public_item = item;
      if (type == "custom_tool_call" || type == "custom_tool_call_output")
        std::erase_if(public_item.object, [](const auto& field) {
          return field.first == "status" || field.first == "created_by";
        });
      status = ValidateProgramItemShape(std::move(public_item),
                                        prepared_file_media, error, path);
      if (!status) return status;
      if (type == "shell_call_output" &&
          item.GetString("status") == "in_progress")
        return Invalid(error, path + ".status",
                       "Shell result is still in progress");
      if (invocation) {
        if (!call_ids.insert(id).second ||
            !program_children.emplace(id, ProgramChild{parent, type + "_output"})
                 .second ||
            item.GetString("status", "completed") != "completed")
          return Invalid(error, path, "Invalid program child call");
      } else if (const auto child = program_children.find(id);
                 child == program_children.end() ||
                 child->second.parent != parent ||
                 child->second.output_type != type ||
                 !program_child_results.insert(id).second) {
        return Invalid(error, path, "Orphan or duplicate program child result");
      }
    } else if (program_children.contains(item.GetString("call_id"))) {
      return Invalid(error, path + ".caller",
                     "Program child requires its caller");
    } else if (type == "message") {
      const bool pending = pending_source().has_value();
      const bool defer_user = user_message && pending;
      const auto* parts = item.GetArray("content");
      const bool batch_text =
          pending && results.size() == automatic_returns && !item.Has("agent") &&
          item.GetString("type") == "message" &&
          item.GetString("role") == "assistant" &&
          item.GetString("status") == "completed" && parts &&
          !parts->array.empty() &&
          std::ranges::all_of(parts->array, [](const Json& part) {
            return part.GetString("type") == "output_text";
          });
      if (!defer_user && !batch_text && !wait_child) {
        status = flush();
        if (!status) return status;
      }
      status = source
          ? ValidateMultiAgentShape(item, MultiAgentShape::kOutputMessage,
                                    error, path)
          : InputFields(item,
                           {"id", "type", "role", "content", "status", "phase"},
                           &error->param, path);
      if (!status) return status;
      const auto role = item.GetString("role");
      if (role != "user" && role != "assistant" && role != "system" &&
          role != "developer")
        return Invalid(error, path + ".role", "invalid Responses message role");
      const auto* value = item.Find("content");
      if (!value) return Invalid(error, path + ".content", "content required");
      Json content;
      status = Parts(*value, role, path + ".content", &content, error,
                     preparing_files, prepared_file_media);
      if (!status) return status;
      // Keep the validated item in history. As on the original model turn,
      // only the wait result enters the parent's tool exchange.
      if (wait_child) continue;
      if (source && source->IsObject() && source->GetString("agent_name") != "root") {
        auto record = Object({{"agent", *source}, {"content", std::move(content)}});
        append(Object({{"role", String("user")},
                       {"content", String("[Agent message]\n" + OutputJson(record))}}), path);
        continue;
      }
      if (const auto* phase = item.Find("phase"); phase && !phase->IsNull()) {
        if (role != "assistant" || !phase->IsString() ||
            (phase->str != "commentary" && phase->str != "final_answer"))
          return Invalid(error, path + ".phase", "invalid assistant phase");
        // Qwen has no phase token. Preserve the semantic tag as assistant
        // content, without promoting it to an instruction/participant role.
        if (!batch_text)
          plan.phase_origins.push_back(
              {plan.messages.array.size(), content.IsString()});
        if (content.IsString())
          content =
              Array({Object({{"type", String("text")}, {"text", content}})});
        content.array.insert(
            content.array.begin(),
            Object(
                {{"type", String("text")},
                 {"text", String("[Response phase: " + phase->str + "]\n")}}));
      }
      if (batch_text) {
        // Responses can emit assistant text between parallel calls, including
        // the native tool separator. Chat represents that turn with one
        // assistant content and its tool_calls. Keep the public items intact.
        auto& text = Field(assistant, "content").str;
        for (const auto& part : content.array) text += part.GetString("text");
        continue;
      }
      auto message =
          Object({{"role", String(role)}, {"content", std::move(content)}});
      if (defer_user)
        intervening.emplace_back(std::move(message), path);
      else
        append(std::move(message), path);
    } else if (type == "reasoning") {
      if (!results.empty()) {
        status = flush();
        if (!status) return status;
      }
      status = InputFields(
          item,
          {"id", "type", "summary", "content", "encrypted_content", "status"},
          &error->param, path);
      if (!status) return status;
      if (!item.Has("id") || !item.GetArray("summary"))
        return Invalid(error, path,
                       "reasoning item requires ID and summary array");
      if (Nonnull(item, "encrypted_content"))
        return Unresolved(error, path + ".encrypted_content");
      if (assistant_path.empty()) assistant_path = path;
      const auto before = reasoning.size();
      for (const char* key : {"content", "summary"}) {
        const auto* values = item.Find(key);
        if (!values) continue;
        if (!values->IsArray())
          return Invalid(error, path + '.' + key,
                         "reasoning field is an array");
        for (size_t j = 0; j < values->array.size(); ++j) {
          const auto& part = values->array[j];
          const auto at = path + '.' + key + '[' + std::to_string(j) + ']';
          status = InputFields(part, {"type", "text"}, &error->param, at);
          if (status) status = TextField(part, "text", at, error);
          if (!status) return status;
          if (part.GetString("type") != (std::string_view(key) == "content"
                                             ? "reasoning_text"
                                             : "summary_text"))
            return Invalid(error, at + ".type", "invalid reasoning part type");
          if (std::string_view(key) == "summary")
            reasoning += "\n[Reasoning summary]\n";
          reasoning += part.GetString("text");
        }
      }
      if (reasoning_origins && reasoning.size() != before)
        reasoning_sources.push_back(i);
    } else if (type == "tool_search_call") {
      if (!results.empty()) {
        status = flush();
        if (!status) return status;
      }
      if (item.GetString("status", "completed") != "completed") {
        // A skipped/incomplete parallel call may precede a sibling's result.
        // Keep the explicit record as assistant data without closing that
        // sibling early or inventing a result for the unfinished call.
        if (assistant_path.empty()) assistant_path = path;
        Set(&assistant, "content",
            String(assistant.GetString("content") +
                   "\n[Unfinished tool discovery]\n" + OutputJson(item)));
        continue;
      }
      const bool server = item.GetString("execution", "client") == "server";
      auto id = item.GetString("call_id");
      if (server) {
        id = "history_tool_search_" + std::to_string(i);
        while (id_in_use(id)) id += '_';
        server_searches.push_back(id);
      }
      if (!call_ids.insert(id).second)
        return Invalid(error, path + ".call_id", "Duplicate tool call ID");
      if (assistant_path.empty()) assistant_path = path;
      const auto name = std::string(kResponsesToolSearchModelName);
      add_call(Object(
          {{"id", String(id)},
           {"type", String("function")},
           {"function",
            Object({{"name", String(name)},
                    {"arguments",
                     String(OutputJson(Object(
                         {{"arguments_json", String(OutputJson(*item.Find(
                                                 "arguments")))}})))}})}}));
      plan.tool_call_formats.push_back({id, call_formats[name]});
      expected.emplace(id, false);
    } else if (type == "tool_search_output" || type == "additional_tools") {
      if (type == "tool_search_output" &&
          item.GetString("status", "completed") == "in_progress")
        continue;
      std::string definitions;
      if (activation < discovery.activations.size() &&
          discovery.activations[activation].item_index == i) {
        Json native, ignored;
        status = NormalizeActiveResponsesTools(
            Object({{"tools", discovery.activations[activation].definitions},
                    {"input", plan.items}}),
            discovery.initial, &native, &ignored, error, preparing_mcp);
        if (status) status = RenderChatToolDefinitions(native, &definitions);
        if (!status) return status;
        remember_formats(native);
        ++activation;
      }
      if (type == "additional_tools") {
        status = flush();
        if (!status) return status;
        append(Object({{"role", String("developer")},
                       {"content", String("Additional available tools:\n" +
                                          definitions)}}),
               path);
        continue;
      }
      auto id = item.GetString("call_id");
      if (item.GetString("execution", "client") == "server") {
        if (server_searches.empty())
          return Invalid(error, path, "Orphan server discovery result");
        id = server_searches.front();
        server_searches.pop_front();
      }
      if (!expected.contains(id) || !returned.insert(id).second)
        return Invalid(error, path + ".call_id", "Invalid discovery result");
      results.emplace_back(
          Object({{"role", String("tool")},
                  {"tool_call_id", String(id)},
                  {"content", String("Tool discovery status: " +
                                     item.GetString("status", "completed") +
                                     "\n" + definitions)}}),
          path);
      // Definitions take effect at this result, before the next model call.
      // Keep simultaneous search results together until every call closes.
      const bool closed = std::all_of(
          calls.array.begin(), calls.array.end(), [&](const auto& call) {
            const auto key = call.GetString("id");
            return returned.contains(key) || async_ids.contains(key);
          });
      if (closed) {
        status = flush();
        if (!status) return status;
      }
    } else if (type == "code_interpreter_call") {
      const auto prefix = "history_python_" + std::to_string(i);
      auto id = prefix;
      for (size_t n = 0; id_in_use(id); ++n)
        id = prefix + "_" + std::to_string(n);
      auto args = Object({{"code", *item.Find("code")}});
      add_call(Object(
          {{"id", String(id)},
           {"type", String("function")},
           {"function", Object({{"name", String(kPythonToolName)},
                                {"arguments", String(OutputJson(args))}})}}));
      auto data =
          Object({{"status", String(item.GetString("status"))},
                  {"container_id", String(item.GetString("container_id"))}});
      if (const auto* outputs = item.Find("outputs"))
        Set(&data, "outputs", *outputs);
      results.emplace_back(Object({{"role", String("tool")},
                                   {"tool_call_id", String(id)},
                                   {"content", String(OutputJson(data))}}),
                           path);
      expected.emplace(id, false);
      returned.insert(id);
      ++automatic_returns;
    } else if (type == "web_search_call") {
      std::string id = "history_web_search_" + std::to_string(i);
      const auto base = id;
      for (size_t suffix = 0; id_in_use(id); ++suffix)
        id = base + '_' + std::to_string(suffix);
      const auto* action = item.Find("action");
      add_call(
          Object({{"id", String(id)},
                  {"type", String("function")},
                  {"function",
                   Object({{"name", String("web_search")},
                           {"arguments",
                            String(action ? OutputJson(*action) : "{}")}})}}));
      const auto* context = web_content ? FindWebContext(*web_content, item) : nullptr;
      auto result =
          Object({{"status", *item.Find("status")},
                  {"results_available", Boolean(context != nullptr)},
                  {"retrieved_sources", context ? *context : Json()}});
      if (!action) Set(&result, "action_available", Boolean(false));
      results.emplace_back(Object({{"role", String("tool")}, {"tool_call_id", String(id)},
        {"content", String(OutputJson(result))}}), path);
      expected.emplace(id, false);
      returned.insert(id);
      ++automatic_returns;
    } else if (type == "file_search_call") {
      // This is historical evidence, not a request to execute a search. Keep
      // missing results explicitly unknown, never re-fetch them or treat a
      // searching/failed item as a successfully completed empty search.
      std::string id = "history_file_search_" + std::to_string(i);
      while (id_in_use(id)) id += '_';
      call_ids.insert(id);
      if (assistant_path.empty()) assistant_path = path;
      add_call(
          Object({{"id", String(id)},
                  {"type", String("function")},
                  {"function",
                   Object({{"name", String("file_search")},
                           {"arguments",
                            String(OutputJson(Object(
                                {{"queries", *item.Find("queries")}})))}})}}));
      const auto* data = item.GetArray("results");
      auto passages = data ? *data : Json();
      for (auto& passage : passages.array) {
        const auto file = passage.GetString("file_id");
        if (!file.empty())
          Set(&passage, "citation_marker", String("[file:" + file + ']'));
      }
      const auto result =
          Object({{"status", *item.Find("status")},
                  {"results_available", Boolean(data != nullptr)},
                  {"results", std::move(passages)}});
      results.emplace_back(Object({{"role", String("tool")},
                                   {"tool_call_id", String(id)},
                                   {"content", String(OutputJson(result))}}),
                           path);
      expected.emplace(id, false);
      returned.insert(id);
      ++automatic_returns;
    } else if (type == "apply_patch_call" ||
               type == "apply_patch_call_output" || type == "shell_call" ||
               type == "shell_call_output") {
      const auto id = item.GetString("call_id");
      if (id.empty() || id.size() > 256)
        return Invalid(error, path + ".call_id", "Invalid client tool call ID");
      status = DirectCaller(item, path, error);
      if (!status) return status;
      const bool patch = type.starts_with("apply_patch_");
      const auto state = item.GetString("status", "completed");
      if (state == "in_progress")
        return Invalid(error, path + ".status", "Client tool is unfinished");
      if (!type.ends_with("_output")) {
        if (results.size() > automatic_returns) {
          status = flush();
          if (!status) return status;
        }
        if (!call_ids.insert(id).second)
          return Invalid(error, path + ".call_id", "Duplicate client call ID");
        client_result_types.emplace(id, type + "_output");
        if (assistant_path.empty()) assistant_path = path;
        auto arguments = patch ? *item.Find("operation") : *item.Find("action");
        if (!patch) {
          if (const auto* environment = item.Find("environment"))
            Set(&arguments, "environment", *environment);
          if (state != "completed") Set(&arguments, "status", String(state));
        }
        auto function = Object(
            {{"name", String(patch ? kApplyPatchToolName : kShellToolName)},
             {"arguments", String(OutputJson(arguments))}});
        add_call(Object({{"id", String(id)},
                         {"type", String("function")},
                         {"function", std::move(function)}}));
      } else {
        const auto match = client_result_types.find(id);
        if (match == client_result_types.end() || match->second != type ||
            !returned.insert(id).second)
          return Invalid(error, path + ".call_id",
                         "Orphan, mismatched or duplicate client result");
        auto outcome = Object({{"status", String(state)}});
        if (const auto* value = item.Find("output"))
          Set(&outcome, "output", *value);
        if (const auto* limit = item.Find("max_output_length"))
          Set(&outcome, "max_output_length", *limit);
        results.emplace_back(Object({{"role", String("tool")},
                                     {"tool_call_id", String(id)},
                                     {"content", String(OutputJson(outcome))}}),
                             path);
      }
    } else if (type == "computer_call") {
      if (results.size() > automatic_returns) {
        status = flush();
        if (!status) return status;
      }
      status = CheckComputerCall(item, path, error);
      if (!status) return status;
      const auto id = item.GetString("call_id");
      if (!call_ids.insert(id).second)
        return Invalid(error, path + ".call_id", "Duplicate computer call ID");
      computers.emplace(id, &item);
      if (assistant_path.empty()) assistant_path = path;
      const auto field = item.Has("actions") ? "actions" : "action";
      auto arguments = Object({{field, *item.Find(field)}});
      auto function = Object({{"name", String(kComputerToolName)},
                              {"arguments", String(OutputJson(arguments))}});
      add_call(Object({{"id", String(id)},
                       {"type", String("function")},
                       {"function", std::move(function)}}));
    } else if (type == "computer_call_output") {
      const auto id = item.GetString("call_id");
      const auto found = computers.find(id);
      if (found == computers.end() || !returned.insert(id).second)
        return Invalid(error, path + ".call_id",
                       "Orphan or duplicate computer result");
      status = CheckComputerResult(*found->second, item, path, error);
      if (!status) return status;
      // Keep the public screenshot and its binding intact. Only the model
      // prompt uses an image content part.
      auto image = *item.Find("output");
      Set(&image, "type", String("input_image"));
      Json content;
      const auto at = path + ".output";
      status = Parts(Array({std::move(image)}), "tool", at, &content, error,
                     preparing_files, prepared_file_media);
      if (!status) {
        if (error->param.starts_with(at + "[0]"))
          error->param.erase(at.size(), 3);
        return status;
      }
      results.emplace_back(Object({{"role", String("tool")},
                                   {"tool_call_id", String(id)},
                                   {"content", std::move(content)}}),
                           path);
    } else if (type == "local_shell_call" ||
               type == "local_shell_call_output") {
      if (item.GetString("status", "completed") != "completed")
        return Invalid(error, path + ".status",
                       "Expected a completed shell item");
      if (type == "local_shell_call") {
        if (results.size() > automatic_returns) {
          status = flush();
          if (!status) return status;
        }
        const auto id = item.GetString("call_id");
        if (id.size() > 256 || !call_ids.insert(id).second ||
            !local_shell.Register(item))
          return Invalid(error, path + ".call_id",
                         "Invalid local shell call ID");
        if (assistant_path.empty()) assistant_path = path;
        add_call(Object(
            {{"id", String(id)},
             {"type", String("function")},
             {"function", Object({{"name", String(kLocalShellToolName)},
                                  {"arguments", String(OutputJson(*item.Find(
                                                    "action")))}})}}));
      } else {
        const auto id = local_shell.Target(item);
        if (id.empty() || !returned.insert(id).second)
          return Invalid(error,
                         path + (item.Has("call_id") ? ".call_id" : ".id"),
                         "Orphan, ambiguous or duplicate local shell result");
        results.emplace_back(Object({{"role", String("tool")},
                                     {"tool_call_id", String(id)},
                                     {"content", *item.Find("output")}}),
                             path);
      }
    } else if (type == "function_call" || type == "custom_tool_call") {
      if (results.size() > automatic_returns) {
        // A result followed by a new call starts another assistant step.
        // flush() verifies every synchronous call in the prior group.
        status = flush();
        if (!status) return status;
      }
      const bool custom = type == "custom_tool_call";
      status = InputFields(item,
                           {"id", "type", "call_id", "name", "arguments",
                            "input", "status", "async", "caller", "namespace"},
                           &error->param, path);
      if (!status) return status;
      status = DirectCaller(item, path, error);
      if (!status) return status;
      if (Nonnull(item, "namespace") &&
          !ValidInputName(item.GetString("namespace")))
        return Invalid(error, path + ".namespace", "invalid tool namespace");
      if (const auto* async = item.Find("async")) {
        if (!async->IsBool())
          return Invalid(error, path + ".async", "async must be boolean");
      }
      const auto id = item.GetString("call_id");
      if (id.empty() || id.size() > 256 || !call_ids.insert(id).second)
        return Invalid(error, path + ".call_id",
                       "invalid or duplicate call ID");
      if (item.GetBool("async")) {
        async_ids.insert(id);
        plan.async_tool_call_ids.push_back(id);
      }
      if (!ValidInputName(item.GetString("name")))
        return Invalid(error, path + ".name", "invalid tool name");
      status = TextField(item, custom ? "input" : "arguments", path, error);
      if (!status) return status;
      if (item.Has(custom ? "arguments" : "input"))
        return Invalid(error, path, "tool payload does not match its type");
      const auto name = item.GetString("name");
      const auto space = item.GetString("namespace");
      const auto model_name =
          ResponsesToolModelName(space, name, custom ? "custom" : "function");
      if (dynamic && !custom)
        plan.tool_call_formats.push_back({id, call_formats[model_name]});
      names.emplace(id, std::make_pair(name, space));
      const char* field = custom ? "input" : "arguments";
      const auto& raw = *item.Find(field);
      if (!custom) {
        if (raw.str.size() > kSchemaJsonLimits.max_string_bytes)
          return Invalid(error, path + ".arguments",
                         "argument text exceeds the request budget");
        if (item.GetBool("async")) async_function_inputs.push_back(i);
      }
      Json payload = Object({{"name", String(model_name)}, {field, raw}});
      if (assistant_path.empty()) assistant_path = path;
      add_call(Object({{"id", String(id)},
                       {"type", String(custom ? "custom" : "function")},
                       {custom ? "custom" : "function", std::move(payload)}}));
      expected.emplace(id, custom);
    } else if (type == "function_call_output" ||
               type == "custom_tool_call_output") {
      status = InputFields(item,
                           {"id", "type", "call_id", "output", "status", "name",
                            "namespace", "caller"},
                           &error->param, path);
      if (!status) return status;
      status = DirectCaller(item, path, error);
      if (!status) return status;
      const auto id = item.GetString("call_id");
      const auto match = expected.find(id);
      if (match == expected.end() || !returned.insert(id).second ||
          match->second != (type == "custom_tool_call_output"))
        return Invalid(error, path + ".call_id",
                       "orphan, duplicate or mismatched output");
      if (const auto* name = item.Find("name"); name && !name->IsNull()) {
        if (!name->IsString() || name->str != names.at(id).first)
          return Invalid(error, path + ".name", "tool output name mismatch");
      }
      if (const auto* space = item.Find("namespace"); space && !space->IsNull())
        if (!space->IsString() || space->str != names.at(id).second)
          return Invalid(error, path + ".namespace",
                         "tool output namespace mismatch");
      const auto* value = item.Find("output");
      if (!value)
        return Invalid(error, path + ".output", "tool output required");
      Json content;
      status = Parts(*value, "tool", path + ".output", &content, error,
                     preparing_files, prepared_file_media);
      if (!status) return status;
      results.emplace_back(Object({{"role", String("tool")},
                                   {"tool_call_id", String(id)},
                                   {"content", std::move(content)}}),
                           path);
    } else {
      return Unresolved(error, path);
    }
  }
  auto status = flush();
  if (!status) return status;
  // Completed calls are historical model output, including text rejected by
  // the client. Only still-pending async functions need executable arguments.
  for (const auto index : async_function_inputs) {
    const auto& item = plan.items.array[index];
    if (returned.contains(item.GetString("call_id"))) continue;
    Json arguments;
    if (!io::ParseJson(item.Find("arguments")->str, &arguments, true,
                       kSchemaJsonLimits) ||
        !arguments.IsObject())
      return Invalid(error, "input[" + std::to_string(index) + "].arguments",
                     "pending function call requires JSON object text");
  }
  if (!allow_empty && plan.messages.array.empty())
    return Invalid(error, "input", "input or instructions required");
  *result = std::move(plan);
  return {};
}

namespace {
// The model can see several parts for a single submitted file. A field
// inside a generated frame or page has no counterpart on the public file.
void ProjectFilePart(const ResponsesInputOrigin& origin, std::string* suffix) {
  if (origin.files.empty()) return;
  const std::string_view field =
      origin.kind == ResponsesInputOrigin::Kind::kToolOutput ? ".output["
                                                             : ".content[";
  if (!suffix->starts_with(field)) return;
  const auto end = suffix->find(']', field.size());
  if (end == suffix->npos) return;
  size_t part = 0;
  const auto parsed = std::from_chars(suffix->data() + field.size(),
                                      suffix->data() + end, part);
  if (parsed.ec != std::errc{} || parsed.ptr != suffix->data() + end) return;
  size_t extra = 0;
  for (const auto& file : origin.files) {
    if (part < file.first) break;
    if (part - file.first < file.count) {
      *suffix = std::string(field) + std::to_string(file.first - extra) + "]";
      return;
    }
    extra += file.count - 1;
  }
  if (extra)
    suffix->replace(field.size(), end - field.size(),
                    std::to_string(part - extra));
}
}  // namespace

void ProjectResponsesInputParam(std::span<const ResponsesInputOrigin> origins,
                                std::string* param) {
  constexpr std::string_view prefix = "input[";
  if (origins.empty() || !param->starts_with(prefix)) return;
  const auto end = param->find(']', prefix.size());
  if (end == param->npos) return;
  size_t index = 0;
  const auto parsed = std::from_chars(param->data() + prefix.size(),
                                      param->data() + end, index);
  if (parsed.ec != std::errc{} || parsed.ptr != param->data() + end ||
      index >= origins.size())
    return;
  const auto& origin = origins[index];
  using Kind = ResponsesInputOrigin::Kind;
  switch (origin.kind) {
    case Kind::kUnmapped:
      return;
    case Kind::kInput:
      *param = "input";
      return;
    case Kind::kPrompt:
      *param = "prompt";
      return;
    case Kind::kConversation:
      *param = "conversation";
      return;
    case Kind::kPrevious:
      *param = "previous_response_id";
      return;
    case Kind::kToolCall:
    case Kind::kToolOutput:
    case Kind::kComputerOutput:
    case Kind::kProgramOutput:
    case Kind::kMessage:
    case Kind::kReference:
      break;
  }
  auto path = "input[" + std::to_string(origin.index) + "]";
  if (origin.kind != Kind::kReference) {
    auto suffix = param->substr(end + 1);
    if (origin.kind == Kind::kComputerOutput &&
        (suffix == ".content" || suffix.starts_with(".content[")))
      suffix = ".output";
    // A program publishes one encoded result string, including for media.
    if (origin.kind == Kind::kProgramOutput &&
        (suffix == ".content" || suffix.starts_with(".content[") ||
         suffix.starts_with(".result[")))
      suffix = ".result";
    if (origin.kind == Kind::kToolOutput &&
        (suffix == ".content" || suffix.starts_with(".content[")))
      suffix.replace(0, 8, ".output");
    ProjectFilePart(origin, &suffix);
    path += suffix;
  }
  *param = std::move(path);
}

void ResponsesInputErrorParam(const ResponsesInputPlan& plan,
                              std::string* param) {
  if (*param == "messages") {
    *param = "input";
    return;
  }
  if (*param == "max_completion_tokens") {
    *param = "max_output_tokens";
    return;
  }
  constexpr std::string_view prefix = "messages[";
  if (!param->starts_with(prefix)) return;
  const auto end = param->find(']', prefix.size());
  if (end == param->npos) return;
  size_t index = 0;
  const auto parsed = std::from_chars(param->data() + prefix.size(),
                                      param->data() + end, index);
  if (parsed.ec != std::errc{} || parsed.ptr != param->data() + end) return;
  if (plan.prepended_guidance) {
    if (index == 0) {
      *param = "input";
      return;
    }
    --index;
  }
  if (index >= plan.message_paths.size()) return;
  const auto& path = plan.message_paths[index];
  auto suffix = param->substr(end + 1);
  constexpr std::string_view content = ".content[";
  if (suffix.starts_with(content)) {
    const auto phase = std::ranges::find(
        plan.phase_origins, index,
        &ResponsesInputPlan::PhaseOrigin::message_index);
    const auto close = suffix.find(']', content.size());
    if (phase != plan.phase_origins.end() && close != suffix.npos) {
      size_t part = 0;
      const auto part_index = std::from_chars(
          suffix.data() + content.size(), suffix.data() + close, part);
      if (part_index.ec == std::errc{} &&
          part_index.ptr == suffix.data() + close) {
        if (part == 0)
          suffix = ".phase";
        else if (phase->scalar_content)
          suffix = ".content";
        else
          suffix.replace(content.size(), close - content.size(),
                         std::to_string(part - 1));
      }
    }
  }
  *param = path == "instructions" || path == "input" ? path : path + suffix;
  ProjectResponsesInputParam(plan.public_origins, param);
}

Status NormalizeResponsesCallableTools(const io::Json& request, io::Json* tools,
                                       io::Json* choice, ChatPlanError* error,
                                       io::Json* effective_tools,
                                       bool definitions_only) {
  *tools = Array();
  *choice = String("auto");
  *error = {};
  if (effective_tools) *effective_tools = Array();
  std::vector<ResponsesToolIdentity> identities;
  auto identity_status =
      PlanResponsesToolIdentities(request, &identities, error);
  if (!identity_status) return identity_status;
  struct Entry {
    const Json* definition;
    size_t outer;
    size_t child;
    std::string path, name_space, description;
  };
  std::vector<Entry> entries;
  bool python_enabled = false;
  bool program_enabled = false;
  std::string program_path;
  std::vector<std::string> model_paths;
  std::unordered_set<std::string> program_only;
  constexpr size_t top_level = 128;
  std::vector<ResponsesFileSearchBinding> native;
  auto binding_status =
      PlanResponsesFileSearchBindings(request, &native, error);
  if (!binding_status) return binding_status;
  std::vector<ResponsesWebBinding> web;
  binding_status = PlanResponsesWebBindings(request, &web, error);
  if (!binding_status) return binding_status;
  std::vector<ResponsesMcpBinding> mcp;
  binding_status =
      PlanResponsesMcpRequestBindings(request, &mcp, error, definitions_only);
  if (!binding_status) return binding_status;
  if (const auto* definitions = request.Find("tools")) {
    if (!definitions->IsArray() || definitions->array.size() > 128)
      return Invalid(error, "tools", "tools must be an array up to 128 items");
    if (effective_tools) *effective_tools = *definitions;
    for (size_t i = 0; i < definitions->array.size(); ++i) {
      const auto& definition = definitions->array[i];
      const auto at = "tools[" + std::to_string(i) + ']';
      if (definition.GetString("type") == "namespace") {
        const auto& children = definition.GetArray("tools")->array;
        for (size_t j = 0; j < children.size(); ++j)
          entries.push_back({&children[j], i, j,
                             at + ".tools[" + std::to_string(j) + ']',
                             definition.GetString("name"),
                             definition.GetString("description")});
      } else {
        entries.push_back({&definition, i, top_level, at, "", ""});
      }
    }
    for (const auto& entry : entries) {
      const auto& definition = *entry.definition;
      const auto& at = entry.path;
      if (!definition.IsObject())
        return Invalid(error, at, "tool definition must be an object");
      const auto* kind = definition.Find("type");
      if (!kind || !kind->IsString() || kind->str.empty())
        return Invalid(error, at + ".type",
                       "tool type must be a nonempty string");
      const auto type = definition.GetString("type");
      if (type == "mcp") {
        ResponsesMcpDefinition checked;
        auto status =
            PlanResponsesMcpDefinition(definition, &checked, error, at);
        if (!status) return status;
        if (effective_tools)
          effective_tools->array[entry.outer] = checked.declaration;
        for (const auto& binding : mcp) {
          if (binding.server_label != definition.GetString("server_label"))
            continue;
          auto body = Object();
          for (const auto* key : {"description", "parameters", "strict"})
            Set(&body, key, *binding.function.Find(key));
          Set(&body, "name", String(binding.model_name));
          tools->array.push_back(Object(
              {{"type", String("function")}, {"function", std::move(body)}}));
          model_paths.push_back(at);
          if (!binding.direct) program_only.insert(binding.model_name);
        }
        continue;
      }
      if (type == "code_interpreter") {
        if (python_enabled)
          return Invalid(error, at, "Duplicate code interpreter");
        auto valid = ValidatePythonTool(definition, error, at);
        if (!valid) return valid;
        python_enabled = true;
        tools->array.push_back(PythonToolFunction());
        if (!ResponsesToolAllows(definition, "direct"))
          program_only.insert(kPythonToolName);
        model_paths.push_back(at);
        continue;
      }
      if (type == "apply_patch" || type == "shell") {
        auto body = type == "shell" ? ResponsesShellFunction(definition)
                                    : ResponsesPatchFunction();
        tools->array.push_back(Object(
            {{"type", String("function")}, {"function", std::move(body)}}));
        model_paths.push_back(at);
        if (!ResponsesToolAllows(definition, "direct"))
          program_only.insert(type == "shell" ? kShellToolName
                                              : kApplyPatchToolName);
        continue;
      }
      if (IsComputerTool(type)) {
        tools->array.push_back(Object({{"type", String("function")},
                                       {"function", ComputerFunction(definition)}}));
        model_paths.push_back(at);
        continue;
      }
      if (type == "local_shell") {
        const auto text = Object({{"type", String("string")}});
        auto properties =
            Object({{"command", Object({{"type", String("array")},
                                        {"minItems", Number(1)},
                                        {"items", text}})},
                    {"env", Object({{"type", String("object")},
                                    {"additionalProperties", text}})},
                    {"timeout_ms", Object({{"type", String("integer")}})},
                    {"user", text},
                    {"working_directory", text}});
        auto parameters = Object({{"type", String("object")},
                                  {"properties", std::move(properties)},
                                  {"required", Array({String("command")})},
                                  {"additionalProperties", Boolean(false)}});
        auto function = Object(
            {{"name", String(kLocalShellToolName)},
             {"description",
              String("Request a command in the client's local environment. "
                     "Pass its argv as command and wait for the client's "
                     "output.")},
             {"parameters", std::move(parameters)},
             {"strict", Boolean(false)}});
        tools->array.push_back(Object(
            {{"type", String("function")}, {"function", std::move(function)}}));
        model_paths.push_back(at);
        continue;
      }
      if (type == "programmatic_tool_calling") {
        auto status = InputFields(definition, {"type"}, &error->param, at);
        if (!status) return status;
        if (program_enabled)
          return Invalid(error, at, "Duplicate program tool");
        program_enabled = true;
        program_path = at;
        continue;
      }
      if (IsWebSearchType(type)) {
        const auto found = std::find_if(web.begin(), web.end(), [&](const auto& binding) {
          return binding.tool_index == entry.outer;
        });
        if (found == web.end()) return Invalid(error, at, "Missing native web binding");
        tools->array.push_back(NativeWebSearchDefinition(found->model_name));
        model_paths.push_back(at);
        continue;
      }
      if (type == "file_search") {
        const auto found = std::find_if(
            native.begin(), native.end(), [&](const auto& binding) {
              return binding.tool_index == entry.outer;
            });
        if (found == native.end())
          return Invalid(error, at, "Missing native tool binding");
        tools->array.push_back(NativeFileSearchDefinition(found->model_name));
        model_paths.push_back(at);
        continue;
      }
      if (type == "tool_search") {
        ResponsesToolCatalog catalog;
        catalog.search = definition;
        if (!catalog.search.Has("execution"))
          Set(&catalog.search, "execution", String("server"));
        catalog.summaries = Array();
        Json native_search;
        auto status =
            NativeResponsesToolSearchDefinition(catalog, &native_search, error);
        if (!status) return status;
        tools->array.push_back(std::move(native_search));
        model_paths.push_back(at);
        continue;
      }
      if (type != "function" && type != "custom") return Unresolved(error, at);
      auto status =
          type == "function"
              ? InputFields(definition,
                            {"type", "name", "description", "parameters",
                             "strict", "allowed_callers", "async",
                             "defer_loading", "output_schema"},
                            &error->param, at)
              : InputFields(definition,
                            {"type", "name", "description", "format",
                             "allowed_callers", "async", "defer_loading"},
                            &error->param, at);
      if (!status) return status;
      if (const auto* description = definition.Find("description");
          description && !description->IsNull() && !description->IsString())
        return Invalid(error, at + ".description",
                       "tool description must be text or null");
      for (const auto* flag : {"async", "defer_loading"}) {
        const auto* value = definition.Find(flag);
        if (value && !value->IsBool())
          return Invalid(error, at + '.' + flag, "tool flag must be boolean");
      }
      if (const auto* schema = definition.Find("output_schema");
          schema && !schema->IsNull()) {
        if (!schema->IsObject())
          return Invalid(error, at + ".output_schema",
                         "output_schema requires an object");
        OutputSchemaGraph graph;
        status =
            graph.Init(*schema, false, &error->param, at + ".output_schema",
                       OutputSchemaPurpose::kToolResult);
        if (!status) {
          error->code =
              status.message().starts_with("schema_resource_exhausted:")
                  ? "tool_result_validation_capacity"
                  : "invalid_tool_output_schema";
          error->http_status =
              error->code == "tool_result_validation_capacity" ? 503 : 400;
          return status;
        }
      }
      status = ValidateResponsesAllowedCallers(definition, error, at);
      if (!status) return status;
      Json body = Object();
      for (const char* key :
           {"name", "description", "parameters", "strict", "format"})
        if (const auto* value = definition.Find(key); value && !value->IsNull())
          Set(&body, key, *value);
      if (type == "custom") {
        if (const auto* format = body.Find("format")) {
          const bool grammar = format->GetString("type") == "grammar";
          status = grammar
                       ? InputFields(*format, {"type", "syntax", "definition"},
                                     &error->param, at + ".format")
                       : InputFields(*format, {"type"}, &error->param,
                                     at + ".format");
          if (!status) return status;
          if (grammar) {
            // Responses uses a flat format; Chat's internal custom format
            // nests the same syntax/definition under grammar.
            auto converted = Object();
            for (const auto* key : {"syntax", "definition"})
              if (const auto* value = format->Find(key))
                Set(&converted, key, *value);
            Set(&body, "format",
                Object({{"type", String("grammar")},
                        {"grammar", std::move(converted)}}));
          }
        }
      }
      if (type == "function") {
        if (!body.Has("parameters"))
          Set(&body, "parameters",
              Object({{"type", String("object")},
                      {"properties", Object()},
                      {"additionalProperties", Boolean(false)}}));
        if (!body.Has("strict")) {
          auto normalized = *body.Find("parameters");
          bool strict = StrictDefaults(&normalized);
          if (strict) {
            status = ValidateOutputSchema(normalized, true);
            if (!status &&
                status.message().starts_with("schema_resource_exhausted:")) {
              *error = {"constraint_resource_exhausted", at + ".parameters",
                        503};
              return status;
            }
            strict = status.ok();
          }
          Set(&body, "strict", Boolean(strict));
          if (strict) Set(&body, "parameters", std::move(normalized));
        }
        if (body.GetBool("strict")) {
          status = ValidateOutputSchema(*body.Find("parameters"), true, false,
                                        &error->param, at + ".parameters");
          if (!status) return status;
        }
      }
      if (effective_tools) {
        Json effective = definition;
        for (const char* key : {"parameters", "strict"})
          if (const auto* value = body.Find(key)) Set(&effective, key, *value);
        auto* target = &effective_tools->array[entry.outer];
        if (entry.child != top_level)
          target = &Field(*target, "tools").array[entry.child];
        *target = std::move(effective);
      }
      const auto model_name = ResponsesToolModelName(
          entry.name_space, definition.GetString("name"), type);
      if (!ResponsesToolAllows(definition, "direct"))
        program_only.insert(model_name);
      Set(&body, "name", String(model_name));
      if (model_name != definition.GetString("name")) {
        const auto label = Object({{"namespace", String(entry.name_space)},
                                   {"name", *definition.Find("name")}});
        Set(&body, "description",
            String("Tool identity: " + OutputJson(label) + "\n" +
                   entry.description + "\n" + body.GetString("description")));
      }
      tools->array.push_back(
          Object({{"type", String(type)}, {type, std::move(body)}}));
      model_paths.push_back(at);
    }
  }
  if (program_enabled) {
    tools->array.push_back(NativeResponsesProgramDefinition(
        effective_tools ? *effective_tools : *request.Find("tools"),
        request.GetBool("parallel_tool_calls", true), &mcp));
    model_paths.push_back(program_path);
  }
  if (const auto* original = request.Find("tool_choice")) {
    Json selected, native_choice, mcp_choice, web_choice, mapped;
    // Client selectors are mapped before builtin expansion. A builtin's
    // private model name must never be reinterpreted as a child's bare name.
    std::unordered_set<std::string_view> searches;
    for (const auto& binding : web) searches.insert(binding.model_name);
    for (const auto& binding : native) searches.insert(binding.model_name);
    auto status =
        MapNamespaceChoice(*original, identities, searches, &selected, error);
    if (status)
      status = MapResponsesProgramChoice(selected, program_enabled,
                                         &native_choice, error, python_enabled);
    if (status)
      status = MapResponsesMcpChoice(
          native_choice, mcp, &mcp_choice, error,
          definitions_only ? request.GetArray("tools") : nullptr);
    if (status)
      status = MapResponsesWebChoice(mcp_choice, web, &web_choice, error);
    if (status)
      status = MapResponsesFileSearchChoice(web_choice, native, &mapped, error);
    if (status)
      status = ToolSelection(mapped, choice, "tool_choice", {}, error);
    if (!status) return status;
  }
  if (tools->array.size() > 128) {
    *error = {"tool_resource_exhausted", "tools", 503};
    return Status::Fail("Expanded callable tools exceed request capacity");
  }
  auto status =
      ValidateToolDefinitions(Object({{"tools", *tools}}), &error->param);
  if (!status) {
    const auto end = error->param.find(']');
    size_t index = 0;
    if (error->param.starts_with("tools[") && end != std::string::npos) {
      const auto parsed = std::from_chars(error->param.data() + 6,
                                          error->param.data() + end, index);
      if (parsed.ec == std::errc() && index < model_paths.size()) {
        auto suffix = error->param.substr(end + 1);
        const bool custom = suffix.starts_with(".custom");
        for (const auto* part : {".function", ".custom"})
          if (suffix.starts_with(part)) {
            suffix.erase(0, std::char_traits<char>::length(part));
            break;
          }
        if (custom && suffix.starts_with(".format.grammar"))
          suffix.erase(std::string_view(".format").size(),
                       std::string_view(".grammar").size());
        error->param = model_paths[index] + suffix;
      }
    }
  }
  if (!status) return status;
  const auto prohibited = [&](const Json& tool) {
    const auto* value = tool.Find(tool.GetString("type"));
    return value && program_only.contains(value->GetString("name"));
  };
  if (prohibited(*choice))
    return Invalid(error, "tool_choice",
                   "Selected tool requires a program caller");
  if (const auto* selected = choice->Find("allowed_tools"))
    if (const auto* items = selected->GetArray("tools"))
      for (const auto& item : items->array)
        if (prohibited(item))
          return Invalid(error, "tool_choice.tools",
                         "Selected tool requires a program caller");
  // Validate every declaration before removing the direct route. Program-only
  // schemas and custom formats must not escape validation by being hidden.
  std::erase_if(tools->array, prohibited);
  return {};
}

Status NormalizeResponsesTools(const io::Json& request, io::Json* tools,
                               io::Json* choice, ChatPlanError* error,
                               io::Json* effective_tools,
                               io::Json* header_tools, io::Json* active_tools,
                               ResponsesToolUse use,
                               const ShellNetworkPolicy* deployment) {
  if (header_tools) *header_tools = {};
  const bool definitions_only = use == ResponsesToolUse::kRegistration;
  const auto* definitions = request.Find("tools");
  const auto* input = request.GetArray("input");
  // Check every declaration before storage, including superseded entries.
  // Input counting only renders the public tool and cannot execute it.
  if (use != ResponsesToolUse::kInputCount) {
    auto status = RequireShellRuntime(definitions, "tools", error, deployment);
    if (!status) return status;
    if (input) {
      for (size_t i = 0; i < input->array.size(); ++i) {
        const auto& item = input->array[i];
        const auto type = item.GetString("type");
        if (type != "additional_tools" && type != "tool_search_output")
          continue;
        status = RequireShellRuntime(item.GetArray("tools"),
                                     "input[" + std::to_string(i) + "].tools",
                                     error, deployment);
        if (!status) return status;
      }
    }
  }
  const auto empty = Array();
  if (!HasResponsesToolDiscovery(definitions ? *definitions : empty,
                                 input ? *input : empty)) {
    Json effective;
    auto status = NormalizeResponsesCallableTools(request, tools, choice, error,
                                                  &effective, definitions_only);
    if (effective_tools) *effective_tools = effective;
    if (active_tools) *active_tools = std::move(effective);
    return status;
  }
  ResponsesToolHistory history;
  auto status =
      ResolveResponsesToolHistory(definitions ? *definitions : empty,
                                  input ? *input : empty, &history, error);
  if (!status) return status;
  auto current = request;
  Set(&current, "tools", history.active);
  status = NormalizeActiveResponsesTools(current, history.initial, tools,
                                         choice, error, definitions_only);
  if (!status) return status;
  if (header_tools) {
    auto initial = history.initial.eager;
    if (!history.initial.search.IsNull())
      initial.array.push_back(history.initial.search);
    Json ignored;
    auto initial_request = request;
    Set(&initial_request, "tools", initial);
    std::erase_if(initial_request.object,
                  [](const auto& pair) { return pair.first == "tool_choice"; });
    status = NormalizeActiveResponsesTools(initial_request, history.initial,
                                           header_tools, &ignored, error,
                                           definitions_only);
    if (!status) return status;
  }
  if (effective_tools) *effective_tools = history.initial.definitions;
  if (active_tools) *active_tools = std::move(history.active);
  return {};
}
}  // namespace q4t::server
