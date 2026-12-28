#include "q4t/server/responses_program.h"
#include "q4t/server/responses_python.h"

#include <algorithm>
#include <array>
#include <ctime>
#include <map>
#include <optional>
#include <unordered_map>
#include <unordered_set>

#include "object_protocol.h"
#include "program_shell.h"
#include "program_vm.h"
#include "shell_authority.h"
#include "q4t/server/chat_protocol_identity.h"
#include "q4t/server/file_expansion.h"
#include "q4t/server/file_video.h"
#include "q4t/server/http_response.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/responses_input.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_mcp_binding.h"
#include "q4t/server/responses_mcp_state.h"
#include "q4t/server/tool_result_schema.h"
#include "q4t/server/tool_result_contracts.h"

namespace q4t::server {
namespace {
using namespace object_detail;
constexpr size_t kCodeBytes = 65536;
constexpr size_t kStateBytes = 1024 * 1024;
constexpr size_t kHistoryBytes = 8 * 1024 * 1024;
constexpr size_t kCalls = 64;
constexpr int64_t kLifetime = 30 * 24 * 3600;
struct Plaintext {
  std::string bytes;
  ~Plaintext() { CryptoWipe(&bytes); }
};
ObjectReply Invalid(std::string message, std::string param = "input") {
  auto reply = Error(400, "invalid_program_state", std::move(message));
  reply.value = Object({{"param", String(std::move(param))}});
  return reply;
}
ObjectReply Active(const StateAccess& access) {
  if (access.cancelled && access.cancelled())
    return Error(499, "request_cancelled", "Program request cancelled");
  if (std::chrono::steady_clock::now() >= access.deadline)
    return Error(408, "request_deadline_exceeded", "Program request expired");
  return {};
}
StateCipherBinding Binding(const ChatPlanConfig& config, const Json& item) {
  return {config.model,
          Digest(std::string(identity::kTemplateReference) + ':' +
                 identity::kRenderer),
          "responses.program.v1", item.GetString("id")};
}
Json PlainProgram(Json program) {
  std::erase_if(program.object,
                [](const auto& field) { return field.first == "fingerprint"; });
  return program;
}
bool Same(const Json& a, const Json& b) {
  std::string left, right;
  return InputValueIdentity(a, &left) && InputValueIdentity(b, &right) &&
         left == right;
}
Json Caller(const Json& program) {
  return Object(
      {{"type", String("program")}, {"caller_id", *program.Find("call_id")}});
}

Json ProgramOutput(const Json& program, std::string status,
                   std::string result) {
  auto item = Object({{"type", String("program_output")},
                      {"call_id", *program.Find("call_id")},
                      {"status", String(std::move(status))},
                      {"result", String(std::move(result))}});
  // Sibling responses can return different results to the same program.
  Set(&item, "id",
      String("prog_out_" + Digest(OutputJson(item)).substr(0, 56)));
  return item;
}
std::string InvocationDigest(std::string_view parent, size_t index,
                             std::string_view context) {
  auto input = std::string(parent) + ':' + std::to_string(index);
  if (!context.empty()) {
    input += ':';
    input += context;
  }
  return Digest(input).substr(0, 56);
}

// The VM observes insertion order and the sign of zero. Use exactly the JSON
// that the worker parses, also when replay replaces a file with its contents.
void UpdateContexts(ResponsesProgramState* state, size_t first) {
  const auto& results = state->worker_input.GetArray("results")->array;
  auto& contexts = state->result_contexts;
  contexts.resize(first);
  for (size_t i = first; i < results.size(); ++i) {
    auto identity = Digest(OutputJson(results[i]));
    contexts.push_back(contexts.empty()
                           ? std::move(identity)
                           : Digest(contexts.back() + ':' + identity));
  }
}

void AddResult(ResponsesProgramState* state, size_t index, Json value) {
  Field(state->worker_input, "results")
      .array.push_back(
          Object({{"index", Number(index)}, {"value", std::move(value)}}));
  UpdateContexts(state, state->result_contexts.size());
}

ObjectReply ProgramFileError(ObjectReply error, const std::string& path) {
  // Each local expansion contains a single result. Restore its history
  // index before the caller projects it onto the original request.
  const auto param = error.value.GetString("param");
  constexpr std::string_view prefix = "input[0]";
  if (param.starts_with(prefix)) {
    Set(&error.value, "param", String(path + param.substr(prefix.size())));
  } else if ((error.http_status == 413 || error.http_status == 400) &&
             param.empty()) {
    if (!error.value.IsObject()) error.value = Object();
    Set(&error.value, "param", String(path));
  }
  return error;
}

std::optional<std::string_view> ResultContext(
    const ResponsesProgramState& state, const Json& call) {
  const auto count = call.GetInt("after_results", 0);
  if (count < 0 || static_cast<size_t>(count) > state.result_contexts.size())
    return std::nullopt;
  if (!count) return std::string_view{};
  return state.result_contexts[count - 1];
}
const Json* FindTool(const Json& tools, std::string_view key) {
  for (const auto& tool : tools.array)
    if (tool.GetString("key") == key) return &tool;
  return nullptr;
}
ObjectReply Shape(const Json& item, const std::string& path,
                  bool prepared_file_media = false) {
  auto projected = item;
  const auto type = item.GetString("type");
  if (type == "custom_tool_call" || type == "custom_tool_call_output") {
    // Resolution retains the Item lifecycle; the SDK's public custom input
    // shapes omit these fields. Validate lifecycle before projecting it out.
    if (const auto* status = item.Find("status");
        status && (!status->IsString() ||
                   (status->str != "completed" && status->str != "incomplete" &&
                    status->str != "in_progress")))
      return Invalid("Invalid custom tool lifecycle", path + ".status");
    if (const auto* origin = item.Find("created_by");
        origin && !origin->IsNull() && !origin->IsString())
      return Invalid("Invalid custom tool origin", path + ".created_by");
    std::erase_if(projected.object, [](const auto& field) {
      return field.first == "status" || field.first == "created_by";
    });
  }
  ChatPlanError error;
  auto status = ValidateProgramItemShape(std::move(projected),
                                         prepared_file_media, &error, path);
  return status ? ObjectReply{} : Invalid(status.message(), error.param);
}
Json Child(const Json& program, const Json& tool, const Json& call,
           size_t index, std::string_view context,
           const Json* positions = nullptr) {
  if (tool.GetString("type") == "mcp") {
    auto origin = Object({{"program_id", *program.Find("id")},
                          {"call_id", *program.Find("call_id")},
                          {"index", Number(index)},
                          {"call", call},
                          {"positions", positions ? *positions : Array()}});
    if (!context.empty())
      Set(&origin, "result_context", String(std::string(context)));
    return Object({{"type", String(kResponsesProgramMcpIntent)},
                   {"id", String(ResponsesMcpProgramCallId(
                              program.GetString("call_id"), index, context))},
                   {"origin", std::move(origin)}});
  }
  const auto call_id =
      "call_p_" +
      InvocationDigest(program.GetString("call_id"), index, context);
  if (tool.GetString("type") == "code_interpreter") {
    std::string code;
    if (!ParsePythonCode(call.GetString("arguments"), &code)) return {};
    return Object(
        {{"type", String(kProgramPythonIntent)},
         {"id", String("ci_p_" + InvocationDigest(program.GetString("call_id"),
                                                  index, context))},
         {"program_id", *program.Find("id")},
         {"parent_call_id", *program.Find("call_id")},
         {"index", Number(index)},
         {"invocation", call},
         {"positions", positions ? *positions : Array()},
         {"container_id",
          String(ProgramPythonContainerId(program, *tool.Find("definition")))},
         {"code", String(std::move(code))}});
  }
  if (tool.GetString("type") == "shell") {
    Json action;
    if (!ParseResponsesShellAction(call.GetString("arguments"), &action))
      return {};
    return Object({{"id", String("sh_" + Digest(call_id).substr(0, 56))},
                   {"type", String("shell_call")},
                   {"call_id", String(call_id)},
                   {"status", String("completed")},
                   {"action", std::move(action)},
                   {"environment",
                    ProgramShellEnvironment(program, *tool.Find("definition"))},
                   {"caller", Caller(program)}});
  }
  if (tool.GetString("type") == "apply_patch") {
    Json operation;
    if (!io::ParseJson(call.GetString("arguments"), &operation, true,
                       kSchemaJsonLimits))
      return {};
    return Object({{"id", String("apc_" + Digest(call_id).substr(0, 56))},
                   {"type", String("apply_patch_call")},
                   {"call_id", String(call_id)},
                   {"status", String("completed")},
                   {"operation", std::move(operation)},
                   {"caller", Caller(program)}});
  }
  const bool custom = tool.GetString("type") == "custom";
  auto result =
      Object({{"id", String((custom ? "ctc_" : "fc_") +
                            Digest(call_id).substr(0, 56))},
              {"type", String(custom ? "custom_tool_call" : "function_call")},
              {"call_id", String(call_id)},
              {"name", *tool.Find("name")},
              {custom ? "input" : "arguments", *call.Find("arguments")},
              {"status", String("completed")},
              {"caller", Caller(program)}});
  if (!tool.GetString("namespace").empty())
    Set(&result, "namespace", *tool.Find("namespace"));
  if (tool.Find("definition")->GetBool("async"))
    Set(&result, "async", Boolean(true));
  return result;
}
ObjectReply CallsContract(const ResponsesProgramState& program,
                          const Json& calls, const StateAccess& access) {
  auto checks = Array();
  for (size_t i = 0; i < calls.array.size(); ++i) {
    const auto& call = calls.array[i];
    const auto* tool = FindTool(program.tools, call.GetString("key"));
    if (!tool) return Invalid("Program called a tool outside its authority");
    const auto& definition = *tool->Find("definition");
    const auto param = "program.calls[" + std::to_string(i) + ']';
    if (tool->GetString("type") == "code_interpreter") {
      std::string code;
      if (!ParsePythonCode(call.GetString("arguments"), &code))
        return Invalid("Invalid program Python arguments", param);
    } else if (tool->GetString("type") == "apply_patch" ||
               tool->GetString("type") == "shell") {
      const auto item = Child(program.program, *tool, call, i, {});
      ChatPlanError error;
      if (!ValidateResponsesItemShape(item, ResponsesItemShape::kOutput, &error,
                                      param))
        return Invalid(
            "Invalid program " + tool->GetString("type") + " operation", param);
    } else if (tool->GetString("type") == "function" ||
               tool->GetString("type") == "mcp") {
      Json arguments;
      if (!io::ParseJson(call.GetString("arguments"), &arguments, true,
                         kSchemaJsonLimits) ||
          !arguments.IsObject())
        return Invalid("Program function arguments must be a JSON object",
                       param);
      if (const auto* schema = definition.Find("parameters");
          schema && !schema->IsNull())
        checks.array.push_back(Object({{"schema", *schema},
                                       {"output", *call.Find("arguments")},
                                       {"param", String(param)}}));
    } else {
      checks.array.push_back(Object({{"custom", definition},
                                     {"output", *call.Find("arguments")},
                                     {"param", String(param)}}));
    }
  }
  return ValidateToolResultSchemas(
      checks, {access.scope, access.deadline, access.cancelled});
}
}  // namespace

Status ValidateProgramItemShape(Json projected, bool prepared_file_media,
                                ChatPlanError* error, const std::string& path) {
  const auto type = projected.GetString("type");
  const auto* caller = projected.Find("caller");
  if (prepared_file_media && caller && caller->GetString("type") == "program" &&
      (type == "function_call_output" || type == "custom_tool_call_output") &&
      projected.GetArray("output")) {
    // The public schema covers all other parts. Keep the validated frames
    // intact in the original item for execution and result identity.
    auto& parts = Field(projected, "output").array;
    for (size_t i = 0; i < parts.size(); ++i) {
      if (parts[i].GetString("type") != "input_video_frames") continue;
      Json mapped;
      std::string field;
      auto status = MapPreparedVideoContent(parts[i], &mapped, &field);
      if (!status) {
        *error = {"invalid_request",
                  path + ".output[" + std::to_string(i) + "]", 400};
        return status;
      }
    }
    std::erase_if(parts, [](const auto& part) {
      return part.GetString("type") == "input_video_frames";
    });
  }
  return ValidateResponsesItemShape(projected, ResponsesItemShape::kInput,
                                    error, path);
}

bool ResponsesProgramsEnabled(const Json& declarations) {
  return std::ranges::any_of(declarations.array, [](const Json& tool) {
    return tool.GetString("type") == "programmatic_tool_calling" &&
           tool.GetBool("enabled", true);
  });
}

void InterruptResponsesPrograms(Json* history, std::string_view reason) {
  std::unordered_set<std::string> ended;
  for (const auto& item : history->array)
    if (item.GetString("type") == "program_output")
      ended.insert(item.GetString("call_id"));
  const auto count = history->array.size();
  for (size_t i = 0; i < count; ++i) {
    const auto& item = history->array[i];
    if (item.GetString("type") == "program" && item.Has("call_id") &&
        !ended.contains(item.GetString("call_id"))) {
      auto error = Object({{"error", String(std::string(reason))}});
      history->array.push_back(
          ProgramOutput(item, "incomplete", OutputJson(error)));
    }
  }
}

std::string ResponsesMcpProgramCallId(std::string_view program_call_id,
                                      size_t index,
                                      std::string_view result_context) {
  return "mcp_p_" + InvocationDigest(program_call_id, index, result_context);
}

Status ValidateResponsesAllowedCallers(const Json& definition,
                                       ChatPlanError* error,
                                       const std::string& path) {
  const auto* callers = definition.Find("allowed_callers");
  if (!callers || callers->IsNull()) return {};
  std::unordered_set<std::string> seen;
  if (callers->IsArray() && !callers->array.empty() &&
      callers->array.size() <= 2 &&
      std::all_of(
          callers->array.begin(), callers->array.end(), [&](const auto& value) {
            return value.IsString() &&
                   (value.str == "direct" || value.str == "programmatic") &&
                   seen.insert(value.str).second;
          }))
    return {};
  *error = {"invalid_request", path + ".allowed_callers", 400};
  return Status::Fail("Expected distinct direct/programmatic callers");
}

bool ResponsesToolAllows(const Json& definition, std::string_view caller) {
  ChatPlanError error;
  if ((caller != "direct" && caller != "programmatic") ||
      !ValidateResponsesAllowedCallers(definition, &error, "tool"))
    return false;
  const auto* callers = definition.GetArray("allowed_callers");
  if (!callers) return caller == "direct";
  return std::any_of(callers->array.begin(), callers->array.end(),
                     [&](const auto& value) { return value.str == caller; });
}

ObjectReply CreateResponsesProgram(
    StateCipher& cipher, std::string code, const Json& active_tools,
    const ChatPlanConfig& config, const StateAccess& access, Json* program,
    bool parallel, const std::vector<ResponsesMcpBinding>* mcp,
    std::string_view application_owner, const Json* shell_authority) {
  auto active = Active(access);
  if (!active.ok()) return active;
  if (!program || !active_tools.IsArray() || active_tools.array.size() > 128 ||
      code.size() > kCodeBytes || code.find('\0') != code.npos)
    return Invalid("Invalid program or active catalog", "tools");
  std::vector<ResponsesToolIdentity> identities;
  ChatPlanError error;
  auto status = PlanResponsesToolIdentities(Object({{"tools", active_tools}}),
                                            &identities, &error);
  if (!status) return Invalid(status.message(), error.param);
  auto tools = Array();
  auto private_shell = Object();
  bool enabled = false;
  const auto add = [&](const Json& tool, const std::string& space) -> Status {
    auto checked = ValidateResponsesAllowedCallers(tool, &error, "tools");
    if (!checked) return checked;
    const auto type = tool.GetString("type");
    if ((type == "apply_patch" || type == "shell" ||
         type == "code_interpreter") &&
        ResponsesToolAllows(tool, "programmatic")) {
      const bool python = type == "code_interpreter";
      const bool hosted_shell = IsHostedProgramShell(tool);
      if (python || hosted_shell) {
        const auto* env = tool.Find(python ? "container" : "environment");
        if (python) {
          auto valid = ValidatePythonTool(tool, &error, "tools");
          if (!valid) return valid;
        } else if (env && !env->IsNull()) {
          auto valid =
              ValidateHostedShellEnvironment(*env, &error, "tools.environment");
          if (!valid) return valid;
        }
        const auto* network = env ? env->Find("network_policy") : nullptr;
        if (network && !network->IsNull()) {
          if (const auto* raw = network->GetArray("domain_secrets");
              raw && !raw->array.empty())
            return Status::Fail(
                "Program definitions require public container declarations");
          if (hosted_shell) {
            auto allowed =
                CheckShellNetworkPolicy(*network, config.shell_network.get());
            if (!allowed.ok()) return Status::Fail(allowed.message);
          }
        }
        if (shell_authority) {
          if (const auto* secret =
                  ContainerToolCredentials(tool, *shell_authority)) {
            std::string key;
            if (!InputValueIdentity(tool, &key))
              return Status::Fail("Invalid container authority");
            Set(&private_shell, key, *secret);
          }
        }
      }
      const char* key = python            ? kPythonToolName
                        : type == "shell" ? kShellToolName
                                          : kApplyPatchToolName;
      tools.array.push_back(Object({{"key", String(key)},
                                    {"type", String(type)},
                                    {"name", String(type)},
                                    {"namespace", String("")},
                                    {"definition", tool}}));
    } else if ((tool.GetString("type") == "function" ||
                tool.GetString("type") == "custom") &&
               ResponsesToolAllows(tool, "programmatic"))
      tools.array.push_back(Object(
          {{"key", String(ResponsesToolModelName(space, tool.GetString("name"),
                                                 tool.GetString("type")))},
           {"type", *tool.Find("type")},
           {"name", *tool.Find("name")},
           {"namespace", String(space)},
           {"definition", tool}}));
    return {};
  };
  for (const auto& tool : active_tools.array) {
    if (tool.GetString("type") == "programmatic_tool_calling") enabled = true;
    if (tool.GetString("type") == "namespace") {
      for (const auto& child : tool.GetArray("tools")->array) {
        status = add(child, tool.GetString("name"));
        if (!status) return Invalid(status.message(), error.param);
      }
    } else {
      status = add(tool, "");
      if (!status) return Invalid(status.message(), error.param);
    }
  }
  if (!enabled) return Invalid("Program tool is not enabled", "tools");
  if (mcp)
    for (const auto& binding : *mcp) {
      if (!binding.programmatic) continue;
      const auto declared = std::find_if(
          active_tools.array.begin(), active_tools.array.end(),
          [&](const auto& tool) {
            return tool.GetString("type") == "mcp" &&
                   tool.GetString("server_label") == binding.server_label;
          });
      ResponsesMcpDefinition definition;
      if (declared == active_tools.array.end() ||
          !PlanResponsesMcpDefinition(*declared, &definition, &error) ||
          !ResponsesToolAllows(definition.declaration, "programmatic") ||
          binding.catalog_id.empty())
        return Invalid("MCP program tool has no authorized declaration");
      tools.array.push_back(Object(
          {{"key", String(binding.model_name)},
           {"type", String("mcp")},
           {"name", String(binding.name)},
           {"namespace",
            String(ResponsesMcpProgramNamespace(binding.server_label))},
           {"definition", binding.function},
           {"mcp", Object({{"server_label", String(binding.server_label)},
                           {"catalog_id", String(binding.catalog_id)},
                           {"declaration", definition.declaration}})}}));
    }
  if (tools.array.size() > 128)
    return Error(503, "program_state_capacity",
                 "Program tool capacity exceeded");
  auto item = Object({{"type", String("program")},
                      {"id", String(detail::NewRequestId("prog_"))},
                      {"call_id", String(detail::NewRequestId("call_prog_"))},
                      {"code", String(std::move(code))}});
  std::array<uint8_t, 4> entropy;
  if (CryptoRandom(entropy) != CryptoResult::kOk)
    return Error(503, "state_crypto_unavailable",
                 "Program entropy unavailable");
  uint64_t seed = 0;
  for (const auto byte : entropy) seed = (seed << 8) | byte;
  const auto now = std::time(nullptr);
  Plaintext plaintext;
  // Older executors must reject these continuations before executing a
  // different branch of a program that tests for the file() binding.
  auto payload = Object({{"version", Number(2)},
                         {"result_bound_calls", Boolean(true)},
                         {"program", item},
                         {"tools", std::move(tools)},
                         {"seed", Number(seed)},
                         {"parallel", Boolean(parallel)},
                         {"epoch_ms", Number(now * 1000)},
                         {"expires_at", Number(now + kLifetime)}});
  if (!private_shell.object.empty())
    Set(&payload, "shell_authority", std::move(private_shell));
  if (!application_owner.empty())
    Set(&payload, "application_owner", String(std::string(application_owner)));
  plaintext.bytes = OutputJson(payload);
  if (plaintext.bytes.size() > kStateBytes)
    return Error(503, "program_state_capacity", "Program authority too large");
  std::string sealed;
  auto result =
      cipher.Seal(plaintext.bytes, Binding(config, item), access, &sealed);
  if (result.commit_unknown)
    return Error(503, "state_crypto_commit_unknown",
                 "Key accounting receipt unavailable; no program issued");
  if (!result.ok()) return result;
  Set(&item, "fingerprint", String(std::move(sealed)));
  *program = std::move(item);
  return {};
}

ObjectReply CheckResponsesProgramHistory(const Json& history) {
  if (!history.IsArray() || history.array.size() > 4096 ||
      OutputJson(history).size() > kHistoryBytes)
    return Invalid("Program history exceeds working set");
  return {};
}

ObjectReply OpenResponsesPrograms(
    StateCipher& cipher, const Json& history, const ChatPlanConfig& config,
    const StateAccess& access, std::vector<ResponsesProgramState>* programs,
    ResponsesMcpState* mcp, std::string_view application_owner,
    ObjectStore* objects, const Json* snapshots, bool prepared_file_media,
    FileExpansion* replay) {
  if (!programs) return Invalid("Missing program state");
  auto bound = CheckResponsesProgramHistory(history);
  if (!bound.ok()) return bound;
  std::vector<ResponsesProgramState> states;
  std::unordered_map<std::string, size_t> owners;
  std::unordered_map<std::string, std::pair<size_t, size_t>> calls;
  std::unordered_set<std::string> returned;
  std::unordered_map<std::string, Json> mcp_owned, mcp_public;
  std::unordered_map<std::string, std::vector<int64_t>> positions;
  std::unordered_map<std::string, Json> shell_records, python_records;
  std::vector<size_t> unfinished_python;
  const auto merge_positions =
      [&](const std::string& parent,
          const std::vector<Json>& batch) -> ObjectReply {
    auto& merged = positions[parent];
    if (batch.size() > kCalls) return Invalid("Program batch too large");
    for (size_t j = 0; j < batch.size(); ++j) {
      if (!IsInputInteger(batch[j]) || batch[j].AsInt() < 0 ||
          batch[j].AsInt() > static_cast<int64_t>(j))
        return Invalid("Invalid Program causal position");
      if (j < merged.size() && merged[j] != batch[j].AsInt())
        return Invalid("Program batches changed causal history");
      if (j == merged.size()) merged.push_back(batch[j].AsInt());
    }
    return {};
  };
  // MCP completes its item in place. The flat SDK history therefore cannot
  // tell whether a later client call was emitted before that result arrived.
  // Recover the original VM causal positions from the sealed dispatch batch,
  // never from user metadata or the current number of flattened results.
  for (const auto& item : history.array) {
    const auto type = item.GetString("type");
    const auto* caller = item.Find("caller");
    const auto* env = item.Find("environment");
    if (type == "code_interpreter_call" &&
        item.GetString("id").starts_with("ci_p_")) {
      if (!objects)
        return Invalid("Program Python requires its authority store");
      auto owned = ReadProgramPython(*objects, access, item.GetString("id"));
      if (!owned.ok()) return owned;
      const auto& data = *owned.value.Find("data");
      const auto& intent = *data.Find("intent");
      auto joined = merge_positions(intent.GetString("parent_call_id"),
                                    intent.GetArray("positions")->array);
      if (!joined.ok()) return joined;
      if (!python_records.emplace(item.GetString("id"), data).second)
        return Invalid("Duplicate program Python output");
      continue;
    }
    if (type == "shell_call" && caller &&
        caller->GetString("type") == "program" && env &&
        env->GetString("type") != "local") {
      if (!objects) return Invalid("Hosted shell requires its authority store");
      auto owned =
          ReadProgramShell(*objects, access, item.GetString("call_id"));
      if (!owned.ok()) return owned;
      const auto& data = *owned.value.Find("data");
      const auto& intent = *data.Find("intent");
      auto joined = merge_positions(
          intent.Find("call")->Find("caller")->GetString("caller_id"),
          intent.GetArray("positions")->array);
      if (!joined.ok()) return joined;
      shell_records.emplace(item.GetString("call_id"), data);
      continue;
    }
    if (type != "mcp_call" && type != "mcp_approval_request") continue;
    if (!mcp)
      return Invalid("MCP program history requires its authority store");
    auto owned = mcp->Inspect(item.GetString("id"), access);
    if (owned.http_status == 404 && !item.GetString("id").starts_with("mcp_p_"))
      continue;
    if (!owned.ok()) return owned;
    const auto* origin = owned.value.Find("program_origin");
    if (!origin) continue;
    auto authenticated = mcp->Authenticate(item, access);
    if (!authenticated.ok()) return authenticated;
    if (owned.value.GetString("caller") != "programmatic" ||
        !origin->GetArray("positions"))
      return Invalid("Invalid sealed MCP program origin");
    auto joined = merge_positions(origin->GetString("call_id"),
                                  origin->GetArray("positions")->array);
    if (!joined.ok()) return joined;
    mcp_owned.insert_or_assign(item.GetString("id"), std::move(owned.value));
    mcp_public.insert_or_assign(item.GetString("id"),
                                std::move(authenticated.value));
  }
  auto checks = Array();
  size_t decoded_bytes = 0;
  size_t rendered_bytes = 0;
  // For each program, associate an unprepared result ordinal with its
  // original item. Never acquire the current response or an unrelated file
  // just to verify an earlier child. A sibling may predate this result.
  std::unordered_map<size_t, std::map<size_t, size_t>> deferred;
  const auto prepare_results = [&](size_t owner,
                                   const Json& call) -> ObjectReply {
    auto found = deferred.find(owner);
    if (found == deferred.end() || found->second.empty()) return {};
    auto& state = states[owner];
    const auto count = call.GetInt("after_results", 0);
    if (count <= 0 || static_cast<size_t>(count) > state.result_contexts.size())
      return {};
    auto& missing = found->second;
    auto& results = Field(state.worker_input, "results").array;
    const auto first = missing.begin()->first;
    if (first >= static_cast<size_t>(count)) return {};
    while (!missing.empty() &&
           missing.begin()->first < static_cast<size_t>(count)) {
      const auto [ordinal, input] = *missing.begin();
      const auto path = "input[" + std::to_string(input) + ']';
      auto& value = Field(results[ordinal], "value");
      auto reply = replay->StageProgramResult(
          history.array[input],
          {access.scope, access.deadline, access.cancelled}, &value);
      if (!reply.ok()) return ProgramFileError(std::move(reply), path);
      const auto bytes = OutputJson(value).size();
      if (bytes > kHistoryBytes - rendered_bytes)
        return Invalid("Program media exceeds working set", path);
      rendered_bytes += bytes;
      missing.erase(missing.begin());
    }
    UpdateContexts(&state, first);
    return {};
  };
  for (size_t i = 0; i < history.array.size(); ++i) {
    auto active = Active(access);
    if (!active.ok()) return active;
    const auto& item = history.array[i];
    const auto type = item.GetString("type");
    const auto path = "input[" + std::to_string(i) + ']';
    if (type == "program") {
      auto shape = Shape(item, path);
      if (!shape.ok()) return shape;
      if (states.size() >= kCalls || !ValidId(item.GetString("call_id")) ||
          item.GetString("code").size() > kCodeBytes ||
          !owners.emplace(item.GetString("call_id"), states.size()).second)
        return Invalid("Invalid or duplicate program identity", path);
      Plaintext plaintext;
      auto opened =
          cipher.Open(item.GetString("fingerprint"), Binding(config, item),
                      access, &plaintext.bytes);
      if (!opened.ok()) return opened;
      if (plaintext.bytes.size() > kStateBytes ||
          plaintext.bytes.size() > kHistoryBytes - decoded_bytes)
        return Error(503, "program_state_capacity", "Program state too large");
      decoded_bytes += plaintext.bytes.size();
      Json payload;
      auto limits = kSchemaJsonLimits;
      limits.max_string_bytes = kStateBytes;
      if (!io::ParseJson(plaintext.bytes, &payload, true, limits) ||
          (payload.GetInt("version") != 1 && payload.GetInt("version") != 2) ||
          !payload.Find("program") ||
          (payload.Has("result_bound_calls") &&
           !payload.GetBool("result_bound_calls")) ||
          !Same(*payload.Find("program"), PlainProgram(item)) ||
          !payload.GetArray("tools") || !payload.Has("seed") ||
          !payload.Has("epoch_ms") || !payload.Has("expires_at"))
        return Invalid("Program differs from authenticated origin", path);
      // Earlier generic Responses fingerprints have no application owner.
      // Managed execution binds the original Agent session or browser thread.
      if (payload.GetString("application_owner") != application_owner)
        return Error(403, "program_scope_mismatch",
                     "Program belongs to another execution context");
      ResponsesProgramState state;
      state.legacy_child_ids = !payload.Has("result_bound_calls");
      state.program = item;
      state.tools = *payload.GetArray("tools");
      if (const auto* authority = payload.Find("shell_authority"))
        state.shell_authority = *authority;
      state.input_index = i;
      state.worker_input =
          Object({{"code", *item.Find("code")},
                  {"tools", state.tools},
                  {"seed", *payload.Find("seed")},
                  {"epoch_ms", *payload.Find("epoch_ms")},
                  {"expires_at", *payload.Find("expires_at")},
                  {"parallel", Boolean(payload.GetBool("parallel", true))},
                  {"inline_files", Boolean(payload.GetInt("version") == 2)},
                  {"calls", Array()},
                  {"results", Array()}});
      states.push_back(std::move(state));
      continue;
    }
    const auto* caller = item.Find("caller");
    const bool program_call = caller && caller->GetString("type") == "program";
    if (type == "code_interpreter_call" &&
        python_records.contains(item.GetString("id"))) {
      const auto& data = python_records.at(item.GetString("id"));
      const auto& intent = *data.Find("intent");
      const auto owner = owners.find(intent.GetString("parent_call_id"));
      if (owner == owners.end()) return Invalid("Orphan program Python", path);
      auto& state = states[owner->second];
      const auto& call = *intent.Find("invocation");
      const auto* tool = FindTool(state.tools, call.GetString("key"));
      auto prepared = prepare_results(owner->second, call);
      if (!prepared.ok()) return prepared;
      const auto context = ResultContext(state, call);
      const auto index = state.calls.size();
      if (!state.terminal.IsNull() || !context || index >= kCalls ||
          intent.GetInt("index", -1) != static_cast<int64_t>(index) || !tool ||
          tool->GetString("type") != "code_interpreter" ||
          !Same(Child(state.program, *tool, call, index, *context,
                      intent.GetArray("positions")),
                intent))
        return Invalid("Python child differs from its sealed program", path);
      const auto status = item.GetString("status");
      auto expected = Object({{"type", String("code_interpreter_call")},
                              {"id", *intent.Find("id")},
                              {"container_id", *intent.Find("container_id")},
                              {"code", *intent.Find("code")},
                              {"status", String(status)}});
      if (status == "in_progress" || status == "interpreting" ||
          status == "incomplete") {
        if (status == "in_progress") Set(&expected, "code", Json{});
        if (item.Has("outputs")) Set(&expected, "outputs", Json{});
        if (!Same(expected, item))
          return Invalid("Python progress differs from its sealed call", path);
        state.calls.push_back(item);
        Field(state.worker_input, "calls").array.push_back(call);
        unfinished_python.push_back(owner->second);
        continue;
      }
      if (data.GetString("state") != "completed")
        return Invalid("Program Python has no committed result", path);
      const auto& result = *data.Find("result");
      Set(&expected, "status",
          String(result.GetBool("error") ? "failed" : "completed"));
      // The public include filter may omit the logs. Always deliver the
      // authenticated value to the VM, including when reopening that view.
      if (const auto* outputs = item.Find("outputs"))
        Set(&expected, "outputs",
            outputs->IsNull()
                ? Json{}
                : Array({Object({{"type", String("logs")},
                                 {"logs", *result.Find("logs")}})}));
      if (!Same(expected, item))
        return Invalid("Program Python output differs from its receipt", path);
      state.calls.push_back(item);
      Field(state.worker_input, "calls").array.push_back(call);
      AddResult(&state, index,
                Object({{"logs", *result.Find("logs")},
                        {"error", *result.Find("error")}}));
      continue;
    }
    if (const auto owned = mcp_owned.find(item.GetString("id"));
        (type == "mcp_call" || type == "mcp_approval_request") &&
        owned != mcp_owned.end()) {
      const auto& payload = owned->second;
      const auto& origin = *payload.Find("program_origin");
      const auto owner = owners.find(origin.GetString("call_id"));
      if (owner == owners.end()) return Invalid("Orphan MCP program child");
      auto& state = states[owner->second];
      const auto index = static_cast<size_t>(origin.GetInt("index", -1));
      const auto* call = origin.Find("call");
      const auto* tool =
          call ? FindTool(state.tools, call->GetString("key")) : nullptr;
      if (call) {
        auto prepared = prepare_results(owner->second, *call);
        if (!prepared.ok()) return prepared;
      }
      const auto context = call ? ResultContext(state, *call) : std::nullopt;
      if (!context) return Invalid("Invalid program result position", path);
      const auto bound = origin.GetString("result_context");
      if (bound != *context && !(bound.empty() && state.legacy_child_ids))
        return Invalid(
            "MCP program child belongs to a different result history", path);
      const auto canonical_id = ResponsesMcpProgramCallId(
          state.program.GetString("call_id"), index, bound);
      if (!tool || tool->GetString("type") != "mcp" || index >= kCalls ||
          origin.GetString("program_id") != state.program.GetString("id") ||
          payload.Find("call")->GetString("id") != canonical_id ||
          payload.GetString("catalog_id") !=
              tool->Find("mcp")->GetString("catalog_id") ||
          call->GetString("arguments") !=
              payload.Find("call")->GetString("arguments") ||
          tool->GetString("name") != payload.Find("call")->GetString("name"))
        return Invalid("MCP child differs from its sealed program", path);
      if (!state.terminal.IsNull()) {
        if (type == "mcp_call" && returned.contains(canonical_id)) continue;
        return Invalid("New MCP child after program ended", path);
      }
      const auto& canonical = mcp_public.at(item.GetString("id"));
      if (index == state.calls.size()) {
        state.calls.push_back(canonical);
        Field(state.worker_input, "calls").array.push_back(*call);
      } else if (index > state.calls.size() ||
                 !Same(*call,
                       state.worker_input.GetArray("calls")->array[index])) {
        return Invalid("MCP child order or invocation changed", path);
      }
      if (type == "mcp_call" && returned.insert(canonical_id).second) {
        Json value;
        const auto* error = canonical.Find("error");
        if (error && !error->IsNull()) {
          const bool native_error =
              error->GetString("type") == "mcp_tool_execution_error" &&
              Parse(canonical.GetString("output"), &value) &&
              value.GetBool("isError");
          if (!native_error)
            value = Object({{"isError", Boolean(true)}, {"error", *error}});
        } else if (!Parse(canonical.GetString("output"), &value)) {
          return Invalid("MCP result is not an authenticated native value");
        }
        AddResult(&state, index, std::move(value));
      }
      continue;
    }
    if (type == "program_output") {
      const auto found = owners.find(item.GetString("call_id"));
      auto shape = Shape(item, path);
      if (!shape.ok()) return shape;
      if (found == owners.end() || !states[found->second].terminal.IsNull())
        return Invalid("Orphan or duplicate program output", path);
      auto& state = states[found->second];
      if (item.GetString("status") == "completed" &&
          state.worker_input.GetArray("results")->array.size() !=
              state.calls.size())
        return Invalid("Program output precedes outstanding tool results",
                       path);
      auto owned = BindProgramWorkspaceAnswer(objects, access, state, item, false);
      if (!owned.ok()) return owned;
      state.terminal = item;
      continue;
    }
    const bool invocation = type == "function_call" ||
                            type == "custom_tool_call" ||
                            type == "apply_patch_call" || type == "shell_call";
    const bool output =
        type == "function_call_output" || type == "custom_tool_call_output" ||
        type == "apply_patch_call_output" || type == "shell_call_output";
    if (!invocation && !output) {
      if (program_call) return Invalid("Invalid program caller item", path);
      continue;
    }
    const auto known = calls.find(item.GetString("call_id"));
    if (!program_call) {
      if (known != calls.end())
        return Invalid("Program child requires its original caller", path);
      continue;
    }
    const auto owner = owners.find(caller->GetString("caller_id"));
    if (owner == owners.end()) return Invalid("Orphan program caller", path);
    auto& state = states[owner->second];
    if (!Same(*caller, Caller(state.program)) || !state.terminal.IsNull())
      return Invalid("Program caller changed or program already ended", path);
    auto shape = Shape(item, path, prepared_file_media);
    if (!shape.ok()) return shape;
    if (invocation) {
      const auto index = state.calls.size();
      const bool patch = type == "apply_patch_call";
      const bool shell = type == "shell_call";
      const auto key =
          shell   ? kShellToolName
          : patch ? kApplyPatchToolName
                  : ResponsesToolModelName(
                        item.GetString("namespace"), item.GetString("name"),
                        type == "function_call" ? "function" : "custom");
      const auto* tool = FindTool(state.tools, key);
      if (!tool || index >= kCalls ||
          item.GetString("status", "completed") != "completed")
        return Invalid("Unauthorized or incomplete program child", path);
      auto canonical = item;
      std::string arguments;
      if (shell) {
        Json action;
        if (!ParseResponsesShellAction(OutputJson(*item.Find("action")),
                                       &action))
          return Invalid("Invalid program shell action", path + ".action");
        arguments = OutputJson(action);
        Set(&canonical, "action", std::move(action));
      } else if (patch) {
        arguments = OutputJson(*item.Find("operation"));
      } else {
        arguments =
            item.GetString(type == "function_call" ? "arguments" : "input");
      }
      if (arguments.size() > detail::kMaxProgramArgumentBytes) {
        const auto field = shell                     ? ".action"
                           : patch                   ? ".operation"
                           : type == "function_call" ? ".arguments"
                                                     : ".input";
        return Invalid("Program child argument exceeds byte limit",
                       path + field);
      }
      auto call = Object(
          {{"key", String(key)},
           {"arguments", String(std::move(arguments))},
           {"after_results",
            Number(state.worker_input.GetArray("results")->array.size())}});
      const auto causal = positions.find(state.program.GetString("call_id"));
      if (causal != positions.end() && index < causal->second.size())
        Set(&call, "after_results", Number(causal->second[index]));
      if (!canonical.Has("status"))
        Set(&canonical, "status", String("completed"));
      std::erase_if(canonical.object, [](const auto& field) {
        return field.first == "created_by" ||
               (field.first == "namespace" && field.second.IsNull()) ||
               (field.first == "async" && field.second.IsBool() &&
                !field.second.boolean);
      });
      if (shell && IsHostedProgramShell(*tool->Find("definition"))) {
        auto record = shell_records.find(item.GetString("call_id"));
        if (record == shell_records.end())
          return Invalid("Missing owned shell call", path);
        const auto& intent = *record->second.Find("intent");
        if (intent.GetString("program_id") != state.program.GetString("id") ||
            !Same(*intent.Find("call"), canonical))
          return Invalid("Shell call differs from its program receipt", path);
      }
      auto prepared = prepare_results(owner->second, call);
      if (!prepared.ok()) return prepared;
      const auto context = ResultContext(state, call);
      if (!context) return Invalid("Invalid program result position", path);
      const bool matches =
          Same(Child(state.program, *tool, call, index, *context), canonical);
      const bool legacy =
          !matches && state.legacy_child_ids && !context->empty() &&
          Same(Child(state.program, *tool, call, index, {}), canonical);
      if ((!matches && !legacy) ||
          !calls
               .emplace(item.GetString("call_id"),
                        std::make_pair(owner->second, index))
               .second)
        return Invalid("Program child identity was changed", path);
      state.calls.push_back(item);
      Field(state.worker_input, "calls").array.push_back(std::move(call));
    } else {
      if (known == calls.end() || known->second.first != owner->second ||
          !returned.insert(item.GetString("call_id")).second)
        return Invalid("Orphan, duplicate or cross-program result", path);
      const auto index = known->second.second;
      const auto& call = state.calls[index];
      const bool custom = call.GetString("type") == "custom_tool_call";
      const bool patch = call.GetString("type") == "apply_patch_call";
      const bool shell = call.GetString("type") == "shell_call";
      const auto status = item.GetString("status", "completed");
      if (type != call.GetString("type") + "_output" ||
          (!patch && status != "completed" &&
           !(shell && status == "incomplete")))
        return Invalid("Program result type or status changed", path);
      for (const auto* field : {"name", "namespace"})
        if (Nonnull(item, field) &&
            item.GetString(field) != call.GetString(field))
          return Invalid("Program result identity changed", path);
      const auto* output_value = item.Find("output");
      if (shell && call.Find("environment")->GetString("type") != "local") {
        const auto& data = shell_records.at(call.GetString("call_id"));
        if (data.GetString("state") != "completed" || status != "completed")
          return Invalid("Hosted shell has no committed result", path);
        auto expected = ProgramShellOutput(call, *data.GetArray("output"));
        auto actual = item;
        // SDK input permits an omitted result ID, status and nullable budget.
        for (const auto* field : {"id", "status", "max_output_length"})
          if (!actual.Has(field)) Set(&actual, field, *expected.Find(field));
        std::erase_if(actual.object,
                      [](const auto& f) { return f.first == "created_by"; });
        if (!Same(expected, actual))
          return Invalid("Shell result differs from the committed output",
                         path);
        AddResult(
            &state, index,
            Object({{"status", String("completed")},
                    {"max_output_length", *expected.Find("max_output_length")},
                    {"output", *expected.Find("output")}}));
        continue;
      }
      if (patch || shell) {
        auto outcome = Object({{"status", String(status)}});
        if (shell && item.Has("max_output_length"))
          Set(&outcome, "max_output_length", *item.Find("max_output_length"));
        if (output_value) Set(&outcome, "output", *output_value);
        AddResult(&state, index, std::move(outcome));
        continue;
      }
      if (!output_value) return Invalid("Missing program result", path);
      const auto* tool = FindTool(
          state.tools,
          state.worker_input.GetArray("calls")->array[index].GetString("key"));
      const auto* schema = tool->Find("definition")->Find("output_schema");
      if (schema && !schema->IsNull() && output_value->IsString())
        checks.array.push_back(Object({{"schema", *schema},
                                       {"output", *output_value},
                                       {"param", String(path + ".output")}}));
      auto value = *output_value;
      // Read frozen content by the original binding. Inline results without
      // a snapshot are deferred until a later call actually needs them.
      const bool media =
          !prepared_file_media && value.IsArray() && HasFileInputs(value);
      if (media && snapshots &&
          std::ranges::any_of(snapshots->array, [&](const auto& binding) {
            return binding.GetString("item_id") == item.GetString("id");
          })) {
        FileExpansion frozen(objects, config.file_inputs
                                          ? *config.file_inputs
                                          : FileExpansionOptions{});
        const auto source = Array({item});
        Json selected;
        auto reply = SelectInputSnapshots(*snapshots, source, &selected);
        if (!reply.ok()) return reply;
        reply =
            frozen.Prepare(source, FileInputProfile::kResponsesStored, selected,
                           {access.scope, access.deadline, access.cancelled},
                           true, {}, "input");
        if (!reply.ok()) return ProgramFileError(std::move(reply), path);
        if (!frozen.PendingSheets()) {
          Json rendered;
          reply = frozen.Render(source, &rendered);
          if (!reply.ok()) return ProgramFileError(std::move(reply), path);
          value = std::move(Field(rendered.array.front(), "output"));
          const auto bytes = OutputJson(value).size();
          if (bytes > kHistoryBytes - rendered_bytes)
            return Invalid("Program media exceeds working set", path);
          rendered_bytes += bytes;
        }
      } else if (media && replay) {
        deferred[owner->second].emplace(state.result_contexts.size(), i);
      }
      if (!custom && output_value->IsString()) {
        Json decoded;
        if (io::ParseJson(output_value->str, &decoded, true, kSchemaJsonLimits))
          value = std::move(decoded);
      }
      AddResult(&state, index, std::move(value));
    }
  }
  // An interrupted turn can be continued, but a progress item is never a
  // worker result or permission to execute that child again.
  for (const auto owner : unfinished_python)
    if (states[owner].terminal.GetString("status") != "incomplete")
      return Error(
          409, "program_python_not_completed",
          "Retrieve the terminal response or retry the sealed program");
  auto validated = ValidateToolResultSchemas(
      checks, {access.scope, access.deadline, access.cancelled});
  if (!validated.ok()) return validated;
  *programs = std::move(states);
  return {};
}

ObjectReply AdvanceResponsesProgram(const ResponsesProgramState& program,
                                    const StateAccess& access, Json* emitted) {
  if (!emitted) return Invalid("Missing program output owner");
  *emitted = Array();
  auto active = Active(access);
  if (!active.ok()) return active;
  if (!program.terminal.IsNull()) return {};
  if (program.worker_input.GetInt("expires_at") <= std::time(nullptr))
    return Invalid("Program continuation has expired", "input.fingerprint");
  auto executed = ExecuteProgramWorker(
      program.worker_input, {access.scope, access.deadline, access.cancelled});
  if (!executed.ok()) return executed;
  const auto& calls = *executed.value.GetArray("calls");
  if (executed.value.GetString("error") == "program_replay_mismatch" ||
      (executed.value.GetString("status") != "incomplete" &&
       calls.array.size() < program.calls.size()))
    return Invalid("Program history does not match its execution");
  auto validated = CallsContract(program, calls, access);
  if (!validated.ok()) {
    if (validated.http_status == 400)
      return Error(502, "program_arguments_invalid", validated.message);
    return validated;
  }
  auto result = Array();
  auto positions = Array();
  for (const auto& call : calls.array)
    positions.array.push_back(*call.Find("after_results"));
  for (size_t i = program.calls.size(); i < calls.array.size(); ++i) {
    const auto* tool = FindTool(program.tools, calls.array[i].GetString("key"));
    const auto context = ResultContext(program, calls.array[i]);
    if (!context) return Invalid("Invalid program result position");
    auto child =
        Child(program.program, *tool, calls.array[i], i, *context, &positions);
    if (tool->GetString("type") == "shell" &&
        IsHostedProgramShell(*tool->Find("definition")))
      child = Object({{"type", String(kProgramShellIntent)},
                      {"program_id", *program.program.Find("id")},
                      {"call", std::move(child)},
                      {"positions", positions}});
    result.array.push_back(std::move(child));
  }
  if (executed.value.GetString("status") != "suspended") {
    std::string output;
    if (executed.value.GetString("status") == "incomplete") {
      output = OutputJson(Object({{"error", *executed.value.Find("error")}}));
    } else {
      auto content = Array();
      for (const auto& value : executed.value.GetArray("output")->array) {
        const auto type = value.GetString("type");
        const auto* data = value.Find("value");
        if (!data || !data->IsString())
          return Error(502, "program_output_invalid", "Invalid program data");
        if (type == "file" && program.worker_input.GetBool("inline_files") &&
            data->str.starts_with("data:")) {
          // Never turn VM strings into tenant file IDs or network fetches.
          // FileExpansion owns validation, decoding and the shared budget.
          content.array.push_back(Object({{"type", String("input_file")},
                                          {"file_data", *data}}));
        } else if (type == "text" || type == "image") {
          const bool image = type == "image";
          content.array.push_back(
              Object({{"type", String(image ? "input_image" : "input_text")},
                      {image ? "image_url" : "text", *data}}));
        } else {
          return Error(502, "program_output_invalid",
                       "Expected text, image or inline file data");
        }
      }
      auto encoded = EncodeResponsesProgramOutput(content, &output);
      if (!encoded)
        return Error(502, "program_output_invalid", encoded.message());
    }
    result.array.push_back(ProgramOutput(program.program,
                                         executed.value.GetString("status"),
                                         std::move(output)));
  }
  *emitted = std::move(result);
  return {};
}

ObjectReply ValidateApplicationProgramCalls(
    const ResponsesProgramState& program, const Json& active_tools,
    const Json& emitted, const StateAccess& access) {
  auto checks = Array();
  for (const auto& call : emitted.array) {
    if (call.GetString("type") != "function_call") continue;
    const auto name = call.GetString("name");
    const auto current =
        std::ranges::find_if(active_tools.array, [&](const Json& tool) {
          return tool.GetString("type") == "function" &&
                 tool.GetString("name") == name &&
                 ResponsesToolAllows(tool, "programmatic");
        });
    if (current == active_tools.array.end())
      return Error(403, "program_tool_denied",
                   "The workflow no longer authorizes this function");
    const auto* schema = current->Find("parameters");
    if (!schema || schema->IsNull()) continue;
    const auto* sealed =
        FindTool(program.tools, ResponsesToolModelName("", name, "function"));
    if (!sealed) return Invalid("Function missing from the program snapshot");
    const auto* original = sealed->Find("definition")->Find("parameters");
    // AdvanceResponsesProgram has already validated the original schema.
    if (!original || !Same(*original, *schema))
      checks.array.push_back(Object({{"schema", *schema},
                                     {"output", *call.Find("arguments")},
                                     {"param", String("arguments")}}));
  }
  auto checked = ValidateToolResultSchemas(
      checks, {access.scope, access.deadline, access.cancelled});
  if (checked.http_status == 400)
    return Error(403, "program_tool_denied",
                 "The arguments exceed the current workflow's function schema");
  return checked;
}

ObjectReply BindResponsesProgramContracts(const ResponsesProgramState& program,
                                          const Json& items, Json* contracts) {
  if (!items.IsArray()) return Invalid("Invalid program child contracts");
  for (const auto& item : items.array) {
    if (!IsResultBoundToolCall(item)) continue;
    if (!item.Find("caller") ||
        !Same(*item.Find("caller"), Caller(program.program)))
      continue;
    const auto key = ResponsesToolModelName(
        item.GetString("namespace"), item.GetString("name"),
        item.GetString("type") == "function_call" ? "function" : "custom");
    const auto* tool = FindTool(program.tools, key);
    if (!tool) return Invalid("Program schema outside sealed authority");
    auto definition = *tool->Find("definition");
    // The snapshot is already loaded at invocation, even when its original
    // declaration carried defer_loading. Do not erase the sealed original.
    Set(&definition, "defer_loading", Boolean(false));
    if (!tool->GetString("namespace").empty())
      definition = Object({{"type", String("namespace")},
                           {"name", *tool->Find("namespace")},
                           {"tools", Array({std::move(definition)})}});
    auto result = BindToolResultContracts(
        Object({{"tools", Array({std::move(definition)})}}), Array({item}),
        contracts, true);
    if (!result.ok()) return result;
  }
  return {};
}
}  // namespace q4t::server
