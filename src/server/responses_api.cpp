#include "q4t/server/responses_api.h"

#include <algorithm>
#include <ctime>
#include <thread>

#include "object_protocol.h"
#include "q4t/server/application_query.h"
#include "q4t/server/http_response.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/responses_jobs.h"
#include "q4t/server/responses_output.h"

namespace q4t::server {
void ServeBackgroundResponse(int fd, ObjectStore& objects, ResponsesJobs& jobs,
                             const io::Json& request,
                             const ChatPlanConfig& config,
                             const StateAccess& access) {
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Allowed()) {
    detail::SendError(fd, 503, "Background identity unavailable", {},
                      "object_scope_unavailable");
    return;
  }
  auto run = std::make_unique<ResponsesExecution>(objects, &jobs, true);
  auto result = run->Prepare(request, config, access, std::time(nullptr), true);
  if (!result.ok()) {
    detail::SendError(fd, result.http_status, result.ClientMessage(), {},
                      result.ClientCode(),
                      result.value.GetString("param"));
    return;
  }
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
  return type == "function_call" || type == "custom_tool_call";
}

// SDKs can expose arguments.done before the response terminal. Bind each
// fragment to its durable output without assembling a second argument string.
struct ItemProgress {
  enum class Phase { kMissing, kOpen, kArgumentsDone, kClosed };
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
    if (type.ends_with(".delta")) {
      const auto* part = event.Find("delta");
      if (!part || !part->IsString() ||
          !text.substr(bytes).starts_with(part->str))
        return false;
      bytes += part->str.size();
      return true;
    }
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
  if (!item && type != "response.function_call_arguments.delta" &&
      type != "response.function_call_arguments.done" &&
      type != "response.custom_tool_call_input.delta" &&
      type != "response.custom_tool_call_input.done")
    return true;
  const auto* index = event.Find("output_index");
  if (!index || !IsInputInteger(*index) || index->AsInt(-1) < 0 ||
      static_cast<size_t>(index->AsInt()) >= output.size())
    return false;
  const size_t i = index->AsInt();
  auto& progress = items[i];
  const auto& expected = output[i];
  const auto* frame = event.Find("item");
  if (item && (!frame || !frame->IsObject())) return false;
  if (ClientCall(expected)) return progress.AcceptCall(type, event, expected);
  if (!item || frame->GetString("type") != expected.GetString("type") ||
      frame->GetString("id") != expected.GetString("id"))
    return false;
  if (type == "response.output_item.added") {
    if (progress.phase != ItemProgress::Phase::kMissing) return false;
    progress.phase = ItemProgress::Phase::kOpen;
    return true;
  }
  if (progress.phase != ItemProgress::Phase::kOpen) return false;
  progress.phase = ItemProgress::Phase::kClosed;
  return SameValue(ResponsesWireValue(*frame), ResponsesWireValue(expected));
}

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
      if (!running || event.Has("response") ||
          !CheckOutputEvent(type, event, output, items))
        return false;
      continue;
    }
    const auto* resource = event.Find("response");
    if (!resource || resource->GetString("object") != "response" ||
        resource->GetString("id") != id || !resource->GetArray("output"))
      return false;
    const auto current = resource->GetString("status");
    if (end) {
      if (current != status || type != "response." + status) return false;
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
    // Start and StartRunning publish before any output, including resumed
    // queued work. A progress snapshot cannot itself deliver a tool call.
    if (!resource->GetArray("output")->array.empty() ||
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
  return !expect_end;
}

Json ViewResponse(Json response, const ItemViewOptions& view, const Json* web) {
  for (auto& item : Field(response, "output").array)
    item = ProjectStoredItem(item, view, StoredItemView::kInputList, web);
  return ResponsesWireValue(std::move(response));
}
Json ViewEvent(Json event, const ResponsesReadPlan& plan, const Json* web) {
  if (event.Has("response"))
    Set(&event, "response",
        ViewResponse(Field(event, "response"), plan.view, web));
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
                               ResponsesReplay* replay) {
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
  const auto* web = stored.value.Find("web_content");
  if (plan.operation == ResponsesReadPlan::Operation::kInputItems)
    return PageStoredItems(Field(stored.value, "history"), plan.view,
                           StoredItemView::kInputList, web);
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
      if (result.ok())
        detail::SendSimple(
            fd, 200, "OK",
            OutputJson(ResponsesWireValue(std::move(result.value))),
            "application/json", {access.deadline});
      else
        send_error(result);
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
      ResponsesReplay replay;
      result = ReadResponsesState(objects, plan, access, &replay);
      if (!result.ok()) {
        send_error(result);
        return;
      }
      if (!plan.stream) {
        detail::SendSimple(fd, 200, "OK", OutputJson(result.value),
                           "application/json", {access.deadline});
        return;
      }
      if (!http) return;
      if (!started &&
          !detail::BeginStreamingResponse(fd, http->State(), {access.deadline}))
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
