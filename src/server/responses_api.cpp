#include "q4t/server/responses_api.h"

#include <algorithm>
#include <ctime>
#include <optional>
#include <thread>

#include "agent_session_tool.h"
#include "agent_subagent_internal.h"
#include "object_protocol.h"
#include "q4t/audio/tts_config.h"
#include "q4t/io/base64.h"
#include "q4t/server/application_query.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/completion_response.h"
#include "q4t/server/http_response.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_jobs.h"
#include "q4t/server/responses_output.h"
#include "q4t/trace/sha256.h"
#include "stored_read.h"

namespace q4t::server {
void ServeBackgroundResponse(
    int fd, ObjectStore& objects, ResponsesJobs& jobs, const io::Json& request,
    const ChatPlanConfig& config, const StateAccess& access,
    const std::function<ObjectReply(ResponsesExecution&)>& verify_history) {
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Allowed()) {
    detail::SendError(fd, 503, "Background identity unavailable", {},
                      "object_scope_unavailable");
    return;
  }
  auto run = std::make_unique<ResponsesExecution>(objects, &jobs, true);
  const bool can_verify =
      verify_history && http->RateDomain() == ClientRateDomain::kOnline;
  auto admission = access;
  const auto timeout = request.GetInt("request_timeout_ms");
  if (can_verify && timeout >= 1 && timeout <= 10800000)
    admission.deadline =
        std::min(access.deadline, std::chrono::steady_clock::now() +
                                      std::chrono::milliseconds(timeout));
  auto result =
      run->Prepare(request, config, admission, std::time(nullptr), true,
                   nullptr, nullptr, nullptr, {}, {}, can_verify);
  if (result.ok() && !result.commit_unknown && can_verify &&
      run->PendingProgramReplay())
    result = verify_history(*run);
  if (!result.ok() || result.commit_unknown) {
    detail::SendError(fd, result.commit_unknown ? 503 : result.http_status,
                      result.ClientMessage(), {}, result.ClientCode(),
                      result.value.GetString("param"));
    return;
  }
  run->SetCreationWrite(http->ResponseWrite());
  ServePreparedBackgroundResponse(fd, objects, jobs, std::move(run), access);
}

void ServePreparedBackgroundResponse(
    int fd, ObjectStore& objects, ResponsesJobs& jobs,
    std::unique_ptr<ResponsesExecution> run, const StateAccess& access) {
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Allowed() || !run || !run->Prepared() ||
      run->Begun() || !run->Envelope().background ||
      run->Scope() != access.scope) {
    detail::SendError(fd, 503, "Prepared background owner unavailable", {},
                      "object_scope_unavailable");
    return;
  }
  const auto id = run->Id();
  if (!run->BindRateDomain(http->RateDomain())) {
    detail::SendError(fd, 503, "Background accounting origin changed", {},
                      "response_rate_domain_changed");
    return;
  }
  const bool stream = run->Envelope().stream;
  // Construct the subscriber target before transferring run: a fast owned
  // job can finish and release it immediately after Submit returns.
  std::string target;
  if (stream) {
    target = "/v1/responses/" + id + "?stream=true";
    const auto& request = run->Envelope().request;
    if (const auto* options = request.Find("stream_options");
        options && !options->GetBool("include_obfuscation", true))
      target += "&include_obfuscation=false";
    if (const auto* include = request.GetArray("include"))
      for (const auto& item : include->array)
        target += "&include[]=" + item.str;
  }
  auto result = jobs.Submit(
      std::move(run), http->Client(),
      [&](ClientLease& lease) { return http->TransferClientLease(lease); },
      http->TakeBatchRate());
  if (!result.ok()) {
    detail::SendError(fd, result.http_status, result.ClientMessage(), {},
                      result.ClientCode(),
                      result.value.GetString("param"));
    return;
  }
  if (stream) {
    ServeResponsesState(fd, objects, "GET", target, "", access, &jobs);
  } else {
    detail::SendSimple(fd, 200, "OK",
                       OutputJson(ResponsesWireValue(std::move(result.value))),
                       "application/json", {access.deadline});
  }
}

namespace {
using namespace object_detail;
ObjectReply Invalid(std::string message, std::string param) {
  auto result = Error(400, "invalid_request", std::move(message));
  result.value = Object({{"param", String(std::move(param))}});
  return result;
}
ObjectReply Method(std::string allowed) {
  auto result = Error(405, "method_not_allowed", "Method not allowed");
  result.value = Object(
      {{"param", String("method")}, {"allow", String(std::move(allowed))}});
  return result;
}
void Remove(Json* value, std::string_view key) {
  std::erase_if(value->object,
                [&](const auto& field) { return field.first == key; });
}
bool Terminal(std::string_view status) {
  return status == "completed" || status == "incomplete" ||
         status == "failed" || status == "cancelled";
}

bool SameValue(const Json& a, const Json& b) {
  std::string left, right;
  return InputValueIdentity(a, &left) && InputValueIdentity(b, &right) &&
         left == right;
}

bool ClientCall(const Json& item) {
  const auto type = item.GetString("type");
  if (type == "custom_tool_call") return true;
  // ResponsesOutput::AppendAgentItem publishes the whole managed call
  // atomically. Only the native writer's reserved identities qualify.
  return type == "function_call" &&
         !agent_detail::IsManagedAgentOperation(item) &&
         !agent_detail::IsManagedSessionToolItem(item);
}

// Compare each fragment in place. There is no need to accumulate another
// copy of the interpreter code, MCP input or shell output.
bool MatchFragment(const Json* text, const Json* part, size_t* offset) {
  if (!text || !text->IsString() || !part || !part->IsString() ||
      *offset > text->str.size() ||
      !std::string_view(text->str).substr(*offset).starts_with(part->str))
    return false;
  *offset += part->str.size();
  return true;
}

bool IndexIs(const Json& event, const char* key, size_t index) {
  const auto* value = event.Find(key);
  return value && IsInputInteger(*value) &&
         value->AsInt(-1) == static_cast<int64_t>(index);
}

// Output parts retain original token bytes. Only the delta and done events
// project them away, including in top candidates (see EventProbabilities).
bool MatchScores(const Json& part, const Json& event, size_t* offset) {
  const auto* saved = part.GetArray("logprobs");
  const auto* batch = event.GetArray("logprobs");
  if (!saved || !batch || *offset > saved->array.size() ||
      batch->array.size() > saved->array.size() - *offset)
    return false;
  for (const auto& actual : batch->array) {
    auto row = saved->array[(*offset)++];
    if (!row.GetArray("top_logprobs")) return false;
    Remove(&row, "bytes");
    for (auto& candidate : Field(row, "top_logprobs").array)
      Remove(&candidate, "bytes");
    if (!SameValue(actual, row)) return false;
  }
  return true;
}

// The native producer opens a new output item when switching between
// content, refusal, reasoning and summary. Several may remain open at once.
struct PartProgress {
  enum class Stage { kAdded, kStreaming, kTextDone, kClosed };
  Stage stage = Stage::kAdded;
  const Json* part = nullptr;
  size_t bytes = 0;
  size_t scores = 0;
  size_t citations = 0;
  size_t characters = 0;
  bool summary = false;

  bool Start(const Json& frame, const Json& item) {
    const bool reasoning = item.GetString("type") == "reasoning";
    summary = reasoning && !item.Has("content");
    const auto* list = item.GetArray(summary ? "summary" : "content");
    if (!list || list->array.size() != 1 || item.GetString("id").empty())
      return false;
    part = &list->array.front();
    const auto kind = part->GetString("type");
    if (reasoning) {
      if (kind != (summary ? "summary_text" : "reasoning_text") ||
          !item.GetArray("summary") ||
          (!summary && !item.GetArray("summary")->array.empty()))
        return false;
    } else if (item.GetString("role") != "assistant" ||
               (kind != "output_text" && kind != "refusal")) {
      return false;
    }
    const auto* text = part->Find(kind == "refusal" ? "refusal" : "text");
    if (!text || !text->IsString()) return false;
    // Do not copy the final text, scores or encrypted reasoning to compare
    // the empty opening frame.
    auto initial = Object();
    for (const auto& [key, value] : item.object) {
      if (reasoning && key == "encrypted_content") continue;
      if (key == "status")
        Set(&initial, key, String("in_progress"));
      else if (key == "summary" || key == "content")
        Set(&initial, key, Array());
      else
        Set(&initial, key, value);
    }
    return SameValue(initial, frame);
  }

  bool Accept(std::string_view family, std::string_view step, const Json& event,
              const Json& item) {
    if (!part || event.GetString("item_id") != item.GetString("id") ||
        !IndexIs(event, summary ? "summary_index" : "content_index", 0) ||
        event.Has(summary ? "content_index" : "summary_index"))
      return false;
    const auto kind = part->GetString("type");
    const bool output = kind == "output_text";
    const char* key = kind == "refusal" ? "refusal" : "text";
    const auto* text = part->Find(key);
    if (family == (summary ? "reasoning_summary_part" : "content_part")) {
      const auto* frame = event.Find("part");
      if (!frame) return false;
      if (step == "added" && stage == Stage::kAdded) {
        auto initial = Object({{"type", String(kind)}, {key, String("")}});
        if (output) {
          Set(&initial, "annotations", Array());
          Set(&initial, "logprobs", Array());
        }
        stage = Stage::kStreaming;
        return !event.Has("status") && SameValue(*frame, initial);
      }
      if (step != "done" || stage != Stage::kTextDone) return false;
      const bool partial = summary && item.GetString("status") == "incomplete";
      if (partial ? event.GetString("status") != "incomplete"
                  : event.Has("status"))
        return false;
      stage = Stage::kClosed;
      return SameValue(*frame, *part);
    }
    if (stage != Stage::kStreaming ||
        family != (summary ? "reasoning_summary_text" : kind))
      return false;
    const auto* annotations = part->GetArray("annotations");
    if (output && step == "annotation.added") {
      const auto* value = event.Find("annotation");
      if (!value) return false;
      // Citations are published after a generation step. Another step
      // may append to the same item. Offsets count characters, not bytes.
      const auto* end = value->Find(
          value->GetString("type") == "file_citation" ? "index" : "end_index");
      return end && IsInputInteger(*end) && end->AsInt(-1) >= 0 &&
             static_cast<size_t>(end->AsInt()) <= characters && annotations &&
             citations < annotations->array.size() &&
             IndexIs(event, "annotation_index", citations) &&
             SameValue(*value, annotations->array[citations++]);
    }
    if (!output && event.Has("logprobs")) return false;
    if (step == "delta") {
      const auto* delta = event.Find("delta");
      if (!delta || delta->str.empty() || !MatchFragment(text, delta, &bytes))
        return false;
      if (annotations && !annotations->array.empty())
        characters += Utf8Characters(delta->str);
      return !output || MatchScores(*part, event, &scores);
    }
    const auto* done = event.Find(key);
    if (step != "done" || !done || !done->IsString() ||
        done->str != text->str || bytes != text->str.size())
      return false;
    stage = Stage::kTextDone;
    size_t total = 0;
    return !output || (annotations && citations == annotations->array.size() &&
                       MatchScores(*part, event, &total) && total == scores &&
                       total == part->GetArray("logprobs")->array.size());
  }
};

struct HostedProgress {
  enum class Stage { kAdded, kRunning, kReady, kExecuting, kReported };
  Stage stage = Stage::kAdded;
  size_t bytes = 0;
  size_t error_bytes = 0;
  size_t command = 0;
  size_t commands_done = 0;

  bool Advance(Stage from, Stage to) {
    if (stage != from) return false;
    stage = to;
    return true;
  }

  bool Start(const Json& frame, const Json& item) {
    const auto kind = item.GetString("type");
    if (kind == "compaction") {
      const auto id = item.GetString("id");
      return !id.empty() &&
             SameValue(frame, Object({{"id", String(id)},
                                      {"type", String("compaction")},
                                      {"encrypted_content", String("")}}));
    }
    auto initial = ResponsesWireValue(item);
    if (kind == "mcp_call") {
      // Direct calls can be fragmented. Program calls and resumed approvals
      // may deliver complete arguments in the opening frame.
      const auto* prefix = frame.Find("arguments");
      if (!MatchFragment(item.Find("arguments"), prefix, &bytes) ||
          Nonnull(frame, "error") || Nonnull(frame, "output"))
        return false;
      Set(&initial, "arguments", *prefix);
      for (auto key : {"error", "output"}) {
        if (frame.Has(key))
          Set(&initial, key, Json());
        else
          Remove(&initial, key);
      }
    } else if (kind == "mcp_list_tools") {
      Set(&initial, "tools", Array());
      if (frame.Has("error"))
        Set(&initial, "error", Json());
      else
        Remove(&initial, "error");
      return SameValue(frame, initial);
    } else if (kind == "code_interpreter_call") {
      Set(&initial, "code", Json());
      Set(&initial, "outputs", Json());
    } else if (kind == "shell_call") {
      if (!item.Find("action") || !item.Find("action")->GetArray("commands"))
        return false;
      Set(&Field(initial, "action"), "commands", Array());
    } else if (kind == "shell_call_output") {
      Set(&initial, "output", Array());
    } else if (kind == "computer_call") {
      Remove(&initial, "action");
      Remove(&initial, "actions");
      Set(&initial, "pending_safety_checks", Array());
    } else if (kind == "local_shell_call") {
      Set(&initial, "action",
          Object({{"type", String("exec")},
                  {"command", Array()},
                  {"env", Object()}}));
    } else if (kind == "apply_patch_call") {
      const auto* caller = item.Find("caller");
      if (caller && caller->GetString("type") == "program")
        return SameValue(frame, initial);
    } else if (kind == "file_search_call") {
      Set(&initial, "queries", Array());
      Set(&initial, "results", Json());
    } else if (kind == "web_search_call") {
      // Sources are acquired between searching and completed. The action
      // itself must remain the same, including its query or target URL.
      if (!item.Find("action") || !frame.Find("action")) return false;
      if (Field(initial, "action").Has("sources")) {
        if (frame.Find("action")->Has("sources"))
          Set(&Field(initial, "action"), "sources", Array());
        else
          Remove(&Field(initial, "action"), "sources");
      }
    } else if (kind == "tool_search_call") {
      Set(&initial, "arguments", Object());
    } else {
      // Program results, approvals, tool catalogs and managed agent pairs
      // are already complete when added. There are no argument events.
      return SameValue(ResponsesWireValue(frame), initial);
    }
    Set(&initial, "status", String("in_progress"));
    return SameValue(frame, initial);
  }

  bool Command(std::string_view step, const Json& event, const Json& item) {
    const auto& commands = item.Find("action")->GetArray("commands")->array;
    if (step == "done") {
      if (stage != Stage::kAdded || command != commands.size() ||
          commands_done >= command ||
          !IndexIs(event, "command_index", commands_done))
        return false;
      const auto* value = event.Find("command");
      if (!value || !value->IsString() ||
          commands[commands_done].str != value->str)
        return false;
      ++commands_done;
      return true;
    }
    if (command >= commands.size() || !IndexIs(event, "command_index", command))
      return false;
    if (step == "added") {
      const auto* empty = event.Find("command");
      return empty && empty->IsString() && empty->str.empty() &&
             Advance(Stage::kAdded, Stage::kRunning);
    }
    const auto* part = event.Find("delta");
    if (step != "delta" || !part || !part->IsString() ||
        !commands[command].IsString() || commands[command].str != part->str ||
        !Advance(Stage::kRunning, Stage::kAdded))
      return false;
    ++command;
    return true;
  }

  bool ShellResult(std::string_view step, const Json& event, const Json& item) {
    const auto* rows = item.GetArray("output");
    if (!rows || !IndexIs(event, "command_index", command)) return false;
    const auto* row =
        command < rows->array.size() ? &rows->array[command] : nullptr;
    if (step == "delta") {
      const auto* data = event.Find("delta");
      if (!data || !data->IsObject() || data->object.empty()) return false;
      for (const auto& [channel, part] : data->object) {
        if ((channel != "stdout" && channel != "stderr") || !part.IsString() ||
            part.str.empty())
          return false;
        // An unfinished command on cancellation has no stored result row.
        if (row && !MatchFragment(row->Find(channel), &part,
                                  channel == "stdout" ? &bytes : &error_bytes))
          return false;
      }
      return row || item.GetString("status") != "completed";
    }
    const auto* output = event.GetArray("output");
    if (step != "done" || !row || !output || output->array.size() != 1 ||
        !SameValue(output->array.front(), *row))
      return false;
    // Recovery can publish a previously committed row with no live deltas.
    if ((bytes || error_bytes) &&
        (bytes != row->GetString("stdout").size() ||
         error_bytes != row->GetString("stderr").size()))
      return false;
    ++command;
    bytes = error_bytes = 0;
    return true;
  }

  bool Accept(std::string_view family, std::string_view step, const Json& event,
              const Json& item) {
    const auto kind = item.GetString("type");
    if (family == "shell_call_command")
      return kind == "shell_call" && !event.Has("item_id") &&
             Command(step, event, item);
    if (item.GetString("id").empty() ||
        event.GetString("item_id") != item.GetString("id"))
      return false;
    if (family == "shell_call_output_content")
      return kind == "shell_call_output" && ShellResult(step, event, item);
    if (family == "mcp_call_arguments" ||
        family == "code_interpreter_call_code") {
      const bool mcp = family == "mcp_call_arguments";
      if (stage != Stage::kRunning ||
          kind != (mcp ? "mcp_call" : "code_interpreter_call"))
        return false;
      const char* key = mcp ? "arguments" : "code";
      const auto* data = item.Find(key);
      if (step == "delta")
        return MatchFragment(data, event.Find("delta"), &bytes);
      const auto* done = event.Find(key);
      return step == "done" && data && data->IsString() && done &&
             done->IsString() && bytes == data->str.size() &&
             data->str == done->str && Advance(Stage::kRunning, Stage::kReady);
    }
    if (family != kind) return false;
    if (kind == "compaction")
      return step == "compacting" && Advance(Stage::kAdded, Stage::kRunning);
    if (step == "in_progress") return Advance(Stage::kAdded, Stage::kRunning);
    const auto status = item.GetString("status");
    if (kind == "mcp_list_tools" || kind == "mcp_call") {
      const bool catalog = kind == "mcp_list_tools";
      const bool failed = catalog ? Nonnull(item, "error") : status == "failed";
      return (catalog || failed || status == "completed") &&
             step == (failed ? "failed" : "completed") &&
             Advance(catalog ? Stage::kRunning : Stage::kReady,
                     Stage::kReported);
    }
    const bool python = kind == "code_interpreter_call";
    if (step == (python ? "interpreting" : "searching"))
      return Advance(python ? Stage::kReady : Stage::kRunning,
                     Stage::kExecuting);
    return step == "completed" && status == "completed" &&
           Advance(Stage::kExecuting, Stage::kReported);
  }

  bool Finished(const Json& item) const {
    const auto kind = item.GetString("type");
    const auto status = item.GetString("status");
    if (kind == "compaction")
      return stage == Stage::kRunning &&
             !item.GetString("encrypted_content").empty();
    if (kind == "shell_call") {
      const auto& list = item.Find("action")->GetArray("commands")->array;
      return stage == Stage::kAdded && command == list.size() &&
             commands_done == (status == "incomplete" ? 0 : command);
    }
    if (kind == "shell_call_output")
      return item.GetArray("output") &&
             command == item.GetArray("output")->array.size();
    if (kind == "mcp_call" && status == "incomplete") {
      const auto* data = item.Find("arguments");
      return (stage == Stage::kRunning || stage == Stage::kReady) && data &&
             data->IsString() && bytes == data->str.size();
    }
    if (kind == "code_interpreter_call" && status != "completed")
      return stage == Stage::kExecuting;
    if ((kind == "file_search_call" || kind == "web_search_call") &&
        status != "completed")
      return stage == Stage::kRunning || stage == Stage::kExecuting;
    if (kind == "mcp_list_tools" || kind == "mcp_call" ||
        kind == "code_interpreter_call" || kind == "file_search_call" ||
        kind == "web_search_call")
      return stage == Stage::kReported;
    return true;
  }
};

// SDKs can expose arguments.done before the response terminal. Bind each
// fragment to its durable output without assembling a second argument string.
struct ItemProgress {
  enum class Phase { kMissing, kOpen, kArgumentsDone, kClosed };
  HostedProgress hosted;
  PartProgress content;
  Phase phase = Phase::kMissing;
  size_t bytes = 0;

  bool AcceptCall(std::string_view type, const Json& event, const Json& call) {
    const bool custom = call.GetString("type") == "custom_tool_call";
    const char* key = custom ? "input" : "arguments";
    const auto* payload = call.Find(key);
    if (!payload || !payload->IsString()) return false;
    const std::string_view text = payload->str;
    if (type == "response.output_item.added") {
      if (phase != Phase::kMissing) return false;
      auto expected = ResponsesPublicValue(call);
      const auto* caller = call.Find("caller");
      // Program children are published atomically with their full payload.
      if (caller && caller->GetString("type") == "program") {
        bytes = text.size();
      } else {
        Field(expected, key) = String("");
        if (!custom) Set(&expected, "status", String("in_progress"));
      }
      phase = Phase::kOpen;
      return SameValue(*event.Find("item"), expected);
    }
    if (type == "response.output_item.done") {
      const bool incomplete = call.GetString("status") == "incomplete";
      if (phase != (incomplete ? Phase::kOpen : Phase::kArgumentsDone) ||
          bytes != text.size())
        return false;
      phase = Phase::kClosed;
      return SameValue(*event.Find("item"), ResponsesPublicValue(call));
    }
    if (phase != Phase::kOpen || call.GetString("id").empty() ||
        event.GetString("item_id") != call.GetString("id") ||
        (event.Has("name") &&
         event.GetString("name") != call.GetString("name")) ||
        custom != type.starts_with("response.custom_tool_call_input."))
      return false;
    if (type.ends_with(".delta"))
      return MatchFragment(payload, event.Find("delta"), &bytes);
    const auto* final = event.Find(key);
    phase = Phase::kArgumentsDone;
    return bytes == text.size() && final && final->IsString() &&
           final->str == text;
  }
};

bool CheckOutputEvent(std::string_view type, const Json& event,
                      const std::vector<Json>& output,
                      std::vector<ItemProgress>& items) {
  const bool item = type == "response.output_item.added" ||
                    type == "response.output_item.done";
  const auto tag = type.substr(std::string_view("response.").size());
  const auto separator = tag.find('.');
  const auto family = tag.substr(0, separator);
  const bool direct =
      family == "function_call_arguments" || family == "custom_tool_call_input";
  const bool hosted =
      family == "mcp_call" || family == "mcp_list_tools" ||
      family == "mcp_call_arguments" || family == "code_interpreter_call" ||
      family == "code_interpreter_call_code" ||
      family == "shell_call_command" || family == "shell_call_output_content" ||
      family == "file_search_call" || family == "web_search_call" ||
      family == "compaction";
  const bool part = family == "content_part" || family == "output_text" ||
                    family == "refusal" || family == "reasoning_text" ||
                    family == "reasoning_summary_part" ||
                    family == "reasoning_summary_text";
  if (!item && event.Has("item")) return false;
  if (!item && !direct && !hosted && !part) return false;
  if (separator == tag.npos) return false;
  const auto step = tag.substr(separator + 1);
  if (direct && step != "delta" && step != "done") return false;
  const auto* index = event.Find("output_index");
  if (!index || !IsInputInteger(*index) || index->AsInt(-1) < 0 ||
      static_cast<size_t>(index->AsInt()) >= output.size())
    return false;
  const size_t i = index->AsInt();
  auto& progress = items[i];
  const auto& expected = output[i];
  const auto* frame = event.Find("item");
  if (item && (!frame || !frame->IsObject())) return false;
  const auto* owner = expected.Find("agent");
  if (owner ? !event.Has("agent") || !SameValue(*owner, *event.Find("agent"))
            : event.Has("agent"))
    return false;
  if (part)
    return progress.phase == ItemProgress::Phase::kOpen &&
           progress.content.Accept(family, step, event, expected);
  if (hosted)
    return progress.phase == ItemProgress::Phase::kOpen &&
           progress.hosted.Accept(family, step, event, expected);
  if (ClientCall(expected)) return progress.AcceptCall(type, event, expected);
  if (!item || frame->GetString("type") != expected.GetString("type") ||
      frame->GetString("id") != expected.GetString("id"))
    return false;
  if (type == "response.output_item.added") {
    if (progress.phase != ItemProgress::Phase::kMissing) return false;
    progress.phase = ItemProgress::Phase::kOpen;
    const auto kind = expected.GetString("type");
    if (kind == "message" || kind == "reasoning")
      return progress.content.Start(*frame, expected);
    return progress.hosted.Start(*frame, expected);
  }
  if (progress.phase != ItemProgress::Phase::kOpen ||
      (progress.content.part &&
       progress.content.stage != PartProgress::Stage::kClosed) ||
      !progress.hosted.Finished(expected))
    return false;
  progress.phase = ItemProgress::Phase::kClosed;
  return SameValue(ResponsesWireValue(*frame), ResponsesWireValue(expected));
}

// Audio belongs to the last assistant answer, not to a tool, reasoning or
// subagent item. The writer only attaches its receipt on successful Finish.
struct AudioProgress {
  enum class Stage { kPcm, kAudioDone, kTranscript, kClosed };
  Stage stage = Stage::kPcm;
  const Json* spoken = nullptr;
  std::optional<trace::Sha256Stream> hash;
  size_t encoded = 0;
  bool padded = false;

  bool Bind(const std::vector<Json>& output,
            const std::vector<ItemProgress>& items) {
    for (size_t i = output.size(); i > 0; --i) {
      const auto& item = output[i - 1];
      if (item.GetString("type") == "reasoning" || item.Has("agent")) continue;
      const auto& progress = items[i - 1].content;
      const auto* part = progress.part;
      if (!part || progress.stage != PartProgress::Stage::kStreaming)
        return false;
      spoken =
          part->Find(part->GetString("type") == "refusal" ? "refusal" : "text");
      return spoken && progress.bytes && progress.bytes == spoken->str.size();
    }
    return false;
  }

  bool Accept(std::string_view type, const Json& event, const Json* receipt) {
    const auto* delta = event.Find("delta");
    if (event.Has("item") || event.Has("output_index") ||
        event.Has("item_id") || event.Has("agent") ||
        event.Has("content_index"))
      return false;
    if (type == "response.audio.delta") {
      if (stage != Stage::kPcm || padded || !delta || !delta->IsString() ||
          delta->str.empty() || delta->str.size() > 64 * 1024)
        return false;
      // One writer chunk at a time, even for multi-megabyte recordings.
      std::string pcm;
      if (!io::DecodeBase64(delta->str, 48 * 1024, &pcm)) return false;
      padded = delta->str.back() == '=';
      if (!hash) hash.emplace();
      return (!receipt ||
              MatchFragment(receipt->Find("data"), delta, &encoded)) &&
             hash->Add(
                 {reinterpret_cast<const uint8_t*>(pcm.data()), pcm.size()});
    }
    if (type == "response.audio.done") {
      if (stage != Stage::kPcm || delta || !hash || hash->bytes() % 2)
        return false;
      stage = Stage::kAudioDone;
      return true;
    }
    if (type == "response.audio.transcript.delta") {
      if (stage != Stage::kAudioDone || !delta || !delta->IsString() ||
          delta->str != spoken->str)
        return false;
      stage = Stage::kTranscript;
      return true;
    }
    if (type != "response.audio.transcript.done" || delta ||
        stage != Stage::kTranscript)
      return false;
    stage = Stage::kClosed;
    return true;
  }

  bool Finished(const Json* receipt, std::string_view status) const {
    if (!hash) return !receipt;
    // CompleteAudio commits its final bytes and all three closing events
    // together. Cancellation and recovery can retain just the PCM prefix.
    if (status != "completed")
      return !receipt && ((stage == Stage::kPcm && !padded) ||
                          (stage == Stage::kClosed && status != "incomplete"));
    const auto* data = receipt ? receipt->Find("data") : nullptr;
    return stage == Stage::kClosed && data && data->IsString() &&
           receipt->GetString("format") == "pcm16" &&
           IndexIs(*receipt, "sample_rate_hz", audio::TtsConfig::kSampleRate) &&
           IndexIs(*receipt, "channels", 1) &&
           receipt->GetString("transcript") == spoken->str &&
           encoded == data->str.size() &&
           trace::HexDigest(hash->Snapshot()) == receipt->GetString("sha256");
  }
};

// A resume cursor skips delivery, not validation. Check the entire journal
// before producing any bytes, including an empty resume after the last frame.
// Cancellation persists a resource and the original nonterminal prefix.
bool ValidJournal(Json& response, std::vector<Json>& events) {
  const auto id = response.GetString("id");
  const auto status = response.GetString("status");
  if (response.GetString("object") != "response" ||
      (!Terminal(status) && status != "queued" && status != "in_progress"))
    return false;
  const bool expect_end = Terminal(status) && status != "cancelled";
  const auto& output = response.GetArray("output")->array;
  if (output.size() > ResponsesOutput::kMaxItems) return false;
  std::vector<ItemProgress> items(output.size());
  AudioProgress audio;
  const auto* receipt = response.Find("q4t_audio");
  bool queued = false;
  bool running = false;
  for (size_t i = 0; i < events.size(); ++i) {
    auto& event = events[i];
    const auto type = event.GetString("type");
    const auto* sequence = event.Find("sequence_number");
    constexpr std::string_view prefix = "response.";
    if (!type.starts_with(prefix) || type.size() == prefix.size() ||
        type.find_first_not_of("abcdefghijklmnopqrstuvwxyz._") != type.npos ||
        !sequence || !IsInputInteger(*sequence) ||
        sequence->AsInt() != static_cast<int64_t>(i))
      return false;
    const bool end = Terminal(std::string_view(type).substr(prefix.size()));
    if (end != (expect_end && i + 1 == events.size())) return false;
    // An interrupted legacy owner can leave only a failure snapshot.
    if (!i && type != "response.created" && type != "response.failed")
      return false;
    const bool progress = type == "response.created" ||
                          type == "response.queued" ||
                          type == "response.in_progress";
    if (!end && !progress) {
      if (!running || event.Has("response")) return false;
      if (type.starts_with("response.audio.")) {
        if ((!audio.spoken && !audio.Bind(output, items)) ||
            !audio.Accept(type, event, receipt))
          return false;
      } else if (!CheckOutputEvent(type, event, output, items)) {
        return false;
      }
      continue;
    }
    const auto* resource = event.Find("response");
    if (!resource || resource->GetString("object") != "response" ||
        resource->GetString("id") != id || !resource->GetArray("output"))
      return false;
    const auto current = resource->GetString("status");
    if (end) {
      if (current != status || type != "response." + status ||
          !audio.Finished(receipt, status))
        return false;
      if (status == "completed" || status == "incomplete") {
        if (!running) return false;
        for (size_t j = 0; j < output.size(); ++j) {
          // A truncated patch proposal deliberately has no done frame.
          if (status == "incomplete" &&
              output[j].GetString("type") == "apply_patch_call" &&
              output[j].GetString("status") == "in_progress" &&
              items[j].phase == ItemProgress::Phase::kOpen)
            continue;
          if (items[j].phase != ItemProgress::Phase::kClosed) return false;
        }
      }
      // Captured events use public tool and error shapes. Compare both
      // complete resources in that representation, before include filters
      // can hide a difference. Only the private read copies are normalized.
      auto& final = Field(event, "response");
      final = ResponsesWireValue(std::move(final));
      response = ResponsesWireValue(std::move(response));
      return SameValue(response, final);
    }
    // Check the fixed input receipt even on frames before starting_after.
    const auto* changes = response.Find("input_transformations");
    const auto* recorded = resource->Find("input_transformations");
    if (changes ? !recorded || !SameValue(*changes, *recorded)
                : recorded != nullptr)
      return false;
    // Start and StartRunning publish before any output, including resumed
    // queued work. A progress snapshot cannot itself deliver a tool call.
    if (!resource->GetArray("output")->array.empty() || resource->Has("q4t_audio") ||
        resource->GetString("model") != response.GetString("model") ||
        Nonnull(*resource, "error") || Nonnull(*resource, "completed_at") ||
        Nonnull(*resource, "incomplete_details"))
      return false;
    if (type == "response.created") {
      if (i || (current != "queued" && current != "in_progress")) return false;
      queued = current == "queued";
    } else if (type == "response.queued") {
      if (i != 1 || !queued || current != "queued") return false;
    } else if (i != (queued ? 2u : 1u) || current != "in_progress" ||
               status == "queued") {
      return false;
    } else {
      running = true;
    }
  }
  return !expect_end && audio.Finished(receipt, status);
}

ObjectReply ReadPressure() {
  return Error(503, "response_read_memory_exhausted",
               "Insufficient memory to render stored response");
}

ReadFootprint ReadSize(const Json& snapshot, const std::vector<Json>& events,
                       const ResponsesReadPlan& plan, const Json* images) {
  ReadFootprint cost;
  cost.Add(snapshot);
  cost.OutputExtras(snapshot, images);
  if (!plan.stream) return cost;
  // Validation visits the entire journal even for a terminal cursor. Only
  // one event is rendered at a time. Only the suffix contributes SSE bytes.
  uint64_t scratch = 0;
  for (size_t i = 0; i < events.size(); ++i) {
    const auto& event = events[i];
    ReadFootprint frame;
    frame.Add(event);
    if (static_cast<int64_t>(i) > plan.starting_after) {
      const auto type = event.GetString("type");
      if (const auto* item = event.Find("item"))
        frame.ItemExtras(*item, images);
      if (const auto* value = event.Find("response")) {
        frame.OutputExtras(*value, images);
        if (detail::HttpResponseContext::LegacyStreamOutputText() &&
            Terminal(value->GetString("status"))) {
          if (const auto* output = value->GetArray("output"))
            frame.Add(*output);
        }
      }
      if (plan.obfuscation && type.ends_with(".delta")) frame.wire += 274;
      if (type == "response.function_call_arguments.done" &&
          detail::HttpResponseContext::LegacyFunctionArgumentName()) {
        const auto index = event.GetInt("output_index", -1);
        const auto& output = snapshot.GetArray("output")->array;
        if (index >= 0 && static_cast<size_t>(index) < output.size()) {
          if (const auto* name = output[index].Find("name")) frame.Add(*name);
        }
      }
      cost.wire += type.size() + 20 + frame.wire;
    }
    scratch = std::max(scratch, frame.tree);
  }
  cost.tree += scratch;
  return cost;
}

Json ViewResponse(Json response, const ItemViewOptions& view, const Json* web) {
  for (auto& item : Field(response, "output").array)
    item = ProjectStoredItem(item, view, StoredItemView::kInputList, web);
  return ResponsesWireValue(std::move(response));
}
Json ViewEvent(Json event, const ResponsesReadPlan& plan, const Json* web) {
  if (event.Has("response")) {
    auto& response = Field(event, "response");
    response = ViewResponse(std::move(response), plan.view, web);
  }
  if (event.Has("item"))
    Set(&event, "item",
        ResponsesWireValue(ProjectStoredItem(Field(event, "item"), plan.view,
                                             StoredItemView::kInputList, web)));
  if (std::find(plan.view.include.begin(), plan.view.include.end(),
                "message.output_text.logprobs") == plan.view.include.end()) {
    // The text delta/done event shape requires this array even when the
    // caller did not request probability contents. Other event types must
    // not acquire an unrelated field.
    if (event.Has("logprobs")) Set(&event, "logprobs", Array());
    if (auto* part = event.Find("part");
        part && part->GetString("type") == "output_text")
      Set(&Field(event, "part"), "logprobs", Array());
  }
  ProjectStreamOutputText(&event);
  ApplyDeltaObfuscation(&event, plan.obfuscation);
  return event;
}
struct StreamState {
  int64_t sequence = 0;
  static std::string ErrorEvent(void* owner, int, const std::string& message,
                                std::string_view code, std::string_view param) {
    auto& state = *static_cast<StreamState*>(owner);
    // This subscriber failed; the underlying response might still complete.
    const auto event = Object(
        {{"type", String("error")},
         {"sequence_number", Number(state.sequence)},
         {"code", String(std::string(code))},
         {"message", String(message)},
         {"param", param.empty() ? Json() : String(std::string(param))}});
    return "event: error\r\ndata: " + OutputJson(event) + "\r\n\r\n";
  }
};
}  // namespace

void NormalizeResponsesPostTarget(std::string_view method,
                                  std::string& target) {
  if (method != "POST" || !target.starts_with("/v1/responses")) return;
  const std::string_view raw = target;
  const auto separator = raw.find('?');
  if (separator == raw.npos) return;
  const auto path = raw.substr(0, separator);
  if (path != "/v1/responses" && path != "/v1/responses/compact" &&
      path != "/v1/responses/input_tokens")
    return;
  const auto query = ParseApplicationQuery(raw.substr(separator + 1));
  if (query.ok() && query.value.object.size() == 1 &&
      query.value.GetString("beta") == "true")
    target.resize(separator);
}

ObjectReply CheckResponseCreationRetry(const std::string& body,
                                       const ChatPlanConfig& config) {
  Json request;
  auto status = io::ParseJson(body, &request, true, kApplicationJsonLimits);
  if (!status)
    return Error(400, "invalid_json", "invalid JSON: " + status.message());
  ResponsesEnvelope envelope;
  ChatPlanError error;
  status = ParseResponsesEnvelope(request, config, &envelope, &error);
  if (!status) {
    auto reply = Error(error.http_status, error.code, status.message());
    reply.value = Object({{"param", String(error.param)}});
    return reply;
  }

  // Even store=false can enqueue a job, extend a conversation or execute
  // tools. Prompt expansion and prior turns can supply tool declarations.
  const auto* tools = request.Find("tools");
  if (!envelope.store && !envelope.background && !envelope.audio.enabled &&
      envelope.conversation_id.empty() &&
      envelope.previous_response_id.empty() && !Nonnull(request, "prompt") &&
      !Nonnull(request, "multi_agent") &&
      (!tools || (tools->IsArray() && tools->array.empty())))
    return {};
  return Error(409, "response_creation_outcome_unknown",
               "Response creation may already have run. Check the original "
               "response ID or conversation before resubmitting.");
}

ObjectReply PlanResponseCreationReceipt(
    ObjectStore& objects, const StateAccess& access, const std::string& body,
    const ChatPlanConfig& config, std::string_view key, bool sdk_retry,
    StoredWrite* write, std::string* replay_target) {
  replay_target->clear();
  *write = {};
  if (key.empty()) return Invalid("Missing Idempotency-Key", "Idempotency-Key");
  Json request;
  auto status = io::ParseJson(body, &request, true, kApplicationJsonLimits);
  if (!status)
    return Error(400, "invalid_json", "invalid JSON: " + status.message());
  const auto target = config.responses_multi_agent
                          ? "/v1/responses#multi_agent"
                          : "/v1/responses";
  auto prepared = write->Prepare(key, target, request);
  if (!prepared.ok()) return prepared;
  ResponsesEnvelope envelope;
  ChatPlanError error;
  status = ParseResponsesEnvelope(request, config, &envelope, &error);
  if (!status) {
    auto reply = Error(error.http_status, error.code, status.message());
    reply.value = Object({{"param", String(error.param)}});
    return reply;
  }
  if (!envelope.store)
    return Invalid("Idempotency-Key requires a stored Response", "store");
  auto receipt = write->Find(objects, access);
  if (!receipt) {
    if (!sdk_retry) return {};
    return StoredWriteReplay();
  }
  if (!receipt->ok()) return std::move(*receipt);
  const auto id = receipt->value.GetString("resource_id");
  const auto* items = receipt->value.GetArray("item_ids");
  if (!id.starts_with("resp_") || !ValidId(id) || !items ||
      !items->array.empty())
    return Error(503, "stored_write_receipt_invalid",
                 "Invalid Response creation receipt");

  // Reuse retrieval projection, stream resumption and memory admission.
  // The envelope canonicalizes include to a closed list of simple tokens.
  *replay_target = "/v1/responses/" + id + "?stream=" +
                   (envelope.stream ? "true" : "false");
  if (envelope.stream && !envelope.obfuscation)
    *replay_target += "&include_obfuscation=false";
  if (const auto* include = envelope.request.GetArray("include"))
    for (const auto& field : include->array)
      *replay_target += "&include[]=" + field.str;
  return {};
}

ObjectReply PlanResponsesRead(std::string_view method, std::string_view target,
                              std::string_view body, ResponsesReadPlan* plan) {
  *plan = {};
  constexpr std::string_view root = "/v1/responses";
  const auto separator = target.find('?');
  auto path = target.substr(0, separator);
  if (!IsResponsesTarget(path) || target.find('#') != target.npos)
    return Error(404, "route_not_found", "Response route not found");
  if (path == root || IsResponsesCompaction(path) || IsResponsesTokenCount(path))
    return Method("POST");
  path.remove_prefix(root.size() + 1);
  const auto end = path.find('/');
  plan->id = path.substr(0, end);
  if (!ValidId(plan->id))
    return Invalid("Invalid response identity", "response_id");
  const bool items = end != path.npos && path.substr(end) == "/input_items";
  const bool cancel = end != path.npos && path.substr(end) == "/cancel";
  if (end != path.npos && !items && !cancel)
    return Error(404, "route_not_found", "Response route not found");
  if (items && method != "GET") return Method("GET");
  if (cancel && method != "POST") return Method("POST");
  if (!items && !cancel && method != "GET" && method != "DELETE")
    return Method("GET, DELETE");
  if (!body.empty()) return Invalid("Request body is not allowed", "body");
  auto query = ParseApplicationQuery(
      separator == target.npos ? "" : target.substr(separator + 1));
  if (!query.ok()) return query;
  if (query.value.Has("beta")) {
    if (query.value.GetString("beta") != "true")
      return Invalid("Responses beta selector requires true", "beta");
    Remove(&query.value, "beta");
  }
  if (cancel) {
    if (!query.value.object.empty())
      return Invalid("Query is not allowed on cancellation", "query");
    plan->operation = ResponsesReadPlan::Operation::kCancel;
    return {};
  }
  if (method == "DELETE") {
    if (!query.value.object.empty())
      return Invalid("Query is not allowed on deletion", "query");
    plan->operation = ResponsesReadPlan::Operation::kDelete;
    return {};
  }
  ChatPlanError error;
  if (items) {
    plan->operation = ResponsesReadPlan::Operation::kInputItems;
    auto status = ParseItemViewOptions(query.value, &plan->view, &error);
    return status ? ObjectReply() : Invalid(status.message(), error.param);
  }
  auto status = InputFields(
      query.value,
      {"include", "include_obfuscation", "starting_after", "stream"},
      &error.param, "query");
  if (!status) return Invalid(status.message(), error.param);
  plan->stream = query.value.GetBool("stream", false);
  plan->obfuscation = query.value.GetBool("include_obfuscation", true);
  if (query.value.Has("starting_after")) {
    const auto after = query.value.GetInt("starting_after", -1);
    if (!plan->stream || after < 0)
      return Invalid("starting_after requires a nonnegative streaming cursor",
                     "starting_after");
    plan->starting_after = after;
  }
  auto includes = Object();
  if (query.value.Has("include"))
    Set(&includes, "include", Field(query.value, "include"));
  status = ParseItemViewOptions(includes, &plan->view, &error, false);
  return status ? ObjectReply() : Invalid(status.message(), error.param);
}

ObjectReply ReadResponsesState(ObjectStore& objects,
                               const ResponsesReadPlan& plan,
                               const StateAccess& access,
                               ResponsesReplay* replay,
                               OptionalMemoryLease* memory) {
  *replay = {};
  replay->last_sequence = plan.starting_after;
  if (plan.operation == ResponsesReadPlan::Operation::kCancel)
    return Error(500, "response_executor_required",
                 "Cancellation requires the execution owner");
  ResponsesState state(objects);
  if (plan.operation == ResponsesReadPlan::Operation::kDelete) {
    auto result = state.Erase(plan.id, access);
    if (result.ok())
      result.value = Object({{"id", String(plan.id)},
                             {"object", String("response.deleted")},
                             {"deleted", Boolean(true)}});
    return result;
  }
  auto stored = state.ReadRecord(plan.id, access);
  if (!stored.ok()) return stored;
  std::optional<OptionalMemoryLease> local;
  if (!memory) {
    if (auto budget = OptionalMemoryBudget::Service())
      memory = &local.emplace(budget);
  }
  const auto* web = stored.value.Find("web_content");
  const auto& include = plan.view.include;
  const auto* images = std::find(include.begin(), include.end(),
                                 "web_search_call.results") != include.end()
                           ? web
                           : nullptr;
  if (plan.operation == ResponsesReadPlan::Operation::kInputItems) {
    const auto admit = [&](std::span<const Json> rows) -> ObjectReply {
      if (memory && !ReadFootprint::Items(rows, images, true).Admit(*memory))
        return ReadPressure();
      return {};
    };
    return PageStoredItems(Field(stored.value, "history"), plan.view,
                           StoredItemView::kInputList, web, admit);
  }
  auto& snapshot = Field(stored.value, "response");
  auto& events = Field(stored.value, "events").array;
  if (plan.stream) {
    const auto* request = stored.value.Find("request");
    if (snapshot.GetBool("background") &&
        (!request || !request->GetBool("stream")))
      return Invalid("Background response was not created with stream=true",
                     "stream");
    if (Terminal(snapshot.GetString("status")) && events.empty())
      return Error(503, "response_events_unavailable",
                   "Original response events are not available");
  }
  if (memory && !ReadSize(snapshot, events, plan, images).Admit(*memory))
    return ReadPressure();
  if (plan.stream) {
    if (!ValidJournal(snapshot, events))
      return Error(503, "response_state_invalid",
                   "Retained events do not match stored response");
    if (!events.empty() &&
        plan.starting_after >= static_cast<int64_t>(events.size()))
      return Invalid("Cursor exceeds retained event sequence",
                     "starting_after");
  }
  auto response = ViewResponse(std::move(snapshot), plan.view, web);
  if (plan.stream) {
    ResponsesReplay pending;
    pending.last_sequence = plan.starting_after;
    pending.terminal = Terminal(response.GetString("status"));
    for (size_t i = 0; i < events.size(); ++i) {
      if (static_cast<int64_t>(i) <= plan.starting_after) continue;
      const auto type = events[i].GetString("type");
      auto view = ViewEvent(std::move(events[i]), plan, web);
      if (!ProjectFunctionArgumentName(&view, response))
        return Error(503, "response_state_invalid",
                     "Function argument event has no matching output item");
      const auto wire =
          "event: " + type + "\r\ndata: " + OutputJson(view) + "\r\n\r\n";
      constexpr size_t limit = 32 * 1024 * 1024;
      if (wire.size() > limit || pending.wire.size() > limit - wire.size())
        return Error(503, "response_replay_capacity",
                     "Response event view exceeds replay capacity");
      pending.wire += wire;
      pending.last_sequence = i;
    }
    *replay = std::move(pending);
  }
  ObjectReply result;
  result.value = std::move(response);
  return result;
}

void ServeResponsesState(int fd, ObjectStore& objects, std::string_view method,
                         std::string_view target, std::string_view body,
                         const StateAccess& access, ResponsesJobs* jobs) {
  auto* http = detail::HttpResponseContext::Current(fd);
  StreamState stream;
  ScopeExit clear_hooks([&] {
    if (http) http->SetResponsesStream(nullptr, nullptr, nullptr);
  });
  const auto send_error = [&](const ObjectReply& reply) {
    detail::SendError(fd, reply.http_status, reply.ClientMessage(), {},
                      reply.ClientCode(),
                      reply.value.GetString("param"),
                      reply.value.GetString("allow"));
  };
  try {
    ResponsesReadPlan plan;
    auto result = PlanResponsesRead(method, target, body, &plan);
    if (!result.ok()) {
      send_error(result);
      return;
    }
    if (plan.operation == ResponsesReadPlan::Operation::kCancel) {
      result = jobs ? jobs->Cancel(plan.id, access)
                    : Error(503, "background_unavailable",
                            "Background executor unavailable");
      if (!result.ok()) {
        detail::SendError(fd, result);
        return;
      }
      // Cancellation has already settled. Charge only the terminal reply,
      // never the wait for the owner or the act of signalling it.
      std::optional<OptionalMemoryLease> memory;
      if (auto budget = OptionalMemoryBudget::Service()) {
        memory.emplace(budget);
        if (!ReadSize(result.value, {}, plan, nullptr).Admit(*memory)) {
          const auto error = ReadPressure();
          detail::WriteOptions options{access.deadline};
          options.suppress_automatic_retry = true;
          detail::SendError(fd, error.http_status,
                            error.message + ". Retrieve the terminal response "
                                            "by ID when memory is available",
                            options, error.code);
          return;
        }
      }
      detail::SendSimple(
          fd, 200, "OK",
          OutputJson(ResponsesWireValue(std::move(result.value))),
          "application/json", {access.deadline});
      return;
    }
    if (plan.stream && http)
      http->SetResponsesStream(&StreamState::ErrorEvent, &stream,
                               &stream.sequence);
    bool started = false;
    auto heartbeat = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    for (;;) {
      if (access.cancelled && access.cancelled()) return;
      if (std::chrono::steady_clock::now() >= access.deadline) {
        send_error(Error(408, "response_stream_timeout",
                         "Response query deadline exceeded"));
        return;
      }
      {
        std::optional<OptionalMemoryLease> memory;
        if (auto budget = OptionalMemoryBudget::Service())
          memory.emplace(budget);
        ResponsesReplay replay;
        auto reply = ReadResponsesState(objects, plan, access, &replay,
                                        memory ? &*memory : nullptr);
        if (!reply.ok()) {
          send_error(reply);
          return;
        }
        if (!plan.stream) {
          detail::SendSimple(fd, 200, "OK", OutputJson(reply.value),
                             "application/json", {access.deadline});
          return;
        }
        if (!http) return;
        if (!started && !detail::BeginStreamingResponse(fd, http->State(),
                                                        {access.deadline}))
          return;
        started = true;
        if (!detail::WriteAll(fd, replay.wire, {access.deadline})) return;
        // Subscriber errors must not consume a durable resume position.
        stream.sequence = std::max<int64_t>(0, replay.last_sequence);
        plan.starting_after = replay.last_sequence;
        if (replay.terminal) {
          http->BeforeTerminal();
          // The entire retained terminal (or empty resume after it) has already
          // been written. Mark completion so the connection owner emits the
          // final HTTP chunk; kTerminal requires a subsequent successful write.
          *http->State() = detail::ResponseState::kComplete;
          return;
        }
      }  // Drop the snapshot, replay and reservation before waiting.
      if (std::chrono::steady_clock::now() >= heartbeat) {
        if (!detail::WriteAll(fd, ": keepalive\r\n\r\n", {access.deadline}))
          return;
        heartbeat = std::chrono::steady_clock::now() + std::chrono::seconds(5);
      }
      std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
  } catch (const std::bad_alloc&) {
    detail::SendExceptionResponse(
        fd, http ? *http->State() : detail::ResponseState::kUnsent,
        detail::ExceptionKind::kHostMemory);
  } catch (...) {
    detail::SendExceptionResponse(
        fd, http ? *http->State() : detail::ResponseState::kUnsent);
  }
}
}  // namespace q4t::server
