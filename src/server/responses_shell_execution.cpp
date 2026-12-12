#include "q4t/server/responses_execution.h"

#include <algorithm>
#include <limits>

#include "object_protocol.h"
#include "q4t/server/containers.h"
#include "q4t/server/http_response.h"
#include "q4t/server/responses_item_shape.h"

namespace q4t::server {
using namespace object_detail;
namespace {
constexpr size_t kMaxShellOutput = 65536;

Status CheckAction(const ResponseToolCall& call, Json* action) {
  auto status = ParseResponsesShellAction(call.arguments, action);
  if (!status) return status;
  const auto& commands = action->GetArray("commands")->array;
  if (commands.empty() || commands.size() > 64 ||
      !std::ranges::all_of(commands, [](const auto& cmd) {
        return cmd.str.size() <= (64 << 10);
      }))
    return Status::Fail("Expected 1 to 64 bounded shell commands");
  for (const auto* key : {"timeout_ms", "max_output_length"}) {
    const auto* limit = action->Find(key);
    if (!limit->IsNull() && (limit->number < 0 || limit->number > INT32_MAX))
      return Status::Fail("Shell action limit outside supported range");
  }
  return {};
}
}  // namespace

Status ResponsesOutput::StartShell(const std::string& container,
                                   const std::string& call_id,
                                   const io::Json& action, size_t* index,
                                   std::string* wire) {
  wire->clear();
  if (!started_ || terminal_ || Items().array.size() > kMaxItems - 2)
    return Status::Fail("Inactive or full shell output");
  auto caller = Object({{"type", String("direct")}});
  auto call =
      Object({{"id", String(detail::NewRequestId("sh_"))},
              {"type", String("shell_call")},
              {"call_id", String(call_id)},
              {"action", action},
              {"environment", Object({{"type", String("container_reference")},
                                      {"container_id", String(container)}})},
              {"caller", caller},
              {"status", String("in_progress")}});
  auto result =
      Object({{"id", String(detail::NewRequestId("sho_"))},
              {"type", String("shell_call_output")},
              {"call_id", String(call_id)},
              {"output", Array()},
              {"max_output_length", *action.Find("max_output_length")},
              {"caller", caller},
              {"status", String("in_progress")}});
  ChatPlanError error;
  for (const auto* item : {&call, &result}) {
    auto ok = ValidateResponsesItemShape(*item, ResponsesItemShape::kOutput,
                                         &error, item->GetString("type"));
    if (ok) ok = ChargeItem(*item);
    if (!ok) return ok;
  }
  const size_t first = Items().array.size();
  Items().array.push_back(std::move(call));
  Items().array.push_back(std::move(result));
  call_indices_.insert(call_indices_.end(), 2,
                       std::numeric_limits<size_t>::max());
  EmitItemAdded(first, wire);
  CloseItem(first, false, wire);
  *index = first + 1;
  EmitItemAdded(*index, wire);
  return {};
}

Status ResponsesOutput::ShellOutput(size_t index, size_t command,
                                    const io::Json& content, bool done,
                                    std::string* wire) {
  wire->clear();
  if (!started_ || terminal_ || index == 0 || index >= Items().array.size() ||
      closed_items_.contains(index) ||
      Items().array[index].GetString("type") != "shell_call_output")
    return Status::Fail("Inactive shell output");
  auto& rows = Field(Items().array[index], "output").array;
  const auto& action = *Items().array[index - 1].Find("action");
  if (command != rows.size() ||
      command >= action.GetArray("commands")->array.size())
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

Status ResponsesOutput::EndShell(size_t index, std::string* wire) {
  wire->clear();
  if (!started_ || terminal_ || index == 0 || index >= Items().array.size() ||
      closed_items_.contains(index) ||
      Items().array[index].GetString("type") != "shell_call_output" ||
      Items().array[index].GetArray("output")->array.size() !=
          Items()
              .array[index - 1]
              .Find("action")
              ->GetArray("commands")
              ->array.size())
    return Status::Fail("Incomplete shell output");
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
    if (slot >= completed_calls || !CheckAction(call, &action))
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
    if (!policy || policy->GetString("type") != "disabled")
      return Error(503, "shell_network_policy_unavailable",
                   "Expected an offline container");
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
    size_t index = 0, command = 0;
    std::string wire;
    ObjectReply transport;
    auto emit = [&](Status status) {
      status = RecordOutput(status, &wire);
      if (!status) {
        transport = Error(500, "shell_output_invalid", status.message());
      } else {
        // Background subscribers read the journal and can cancel on the first
        // byte. Make their visible prefix durable before resuming the worker.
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
    if (!emit(
            output_.StartShell(shell_container_id_, id, action, &index, &wire)))
      return transport;
    ++native_tool_calls_;
    const auto* timeout = action.Find("timeout_ms");
    std::optional<size_t> duration;
    if (!timeout->IsNull()) duration = action.GetInt("timeout_ms");
    const size_t budget = action.GetInt("max_output_length", kMaxShellOutput);
    auto run = ExecuteContainerShell(
        objects_, access_, shell_container_id_, *action.GetArray("commands"),
        kMaxShellOutput,
        [&](const Json& row) {
          return emit(output_.ShellOutput(index, command++, row, true, &wire));
        },
        [&](size_t n, const Json& part) {
          return emit(output_.ShellOutput(index, n, part, false, &wire));
        },
        budget, duration);
    if (!transport.ok()) return transport;
    if (!run.ok()) return run;
    if (!emit(output_.EndShell(index, &wire))) return transport;
  }
  return {};
}
}  // namespace q4t::server
