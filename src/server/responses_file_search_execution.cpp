#include "q4t/server/responses_execution.h"

#include <algorithm>

#include "object_protocol.h"
#include "agent_subagent_internal.h"
#include "q4t/model/embedding_config.h"
#include "q4t/server/lifetime.h"
#include "stored_read.h"
#include "q4t/server/request_json.h"

namespace q4t::server {
using namespace object_detail;
namespace {
ObjectReply PlanError(const Status& status, const ChatPlanError& error) {
  auto reply = Error(error.http_status, error.code, status.message());
  reply.value = Object({{"param", String(error.param)}});
  return reply;
}

Status PrepareContinuation(const ResponsesEnvelope& envelope,
                           const Json& history, const ChatPlanConfig& config,
                           const ResponsesInputPlan& original,
                           const ResponsesContextCheck& check,
                           ResponsesGenerationPlan* next,
                           ChatPlanError* error) {
  // Both continuations append to the full history. Public origins are
  // indexed by that history even after the primary prompt was truncated.
  // Generated tools, catalogs and scheduling notes have no public index.
  auto origins = original.public_origins;
  origins.resize(history.array.size(), {ResponsesInputOrigin::Kind::kInput, 0});
  auto status =
      PrepareResponsesGeneration(envelope, history, config, next, error);
  if (!status) {
    ProjectResponsesInputParam(origins, &error->param);
    return status;
  }
  next->input.public_origins = std::move(origins);
  return FitResponsesContext(envelope, config, check, next, error);
}

Json Queries(const VectorSearchPlan& plan) {
  auto queries = Array();
  for (const auto& text : plan.queries) queries.array.push_back(String(text));
  return queries;
}
}  // namespace

Status ResponsesExecution::AppendFileSearch(const ResponseDelta& delta,
                                            bool* handled, std::string* wire) {
  *handled = false;
  if (delta.kind != ResponseDelta::Kind::kTool) return {};
  auto found = file_search_pending_.find(delta.call.index);
  if (delta.tool_start) {
    const auto binding = std::find_if(
        file_search_bindings_.begin(), file_search_bindings_.end(),
        [&](const auto& value) { return value.model_name == delta.call.name; });
    if (binding == file_search_bindings_.end()) {
      if (found != file_search_pending_.end())
        return Status::Fail("Native file search index changed identity");
      return {};
    }
    *handled = true;
    wire->clear();
    if (found != file_search_pending_.end() || delta.call.custom ||
        delta.call.id.empty())
      return Status::Fail("Invalid native file search call identity");
    if (delta.call.arguments.size() > ChatResponseParser::kMaxToolBytes ||
        delta.call.arguments.size() >
            ResponsesOutput::kStorageLimit - file_search_argument_bytes_)
      return Status::Fail("Native file search arguments exceed memory budget");
    NativeFileCall pending;
    pending.binding = binding - file_search_bindings_.begin();
    pending.call = delta.call;
    auto status = output_.StartFileSearch(&pending.output_index, wire);
    if (!status) return status;
    file_search_argument_bytes_ += delta.call.arguments.size();
    file_search_pending_.emplace(delta.call.index, std::move(pending));
    return RecordOutput(status, wire);
  }
  if (found == file_search_pending_.end()) return {};
  *handled = true;
  wire->clear();
  auto& pending = found->second.call;
  if (delta.call.custom ||
      (!delta.call.id.empty() && delta.call.id != pending.id) ||
      (!delta.call.name.empty() && delta.call.name != pending.name) ||
      delta.call.arguments.size() >
          ChatResponseParser::kMaxToolBytes - pending.arguments.size() ||
      delta.call.arguments.size() >
          ResponsesOutput::kStorageLimit - file_search_argument_bytes_)
    return Status::Fail("Native file search call changed or exceeded budget");
  pending.arguments += delta.call.arguments;
  file_search_argument_bytes_ += delta.call.arguments.size();
  return {};
}

ObjectReply ResponsesExecution::RunFileSearches(
    size_t completed_calls, const VectorSearchCallbacks& callbacks,
    VectorSearchUsage* usage, bool* continue_answer,
    const std::function<bool(const std::string&)>& publish) {
  *usage = {};
  *continue_answer = false;
  if (!begun_ || plan_.finished || commit_unknown_ || !PendingFileSearch())
    return Error(500, "response_state_invalid", "No executable file search");
  std::vector<VectorSearchPlan> plans;
  for (const auto& [index, pending] : file_search_pending_) {
    if (pending.dispatched)
      return Error(409, "file_search_already_dispatched",
                   "A dispatched native tool call cannot be replayed");
    if (index >= completed_calls)
      return Error(502, "file_search_incomplete",
                   "Unvalidated tool arguments must not execute");
    Json arguments;
    auto status = io::ParseJson(pending.call.arguments, &arguments, true,
                                kSchemaJsonLimits);
    ChatPlanError error;
    VectorSearchPlan search;
    if (status)
      status = PlanResponsesFileSearchCall(
          file_search_bindings_[pending.binding].tool, arguments, &search,
          &error);
    if (!status)
      return Error(502, "file_search_arguments_invalid", status.message());
    plans.push_back(std::move(search));
  }
  const auto user_limit = static_cast<uint64_t>(
      envelope_.options.GetInt("max_tool_calls", INT64_MAX));
  const size_t executing = std::min<uint64_t>(
      plans.size(),
      user_limit - std::min<uint64_t>(user_limit, native_tool_calls_));
  if (executing > kMaxNativeToolCalls - native_tool_calls_)
    return Error(503, "file_search_resource_exhausted",
                 "Native tool execution work budget exhausted");
  const auto emit = [&](Status status, std::string* wire) -> ObjectReply {
    status = RecordOutput(status, wire);
    if (!status)
      return Error(503, "response_storage_exhausted", status.message());
    if (publish && !publish(*wire))
      return Error(499, "request_cancelled",
                   "Tool output subscriber cancelled");
    return {};
  };
  size_t current = 0;
  for (auto& [index, pending] : file_search_pending_) {
    (void)index;
    pending.dispatched = true;
    std::string wire;
    ObjectReply result;
    if (current >= executing) {
      result = emit(output_.SkipFileSearch(pending.output_index,
                                           Queries(plans[current]), &wire),
                    &wire);
      if (!result.ok()) return result;
      ++current;
      continue;
    }
    result = emit(output_.SearchFileSearch(pending.output_index,
                                           Queries(plans[current]), &wire),
                  &wire);
    if (!result.ok()) return result;
    const auto& binding = file_search_bindings_[pending.binding];
    VectorSearchUsage actual;
    ScopeExit receipt([&] {
      usage->admitted_input += actual.admitted_input;
      usage->committed_input += actual.committed_input;
      usage->unknown |= actual.unknown;
    });
    ++native_tool_calls_;  // Never replay a call after its execution begins.
    // Keep this claim through result conversion, event storage and publish.
    std::optional<OptionalMemoryLease> memory;
    result = ExecuteVectorSearchPlan(
        objects_, {access_.scope, access_.deadline, access_.cancelled},
        binding.tool.store_ids, plans[current], model::EmbeddingConfig::kHidden,
        callbacks, &actual, responses_detail::ReadLease(memory, nullptr));
    if (!result.ok()) {
      const auto failed =
          emit(output_.FailFileSearch(pending.output_index, &wire), &wire);
      return failed.ok() ? result : failed;
    }
    Json results;
    auto status = ResponsesFileSearchResults(result.value, &results);
    if (!status)
      return Error(502, "file_search_result_invalid", status.message());
    result =
        emit(output_.CompleteFileSearch(pending.output_index, results, &wire),
             &wire);
    if (!result.ok()) return result;
    ++current;
  }
  *continue_answer = completed_calls == file_search_pending_.size();
  file_search_pending_.clear();
  file_search_argument_bytes_ = 0;
  return {};
}

ObjectReply ResponsesExecution::ContinueFileSearch(
    int64_t output_used, const ChatPlanConfig& config,
    const ResponsesContextCheck& check, ResponsesGenerationPlan* next,
    const std::function<bool(const std::string&)>& publish) {
  *next = {};
  const auto limit = envelope_.options.GetInt("max_output_tokens");
  if (!begun_ || plan_.finished || commit_unknown_ || PendingFileSearch() ||
      PendingSessionTools() || PendingToolSearch() || PendingPrograms() ||
      PendingMcp() || PendingWebSearch() || PendingPython() || PendingShell() ||
      output_used < 0 || output_used >= limit)
    return Error(500, "response_state_invalid", "Invalid tool continuation");
  auto envelope = envelope_;
  Set(&envelope.options, "max_output_tokens", Number(limit - output_used));
  auto history = generation_history_;
  const auto& output = output_.Snapshot().GetArray("output")->array;
  for (const auto& item : output) {
    // Child-only exchanges are visible to the client; their transcripts never
    // impersonate the root. The root receives the authenticated wait result.
    if (agent_detail::IsChildAgentOutput(item)) continue;
    if (item.GetString("type").starts_with("mcp_") &&
        std::any_of(history.array.begin(), history.array.end(),
                    [&](const auto& old) {
                      return old.GetString("id") == item.GetString("id") &&
                             OutputJson(old) == OutputJson(item);
                    }))
      continue;  // Exact owned catalog or retried terminal approval result.
    history.array.push_back(item);
  }
  if (agents_) {
    const auto& notices = agents_->RootMessages().array;
    history.array.insert(history.array.end(), notices.begin(), notices.end());
  }
  const auto catalogs = plan_.mcp_catalogs.array.size();
  auto prepared_mcp = PrepareMcp(config, &history);
  if (!prepared_mcp.ok()) return prepared_mcp;
  prepared_mcp = PrepareMcpMedia(config, history);
  if (!prepared_mcp.ok()) return prepared_mcp;
  if (PendingModelPreparation())
    return Error(503, "file_preparation_incomplete",
                 "Complete tool document model steps before continuation");
  envelope.mcp_content = envelope_.mcp_content;
  if (plan_.mcp_catalogs.array.size() > catalogs) {
    for (size_t i = catalogs; i < plan_.mcp_catalogs.array.size(); ++i)
      generation_history_.array.push_back(plan_.mcp_catalogs.array[i]);
    std::string wire;
    auto listed = RecordOutput(BeginMcpCatalogs(&output_, &wire, catalogs), &wire);
    if (!listed)
      return Error(503, "response_storage_exhausted", listed.message());
    auto saved = Checkpoint();
    if (!saved.ok()) return saved;
    if (publish && !publish(wire))
      return Error(499, "request_cancelled", "MCP listing subscriber cancelled");
  }
  ChatPlanError error;
  auto choice = envelope.request.Find("tool_choice")
                    ? *envelope.request.Find("tool_choice")
                    : String("auto");
  const bool exhausted =
      native_tool_calls_ >= kMaxNativeToolCalls ||
      native_tool_calls_ >= static_cast<uint64_t>(envelope.options.GetInt(
                                "max_tool_calls", INT64_MAX));
  if (choice.IsString() && choice.str == "required") choice = String("auto");
  // The first tool satisfied the requirement. Further calls remain optional
  // within the original selection, including after a program result.
  if (IsWebSearchType(choice.GetString("type")) ||
      choice.GetString("type") == "code_interpreter" ||
      choice.GetString("type") == "programmatic_tool_calling" ||
      (choice.GetString("type") == "shell" && !shell_environment_.IsNull()))
    choice = Object({{"type", String("allowed_tools")}, {"mode", String("auto")},
                      {"tools", Array({choice})}});
  if (choice.GetString("type") == "file_search")
    choice =
        Object({{"type", String("allowed_tools")},
                {"mode", String("auto")},
                {"tools", Array({Object({{"type", String("file_search")}})})}});
  if (choice.GetString("type") == "mcp")
    choice = Object({{"type", String("allowed_tools")},
                     {"mode", String("auto")}, {"tools", Array({choice})}});
  if (choice.GetString("type") == "allowed_tools")
    Set(&choice, "mode", String("auto"));
  envelope.native_tools_exhausted = exhausted;
  Set(&envelope.request, "tool_choice", std::move(choice));
  auto status = PrepareContinuation(envelope, history, config,
                                    generation_.input, check, next, &error);
  if (status) status = BindActiveTools(next->active_tools, &error, &history);
  if (status) status = output_.BindTools(next->active_tools);
  return status ? ObjectReply{} : PlanError(status, error);
}

ObjectReply ResponsesExecution::ContinueAsyncTools(
    size_t completed_calls, int64_t output_used, const ChatPlanConfig& config,
    const ResponsesContextCheck& check, ResponsesGenerationPlan* next,
    bool* continue_answer, std::string* wire) {
  *next = {};
  *continue_answer = false;
  wire->clear();
  const auto limit = envelope_.options.GetInt("max_output_tokens");
  if (!begun_ || plan_.finished || commit_unknown_ || PendingFileSearch() ||
      PendingSessionTools() || PendingToolSearch() || PendingPrograms() ||
      PendingWebSearch() || PendingPython() || PendingShell() || output_used < 0 ||
      output_used >= limit)
    return Error(500, "response_state_invalid", "Invalid async continuation");
  if (async_continued_) return {};
  // Completed public dispatch items can still await synchronous client work.
  // A separate direct async call must not bypass that program dependency.
  if (program_client_wait_ && !program_async_wait_) return {};
  auto candidate = output_;
  std::string events;
  auto status =
      candidate.CompleteAsyncCalls(completed_calls, continue_answer, &events);
  if (!status) return Error(502, "async_tool_incomplete", status.message());
  if (!*continue_answer && program_async_wait_) {
    bool synchronous = false;
    for (const auto& item : candidate.Snapshot().GetArray("output")->array) {
      const auto type = item.GetString("type");
      synchronous |= (type == "function_call" || type == "custom_tool_call") &&
                     item.GetString("status") == "in_progress" &&
                     !item.GetBool("async");
      synchronous |=
          type == "tool_search_call" && item.GetString("execution") == "client";
    }
    *continue_answer = !synchronous;
  }
  if (!*continue_answer) return {};
  auto envelope = envelope_;
  Set(&envelope.options, "max_output_tokens", Number(limit - output_used));
  // One bounded independent-answer step, with no replay/new client dispatch.
  // Retain definitions for historical custom-tool rendering and constraints.
  Set(&envelope.request, "tool_choice", String("none"));
  const std::string instructions =
      "The asynchronous tool calls in this response have been handed to the "
      "client. Their results have not arrived. Continue any independent "
      "part of the user's task now. Do not invent tool results or repeat "
      "calls. If the remaining work depends on results, state briefly that "
      "they are pending.";
  auto history = generation_history_;
  const auto& output = candidate.Snapshot().GetArray("output")->array;
  history.array.insert(history.array.end(), output.begin(), output.end());
  // Resume is a real server scheduling decision after dispatch, not another
  // user message or an invented tool result. Keep it local to this model step.
  history.array.push_back(Object(
      {{"role", String("developer")}, {"content", String(instructions)}}));
  auto media = PrepareMcpMedia(config, history);
  if (!media.ok()) return media;
  if (PendingModelPreparation())
    return Error(503, "file_preparation_incomplete",
                 "Complete tool document model steps before continuation");
  envelope.mcp_content = envelope_.mcp_content;
  ChatPlanError error;
  status = PrepareContinuation(envelope, history, config, generation_.input,
                               check, next, &error);
  if (!status) return PlanError(status, error);
  // Persist call completion before handing its done event to a subscriber.
  // A crash resumes no generated step and replays no client operation.
  output_ = std::move(candidate);
  status = RecordOutput({}, &events);
  if (!status)
    return Error(503, "response_storage_exhausted", status.message());
  auto saved = Checkpoint();
  if (!saved.ok()) return saved;
  async_continued_ = true;
  *wire = std::move(events);
  return {};
}
}  // namespace q4t::server
