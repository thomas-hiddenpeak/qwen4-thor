#include "q4t/server/responses_execution.h"

#include <algorithm>
#include <limits>

#include "object_protocol.h"
#include "program_shell.h"
#include "shell_authority.h"
#include "q4t/server/shell_network.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/containers.h"
#include "q4t/server/http_response.h"
#include "q4t/server/responses_item_shape.h"

namespace q4t::server {
using namespace object_detail;
namespace {
constexpr size_t kMaxShellOutput = 65536;

Status CheckAction(const Json& action) {
  const auto& commands = action.GetArray("commands")->array;
  if (commands.empty() || commands.size() > 64 ||
      !std::ranges::all_of(commands, [](const auto& cmd) {
        return cmd.str.size() <= (64 << 10);
      }))
    return Status::Fail("Expected 1 to 64 bounded shell commands");
  for (const auto* key : {"timeout_ms", "max_output_length"}) {
    const auto* limit = action.Find(key);
    if (!limit->IsNull() && (limit->number < 0 || limit->number > INT32_MAX))
      return Status::Fail("Shell action limit outside supported range");
  }
  return {};
}
}  // namespace

Status ResponsesOutput::StartShell(io::Json call, io::Json result,
                                   bool include_call, size_t* index,
                                   std::string* wire) {
  wire->clear();
  if (!started_ || terminal_ ||
      Items().array.size() > kMaxItems - (include_call ? 2 : 1))
    return Status::Fail("Inactive or full shell output");
  Set(&call, "status", String("in_progress"));
  Set(&result, "status", String("in_progress"));
  ChatPlanError error;
  for (const auto* item : {&call, &result}) {
    auto ok = ValidateResponsesItemShape(*item, ResponsesItemShape::kOutput,
                                         &error, item->GetString("type"));
    if (ok && (item != &call || include_call)) ok = ChargeItem(*item);
    if (!ok) return ok;
  }
  if (include_call) {
    const size_t first = Items().array.size();
    Items().array.push_back(std::move(call));
    call_indices_.push_back(std::numeric_limits<size_t>::max());
    EmitItemAdded(first, wire);
    CloseItem(first, false, wire);
  }
  *index = Items().array.size();
  Items().array.push_back(std::move(result));
  call_indices_.push_back(std::numeric_limits<size_t>::max());
  EmitItemAdded(*index, wire);
  return {};
}

Status ResponsesOutput::ShellOutput(size_t index, size_t command, size_t count,
                                    const io::Json& content, bool done,
                                    std::string* wire) {
  wire->clear();
  if (!started_ || terminal_ || index >= Items().array.size() ||
      closed_items_.contains(index) ||
      Items().array[index].GetString("type") != "shell_call_output")
    return Status::Fail("Inactive shell output");
  auto& rows = Field(Items().array[index], "output").array;
  if (command != rows.size() || command >= count)
    return Status::Fail("Invalid shell command index");
  auto ok = Charge(OutputJson(content).size() + 256);
  if (!ok) return ok;
  auto fields = Location(index);
  Set(&fields, "command_index", Number(command));
  if (done) {
    rows.push_back(content);
    Set(&fields, "output", Array({content}));
    Event("response.shell_call_output_content.done", std::move(fields), wire);
  } else {
    Set(&fields, "delta", content);
    Event("response.shell_call_output_content.delta", std::move(fields), wire);
  }
  return {};
}

Status ResponsesOutput::EndShell(size_t index, size_t count, std::string* wire,
                                 const std::string& container,
                                 const io::Json* generated_files) {
  wire->clear();
  if (!started_ || terminal_ || index >= Items().array.size() ||
      closed_items_.contains(index) ||
      Items().array[index].GetString("type") != "shell_call_output" ||
      Items().array[index].GetArray("output")->array.size() != count)
    return Status::Fail("Incomplete shell output");
  auto tracked = TrackContainerFiles(index, container, generated_files);
  if (!tracked) return tracked;
  CloseItem(index, false, wire);
  return {};
}

ObjectReply ResponsesExecution::RunShell(
    size_t completed_calls,
    const std::function<bool(const std::string&)>& publish) {
  if (!begun_ || plan_.finished || commit_unknown_ || !PendingShell())
    return Error(500, "response_state_invalid", "Invalid shell continuation");
  std::vector<std::pair<std::string, Json>> actions;
  const size_t limit =
      std::min<uint64_t>(kMaxNativeToolCalls,
                         envelope_.options.GetInt("max_tool_calls", INT64_MAX));
  if (shell_pending_.size() > limit - std::min(limit, native_tool_calls_))
    return Error(400, "native_tool_limit_exceeded",
                 "Native tool budget exhausted");
  for (const auto& [slot, call] : shell_pending_) {
    Json action;
    if (slot >= completed_calls ||
        !ParseResponsesShellAction(call.arguments, &action) ||
        !CheckAction(action))
      return Error(502, "shell_arguments_invalid",
                   "Invalid generated shell action");
    actions.emplace_back(call.id, std::move(action));
  }
  shell_pending_.clear();
  if (shell_environment_.GetString("type") == "container_reference") {
    shell_container_id_ = shell_environment_.GetString("container_id");
    auto opened = HandleContainers(objects_, access_, "GET",
                                   "/v1/containers/" + shell_container_id_, "");
    if (!opened.ok()) return opened;
    const auto* policy = opened.value.Find("network_policy");
    if (!policy)
      return Error(503, "shell_network_policy_unavailable",
                   "Container network policy unavailable");
    auto allowed =
        CheckShellNetworkPolicy(*policy, cipher_config_.shell_network.get());
    if (!allowed.ok()) return allowed;
  } else if (shell_container_id_.empty()) {
    auto create = Object({{"name", String("responses-shell")}});
    for (const auto* field :
         {"file_ids", "skills", "memory_limit", "network_policy"})
      if (const auto* value = shell_environment_.Find(field);
          value && !value->IsNull())
        Set(&create, field, *value);
    auto opened = HandleContainers(objects_, access_, "POST", "/v1/containers",
                                   OutputJson(create));
    if (!opened.ok()) return opened;
    shell_container_id_ = opened.value.GetString("id");
  }
  for (const auto& [id, action] : actions) {
    auto call =
        Object({{"id", String(detail::NewRequestId("sh_"))},
                {"type", String("shell_call")},
                {"call_id", String(id)},
                {"action", action},
                {"status", String("completed")},
                {"environment",
                 Object({{"type", String("container_reference")},
                         {"container_id", String(shell_container_id_)}})},
                {"caller", Object({{"type", String("direct")}})}});
    auto run = RunShellAction(call, nullptr, nullptr, true, publish);
    if (!run.ok()) return run;
  }
  return {};
}

ObjectReply ResponsesExecution::RunShellAction(
    const Json& call, const ObjectRequest* claim, const Json* replay,
    bool include_call, const std::function<bool(const std::string&)>& publish) {
  const auto& action = *call.Find("action");
  const auto& commands = *action.GetArray("commands");
  const auto count = commands.array.size();
  size_t index = 0, command = 0;
  std::string wire;
  ObjectReply transport;
  auto emit = [&](Status status) {
    status = RecordOutput(status, &wire);
    if (!status) {
      transport = Error(500, "shell_output_invalid", status.message());
    } else {
      if (!moderation_safe_ && plan_.store &&
          envelope_.options.GetBool("background") &&
          checkpoint_bytes_ != event_bytes_)
        transport = Checkpoint();
      if (transport.ok() && publish && !publish(wire))
        transport =
            Error(499, "request_cancelled", "Shell subscription closed");
    }
    return transport.ok();
  };
  auto result = ProgramShellOutput(call, Array());
  if (call.Find("caller")->GetString("type") == "direct")
    Set(&result, "id", String(detail::NewRequestId("sho_")));
  if (!emit(output_.StartShell(call, std::move(result), include_call, &index,
                               &wire)))
    return transport;
  ++native_tool_calls_;
  const auto done = [&](const Json& row) {
    return emit(output_.ShellOutput(index, command++, count, row, true, &wire));
  };
  const auto container = call.Find("environment")->GetString("container_id");
  Json generated;
  if (replay) {
    for (const auto& row : replay->GetArray("output")->array)
      if (!done(row)) return transport;
  } else {
    std::optional<size_t> duration;
    if (!action.Find("timeout_ms")->IsNull())
      duration = action.GetInt("timeout_ms");
    const size_t budget = action.GetInt("max_output_length", kMaxShellOutput);
    auto run = ExecuteContainerShell(
        objects_, access_, container, commands, kMaxShellOutput, done,
        [&](size_t n, const Json& part) {
          return emit(output_.ShellOutput(index, n, count, part, false, &wire));
        },
        budget, duration, claim, cipher_config_.shell_network.get());
    if (!transport.ok()) return transport;
    if (!run.ok()) return run;
    if (!run.value.GetArray("generated_files"))
      return Error(503, "shell_output_invalid", "Missing workspace snapshot");
    generated = std::move(Field(run.value, "generated_files"));
  }
  const auto* files = replay ? replay->GetArray("generated_files") : &generated;
  if (!emit(output_.EndShell(index, count, &wire, container, files)))
    return transport;
  return {};
}

ObjectReply ResponsesExecution::ExecuteProgramShell(
    const ResponsesProgramState& program, const Json& intent, bool include_call,
    const std::function<bool(const std::string&)>& publish) {
  const auto& call = *intent.Find("call");
  const auto source = std::ranges::find_if(
      program.tools.array,
      [](const auto& tool) { return tool.GetString("type") == "shell"; });
  if (source == program.tools.array.end())
    return Error(403, "program_shell_denied", "No sealed shell declaration");
  const auto& definition = *source->Find("definition");
  if (!IsHostedProgramShell(definition) ||
      !ResponsesToolAllows(definition, "programmatic") ||
      !SameProgramShellValue(
          *call.Find("environment"),
          ProgramShellEnvironment(program.program, definition)) ||
      !CheckAction(*call.Find("action")))
    return Error(400, "invalid_program_state", "Invalid hosted shell dispatch");
  const auto limit =
      std::min<uint64_t>(kMaxNativeToolCalls,
                         envelope_.options.GetInt("max_tool_calls", INT64_MAX));
  if (native_tool_calls_ >= limit)
    return Error(400, "native_tool_limit_exceeded",
                 "Program shell tool budget exhausted");
  const auto current = std::ranges::find_if(
      program_tools_.array,
      [](const auto& tool) { return tool.GetString("type") == "shell"; });
  if ((current == program_tools_.array.end() && !ProgramOwner().empty()) ||
      (current != program_tools_.array.end() &&
       (!ResponsesToolAllows(*current, "programmatic") ||
        !SameProgramShellValue(*current, definition))))
    return Error(403, "program_shell_denied",
                 "Current workflow no longer authorizes this shell");
  const auto expires = program.worker_input.GetInt("expires_at");
  ProgramWorkspaceClaim claim;
  auto held = ClaimProgramWorkspace(objects_, access_, intent, expires, &claim);
  if (!held.ok()) return held;
  if (claim.replay.IsObject())
    return RunShellAction(call, nullptr, &claim.replay, include_call, publish);
  ScopeExit release([&] { ReleaseProgramWorkspace(objects_, std::move(claim)); });
  auto env = BoundContainerToolOptions(definition, program.shell_authority);
  auto workspace = OpenProgramShellContainer(
      objects_, access_, env,
      call.Find("environment")->GetString("container_id"), expires);
  if (!workspace.ok()) return workspace;
  auto result =
      RunShellAction(call, &claim.write, nullptr, include_call, publish);
  if (result.ok()) release.Release();
  return result;
}
}  // namespace q4t::server
