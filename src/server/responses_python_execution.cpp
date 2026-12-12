#include "q4t/server/responses_execution.h"

#include <algorithm>
#include <limits>

#include "object_protocol.h"
#include "program_shell.h"
#include "shell_authority.h"
#include "q4t/server/containers.h"
#include "q4t/server/http_response.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_python.h"

namespace q4t::server {
using namespace object_detail;

Status ResponsesExecution::AppendWorkspaceCall(const ResponseDelta& delta,
                                               bool* handled,
                                               std::string* wire) {
  *handled = false;
  if (delta.kind != ResponseDelta::Kind::kTool) return {};
  const auto& chunk = delta.call;
  const bool shell = delta.tool_start ? chunk.name == kShellToolName
                                      : shell_pending_.contains(chunk.index);
  if (delta.tool_start &&
      (shell ? shell_environment_.IsNull()
             : (python_container_.IsNull() || chunk.name != kPythonToolName)))
    return {};
  auto& pending = shell ? shell_pending_ : python_pending_;
  auto found = pending.find(chunk.index);
  if (!delta.tool_start && found == pending.end()) return {};
  size_t pending_bytes = chunk.arguments.size();
  for (const auto& entry : pending)
    pending_bytes += entry.second.arguments.size();
  if (pending_bytes > ChatResponseParser::kMaxToolBytes)
    return Status::Fail("Pending interpreter arguments exceed capacity");
  if (delta.tool_start) {
    if (found != pending.end() || chunk.custom || chunk.id.empty() ||
        pending.size() >= kMaxNativeToolCalls ||
        chunk.arguments.size() > ChatResponseParser::kMaxToolBytes)
      return Status::Fail("Invalid Workspace call identity or capacity");
    pending.emplace(chunk.index, chunk);
  } else if (found != pending.end()) {
    auto& call = found->second;
    if (chunk.custom || (!chunk.id.empty() && chunk.id != call.id) ||
        (!chunk.name.empty() && chunk.name != call.name) ||
        chunk.arguments.size() >
            ChatResponseParser::kMaxToolBytes - call.arguments.size())
      return Status::Fail(
          "Workspace call changed identity or exceeded capacity");
    call.arguments += chunk.arguments;
  } else {
    return {};
  }
  *handled = true;
  wire->clear();
  return {};
}

Status ResponsesOutput::StartPython(std::string container,
                                    const std::string& code, size_t* index,
                                    std::string* wire, std::string id) {
  wire->clear();
  if (!started_ || terminal_ ||
      response_.GetString("status") != "in_progress" ||
      Items().array.size() >= kMaxItems)
    return Status::Fail("Inactive interpreter output");
  auto item = Object(
      {{"type", String("code_interpreter_call")},
       {"id", String(id.empty() ? detail::NewRequestId("ci_") : std::move(id))},
       {"status", String("in_progress")},
       {"container_id", String(std::move(container))},
       {"code", io::Json()},
       {"outputs", io::Json()}});
  ChatPlanError error;
  auto valid = ValidateResponsesItemShape(item, ResponsesItemShape::kOutput,
                                          &error, "code_interpreter_call");
  if (valid)
    valid =
        Charge(OutputJson(item).size() + code.size() + 8 * sizeof(io::Json));
  if (!valid) return valid;
  *index = Items().array.size();
  Items().array.push_back(std::move(item));
  call_indices_.push_back(std::numeric_limits<size_t>::max());
  Event("response.output_item.added",
        Object({{"output_index", Number(*index)},
                {"item", Items().array[*index]}}),
        wire);
  Event("response.code_interpreter_call.in_progress", Location(*index), wire);
  auto fields = Location(*index);
  Set(&fields, "delta", String(code));
  Event("response.code_interpreter_call_code.delta", std::move(fields), wire);
  auto& active = Items().array[*index];
  Set(&active, "code", String(code));
  fields = Location(*index);
  Set(&fields, "code", String(code));
  Event("response.code_interpreter_call_code.done", std::move(fields), wire);
  Set(&active, "status", String("interpreting"));
  Event("response.code_interpreter_call.interpreting", Location(*index), wire);
  return {};
}
Status ResponsesOutput::EndPython(size_t index, const std::string& logs,
                                  bool failed, const io::Json* generated,
                                  std::string* wire) {
  wire->clear();
  if (!started_ || terminal_ || index >= Items().array.size() ||
      Items().array[index].GetString("type") != "code_interpreter_call" ||
      Items().array[index].GetString("status") != "interpreting")
    return Status::Fail("Invalid interpreter output transition");
  auto item = Items().array[index];
  Set(&item, "outputs",
      Array({Object({{"type", String("logs")}, {"logs", String(logs)}})}));
  Set(&item, "status", String(failed ? "failed" : "completed"));
  ChatPlanError error;
  auto valid = ValidateResponsesItemShape(item, ResponsesItemShape::kOutput,
                                          &error, "code_interpreter_call");
  if (valid) valid = Charge(logs.size() + 4 * sizeof(io::Json));
  if (!valid) return valid;
  python_files_.clear();
  python_item_ = index;
  if (generated) {
    for (const auto& file : generated->array) {
      if (file.GetString("container_id") != item.GetString("container_id"))
        return Status::Fail(
            "Interpreter file belongs to a different container");
      auto charged = Charge(OutputJson(file).size() + 10 * sizeof(io::Json));
      if (!charged) return charged;
      python_files_.emplace(file.GetString("path"), file);
    }
  }
  Items().array[index] = std::move(item);
  if (!failed)
    Event("response.code_interpreter_call.completed", Location(index), wire);
  CloseItem(index, false, wire);
  return {};
}

Status ResponsesExecution::CitePythonFiles(std::string* wire) {
  if (!begun_ || plan_.finished || commit_unknown_)
    return Status::Fail("Response cannot accept interpreter file citations");
  ResponsesOutput::ContainerFileExport save;
  if (!plan_.assistant_run_id.empty()) {
    save = [&](const std::string& message, const Json& file) {
      auto result = ExportAssistantOutputFile(objects_, access_, message, file);
      return result.ok() ? Status{} : Status::Fail(result.ClientMessage());
    };
  }
  return RecordOutput(output_.CitePythonFiles(save, wire), wire);
}

ObjectReply ResponsesExecution::RunPython(
    size_t completed_calls,
    const std::function<bool(const std::string&)>& publish) {
  if (!begun_ || plan_.finished || commit_unknown_ || !PendingPython())
    return Error(500, "response_state_invalid",
                 "Invalid interpreter continuation");
  std::vector<std::string> programs;
  for (const auto& [index, call] : python_pending_) {
    std::string code;
    if (index >= completed_calls || !ParsePythonCode(call.arguments, &code))
      return Error(502, "code_interpreter_arguments_invalid",
                   "Expected complete Python source");
    programs.push_back(std::move(code));
  }
  python_pending_.clear();
  const size_t limit =
      std::min<uint64_t>(kMaxNativeToolCalls,
                         envelope_.options.GetInt("max_tool_calls", INT64_MAX));
  if (programs.size() > limit - std::min(limit, native_tool_calls_))
    return Error(400, "native_tool_limit_exceeded",
                 "Native tool budget exhausted");
  if (python_container_.IsString())
    python_container_id_ = python_container_.str;
  else if (python_container_id_.empty()) {
    const auto* files = python_container_.GetArray("file_ids");
    const bool configured = (files && !files->array.empty()) ||
                            python_container_.Has("memory_limit") ||
                            python_container_.Has("network_policy");
    if (!configured) {
      for (auto it = generation_history_.array.rbegin();
           it != generation_history_.array.rend(); ++it) {
        if (it->GetString("type") != "code_interpreter_call") continue;
        const auto id = it->GetString("container_id");
        auto previous = HandleContainers(objects_, access_, "GET",
                                         "/v1/containers/" + id, "");
        if (previous.ok() && previous.value.GetString("status") == "running") {
          python_container_id_ = id;
          break;
        }
        if (!previous.ok() && previous.http_status != 404) return previous;
      }
    }
    if (python_container_id_.empty()) {
      auto create = python_container_;
      std::erase_if(create.object,
                    [](const auto& f) { return f.first == "type"; });
      Set(&create, "name", String("code-interpreter"));
      auto opened = HandleContainers(objects_, access_, "POST",
                                     "/v1/containers", OutputJson(create));
      if (!opened.ok()) return opened;
      python_container_id_ = opened.value.GetString("id");
    }
  }
  for (const auto& code : programs) {
    size_t index;
    std::string wire;
    const auto emit = [&](Status status) -> ObjectReply {
      status = RecordOutput(status, &wire, true);
      if (!status)
        return Error(500, "code_interpreter_output_invalid", status.message());
      if (publish && !publish(wire))
        return Error(499, "request_cancelled",
                     "Interpreter subscription closed");
      return {};
    };
    auto ready =
        emit(output_.StartPython(python_container_id_, code, &index, &wire));
    if (!ready.ok()) return ready;
    ++native_tool_calls_;
    auto run =
        ExecuteContainerPython(objects_, access_, python_container_id_, code);
    // Only a committed workspace result contains interpreter output. The
    // response lifecycle closes an unfinished item on cancellation or failure.
    if (!run.ok()) return run;
    auto ended = emit(output_.EndPython(
        index, run.value.GetString("logs"), run.value.GetBool("error"),
        run.value.GetArray("generated_files"), &wire));
    if (!ended.ok()) return ended;
  }
  return {};
}
ObjectReply ResponsesExecution::ExecuteProgramPython(
    const ResponsesProgramState& program, const Json& intent,
    const std::function<bool(const std::string&)>& publish) {
  const auto python = [](const Json& tool) {
    return tool.GetString("type") == "code_interpreter";
  };
  const auto source = std::ranges::find_if(program.tools.array, python);
  if (source == program.tools.array.end())
    return Error(403, "program_python_denied", "No sealed Python declaration");
  const auto& definition = *source->Find("definition");
  const auto current = std::ranges::find_if(program_tools_.array, python);
  if (!ResponsesToolAllows(definition, "programmatic") ||
      (current == program_tools_.array.end() && !ProgramOwner().empty()) ||
      (current != program_tools_.array.end() &&
       (!ResponsesToolAllows(*current, "programmatic") ||
        !SameProgramShellValue(*current, definition))))
    return Error(403, "program_python_denied",
                 "Current workflow does not authorize this Python tool");
  const auto limit =
      std::min<uint64_t>(kMaxNativeToolCalls,
                         envelope_.options.GetInt("max_tool_calls", INT64_MAX));
  if (native_tool_calls_ >= limit)
    return Error(400, "native_tool_limit_exceeded",
                 "Program Python tool budget exhausted");
  const auto container = ProgramPythonContainerId(program.program, definition);
  if (intent.GetString("container_id") != container ||
      intent.GetString("program_id") != program.program.GetString("id"))
    return Error(400, "invalid_program_state",
                 "Python dispatch differs from its sealed container");
  const auto expires = program.worker_input.GetInt("expires_at");
  ProgramWorkspaceClaim claim;
  auto held = ClaimProgramWorkspace(objects_, access_, intent, expires, &claim);
  if (!held.ok()) return held;
  ++native_tool_calls_;
  ScopeExit release(
      [&] { ReleaseProgramWorkspace(objects_, std::move(claim)); });
  auto receipt = std::move(claim.replay);
  if (!receipt.IsObject()) {
    auto environment =
        BoundContainerToolOptions(definition, program.shell_authority);
    if (environment.IsString())
      environment = Object({{"type", String("container_reference")},
                            {"container_id", String(container)}});
    auto workspace = OpenProgramShellContainer(objects_, access_, environment,
                                               container, expires);
    if (!workspace.ok()) return workspace;
  }
  std::string wire;
  const auto publish_phase = [&](Status status) -> ObjectReply {
    status = RecordOutput(status, &wire, true);
    if (!status)
      return Error(503, "response_storage_exhausted", status.message());
    if (publish && !publish(wire))
      return Error(499, "request_cancelled", "Program subscriber disconnected");
    return {};
  };
  size_t index;
  auto started =
      publish_phase(output_.StartPython(container, intent.GetString("code"),
                                        &index, &wire, intent.GetString("id")));
  if (!started.ok()) return started;
  // A running child exposes its identity and code. Files and logs become
  // visible only after the worker commits the workspace and its receipt.
  if (!receipt.IsObject()) {
    auto run = ExecuteContainerPython(objects_, access_, container,
                                      intent.GetString("code"), &claim.write);
    if (!run.ok()) return run;
    receipt = std::move(run.value);
  }
  release.Release();
  auto candidate = output_;
  auto status = candidate.EndPython(index, receipt.GetString("logs"),
                                    receipt.GetBool("error"),
                                    receipt.GetArray("generated_files"), &wire);
  if (!status)
    return Error(503, "response_storage_exhausted", status.message());
  output_ = std::move(candidate);
  return publish_phase({});
}

}  // namespace q4t::server
