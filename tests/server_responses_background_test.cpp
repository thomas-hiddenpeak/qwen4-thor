#include "q4t/server/responses_execution.h"

#include <unistd.h>

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <thread>

#include "../src/server/object_protocol.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_api.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
Json Parse(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("background fixture JSON");
  return value;
}
bool Ok(const ObjectReply& reply) {
  if (!reply.ok())
    std::fprintf(stderr, "%s: %s\n", reply.code.c_str(), reply.message.c_str());
  return reply.ok();
}
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    const auto* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    const auto root = std::filesystem::absolute(
        output ? output : ".q4t-work/responses-background-cpu");
    std::filesystem::create_directories(root);
    auto directory = (root / "background-XXXXXX").string();
    if (!mkdtemp(directory.data())) throw std::runtime_error("background path");
    options.directory = directory + "/objects";
    options.restart_backoff_ms = 0;
  }
};
StateAccess Access(std::string scope = "client:cpu") {
  return {std::move(scope), Clock::now() + 5s, {}};
}
ChatPlanConfig Config() {
  ChatPlanConfig config;
  config.model = "cpu";
  return config;
}
ObjectReply Prepare(ResponsesExecution& run, std::string extra = "") {
  return run.Prepare(Parse(R"({"input":"question","background":true,
        "reasoning":{"effort":"none"})" +
                           extra + "}"),
                     Config(), Access(), 42, true);
}
ResponseDelta Text(std::string text) {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = std::move(text);
  return delta;
}
ObjectReply Stored(ObjectStore& objects, const std::string& id,
                   ObjectKind kind = ObjectKind::kResponse) {
  ObjectRequest request;
  request.scope = Access().scope;
  request.id = id;
  request.kind = kind;
  return objects.Execute(request, Clock::now() + 5s);
}
}  // namespace

Q4T_TEST(responses_background_queued_transition_is_durable_before_generation) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(Prepare(run)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(wire.find("response.queued") != wire.npos);
  Q4T_CHECK(wire.find("response.in_progress") == wire.npos);
  Q4T_CHECK(!run.Append(Text("must not run yet"), "null", &wire));
  Q4T_CHECK(!run.Finish(false, 0, {1, 0, 1, 0}, 43, &wire).ok());
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(run.Id(), Access())
                .value.GetString("status") == "queued");
  Q4T_CHECK(Ok(run.StartRunning(&wire)));
  Q4T_CHECK(wire.find("response.in_progress") != wire.npos);
  Q4T_CHECK(wire.find("\"sequence_number\":2") != wire.npos);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(run.Id(), Access())
                .value.GetString("status") == "in_progress");
  Q4T_CHECK(!run.StartRunning(&wire).ok());
  Q4T_CHECK(run.Append(Text("actual answer"), "null", &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {5, 0, 2, 0}, 43, &wire)));
  Q4T_CHECK(Ok(run.Cancel()));
  Q4T_CHECK(run.Output().Snapshot().GetString("status") == "completed");
  return true;
}

Q4T_TEST(responses_background_cancel_preserves_partial_without_tool_done) {
  for (const bool started : {false, true}) {
    Fixture f;
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(Prepare(run, R"(,"stream":true)")));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    if (started) {
      Q4T_CHECK(Ok(run.StartRunning(&wire)));
      ResponseDelta call;
      call.kind = ResponseDelta::Kind::kTool;
      call.tool_start = true;
      call.call = {0, "call_partial", "lookup", "{\"path\":"};
      Q4T_CHECK(run.Append(call, "null", &wire));
    }
    run.BindCancellation(Clock::now() - 1s, [] { return true; });
    Q4T_CHECK(Ok(run.Cancel()));
    const auto saved = Stored(objects, run.Id());
    Q4T_CHECK(Ok(saved));
    const auto* response = saved.value.Find("data")->Find("response");
    Q4T_CHECK(response->GetString("status") == "cancelled");
    Q4T_CHECK(response->Find("error")->IsNull());
    if (started)
      Q4T_CHECK(response->GetArray("output")->array[0].GetString("arguments") ==
                "{\"path\":");
    Q4T_CHECK(Ok(run.Cancel()) && Ok(run.CloseUnfinished()));
    Q4T_CHECK(Stored(objects, run.Id()).value.GetInt("revision") ==
              saved.value.GetInt("revision"));
    ResponsesReadPlan plan;
    plan.stream = true;
    plan.id = run.Id();
    ResponsesReplay replay;
    Q4T_CHECK(Ok(ReadResponsesState(objects, plan, Access(), &replay)));
    Q4T_CHECK(replay.terminal);
    for (const auto* forbidden : {"response.cancelled", "arguments.done",
                                  "response.completed", "response.failed"})
      Q4T_CHECK(replay.wire.find(forbidden) == replay.wire.npos);
  }
  return true;
}

Q4T_TEST(responses_background_store_false_has_temporary_polling_state) {
  for (const bool conversation : {false, true}) {
    Fixture f;
    ObjectStore objects(f.options);
    std::string extra = R"(,"store":false)";
    if (conversation) {
      auto created =
          ConversationState(objects).Create(Json(), Parse("[]"), Access());
      Q4T_CHECK(Ok(created));
      extra += ",\"conversation\":\"" + created.value.GetString("id") + '"';
    }
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(Prepare(run, extra)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
    Q4T_CHECK(run.Append(Text("answer"), "null", &wire));
    Q4T_CHECK(Ok(run.Finish(false, 0, {5, 0, 1, 0}, 43, &wire)));
    const auto saved = Stored(objects, run.Id());
    Q4T_CHECK(Ok(saved));
    const auto ttl =
        saved.value.GetInt("expires_at") - saved.value.GetInt("created_at");
    Q4T_CHECK(ttl >= 600 && ttl <= 601);
    const auto* response = saved.value.Find("data")->Find("response");
    Q4T_CHECK(!response->GetBool("store", true));
    const auto item =
        Stored(objects, response->GetArray("output")->array[0].GetString("id"),
               ObjectKind::kConversationItem);
    Q4T_CHECK(Ok(item));
    Q4T_CHECK(conversation ? item.value.GetInt("expires_at") == 0
                           : item.value.GetInt("expires_at") > 0);
  }
  return true;
}

Q4T_TEST(responses_background_active_retention_covers_execution_deadline) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(Prepare(run, R"(,"store":false)")));
  auto control =
      std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 20min);
  run.BindBackgroundControl(control);
  const auto deadline = run.ExecutionDeadlineAt();
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  auto saved = Stored(objects, run.Id());
  Q4T_CHECK(Ok(saved));
  Q4T_CHECK(saved.value.GetInt("expires_at") >= deadline + 600);
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreQueued(run.Id(), Config(), Access())));
  Q4T_CHECK(restored.ExecutionDeadlineAt() == deadline);
  restored.BindBackgroundControl(
      std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 24h));
  Q4T_CHECK(restored.ExecutionDeadlineAt() == deadline);
  Q4T_CHECK(Ok(restored.Cancel()));
  saved = Stored(objects, run.Id());
  Q4T_CHECK(Ok(saved));
  Q4T_CHECK(saved.value.GetInt("expires_at") <= std::time(nullptr) + 601);
  return true;
}

Q4T_TEST(responses_background_restream_requires_original_stream_opt_in) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(Prepare(run)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.Cancel()));
  ResponsesReadPlan plan;
  plan.id = run.Id();
  plan.stream = true;
  ResponsesReplay replay;
  const auto result = ReadResponsesState(objects, plan, Access(), &replay);
  Q4T_CHECK(result.http_status == 400 &&
            result.value.GetString("param") == "stream");
  Q4T_CHECK(replay.wire.empty());
  plan.stream = false;
  Q4T_CHECK(Ok(ReadResponsesState(objects, plan, Access(), &replay)));
  return true;
}

Q4T_TEST(
    responses_background_restore_queued_keeps_identity_and_resolved_history) {
  Fixture f;
  std::string id, history, original_events;
  {
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(Prepare(run)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    id = run.Id();
    const auto saved = Stored(objects, id);
    Q4T_CHECK(Ok(saved));
    history = OutputJson(*saved.value.Find("data")->Find("history"));
    original_events = OutputJson(*saved.value.Find("data")->Find("events"));
  }
  ObjectStore objects(f.options);
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreQueued(id, Config(), Access())));
  Q4T_CHECK(restored.Id() == id && restored.Begun());
  const auto unchanged = Stored(objects, id);
  Q4T_CHECK(OutputJson(*unchanged.value.Find("data")->Find("history")) ==
            history);
  Q4T_CHECK(OutputJson(*unchanged.value.Find("data")->Find("events")) ==
            original_events);
  Q4T_CHECK(unchanged.value.GetInt("revision") == 1);
  std::string wire;
  Q4T_CHECK(Ok(restored.StartRunning(&wire)));
  Q4T_CHECK(restored.Append(Text("resumed actual answer"), "null", &wire));
  Q4T_CHECK(Ok(restored.Finish(false, 0, {5, 0, 2, 0}, 43, &wire)));
  Q4T_CHECK(restored.Output().Snapshot().GetInt("created_at") == 42);
  return true;
}

Q4T_TEST(responses_background_interrupted_execution_fails_without_replay) {
  Fixture f;
  std::string id;
  {
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(Prepare(run, R"(,"stream":true)")));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
    Q4T_CHECK(run.Append(Text("actual partial"), "null", &wire));
    Q4T_CHECK(Ok(run.Checkpoint()));
    id = run.Id();
  }
  ObjectStore objects(f.options);
  ResponsesExecution rejected(objects);
  Q4T_CHECK(rejected.RestoreQueued(id, Config(), Access()).code ==
            "response_not_queued");
  ResponsesState state(objects);
  const auto recovered = state.Interrupt(id, Access(), "process_interrupted",
                                         "Generation process exited");
  Q4T_CHECK(Ok(recovered) && recovered.value.GetString("status") == "failed");
  Q4T_CHECK(recovered.value.GetArray("output")
                ->array[0]
                .GetArray("content")
                ->array[0]
                .GetString("text") == "actual partial");
  const auto revision = Stored(objects, id).value.GetInt("revision");
  Q4T_CHECK(Ok(state.Interrupt(id, Access(), "repeat", "must not replace")));
  Q4T_CHECK(Stored(objects, id).value.GetInt("revision") == revision);
  ResponsesReadPlan plan;
  plan.id = id;
  plan.stream = true;
  ResponsesReplay replay;
  Q4T_CHECK(Ok(ReadResponsesState(objects, plan, Access(), &replay)) &&
            replay.terminal);
  Q4T_CHECK(replay.wire.find("process_interrupted") != replay.wire.npos);
  Q4T_CHECK(replay.wire.find("response.completed") == replay.wire.npos);
  return true;
}

Q4T_TEST(
    responses_background_changed_conversation_does_not_block_failure_closure) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState conversations(objects);
  auto created = conversations.Create(Json(), Parse("[]"), Access());
  Q4T_CHECK(Ok(created));
  const auto conversation_id = created.value.GetString("id");
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(Prepare(run, ",\"conversation\":\"" + conversation_id + '"')));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(Ok(conversations.Update(conversation_id,
                                    Parse(R"({"topic":"new"})"), Access())));
  ResponsesExecution restored(objects);
  Q4T_CHECK(restored.RestoreQueued(run.Id(), Config(), Access()).code ==
            "conversation_revision_conflict");
  Q4T_CHECK(Ok(
      ResponsesState(objects).Interrupt(run.Id(), Access(), "history_changed",
                                        "Cannot resume changed conversation")));
  Q4T_CHECK(conversations.ListItems(conversation_id, {}, Access())
                .value.GetArray("data")
                ->array.empty());
  return true;
}

Q4T_TEST(responses_background_restoration_cannot_cross_authenticated_scope) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects), other(objects);
  Q4T_CHECK(Ok(Prepare(run)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(other.RestoreQueued(run.Id(), Config(), Access("client:other"))
                .http_status == 404);
  Q4T_CHECK(ResponsesState(objects)
                .Interrupt(run.Id(), Access("client:other"), "wrong", "wrong")
                .http_status == 404);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(run.Id(), Access())
                .value.GetString("status") == "queued");
  Q4T_CHECK(Ok(run.Cancel()));
  return true;
}

Q4T_TEST(responses_background_lost_start_receipt_never_starts_or_overwrites) {
  struct Reset {
    ~Reset() { ObjectWorkerEntryForTesting({}); }
  } reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-second-put-lost-ack");
  Fixture f;
  // The worker drops its second durable put reply. The first write and cold
  // worker startup use the normal store timeout.
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(Prepare(run)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  auto result = run.StartRunning(&wire);
  Q4T_CHECK(result.commit_unknown && run.CommitUnknown() && wire.empty());
  Q4T_CHECK(run.Output().Snapshot().GetString("status") == "queued");
  Q4T_CHECK(!run.Append(Text("never execute"), "null", &wire));
  Q4T_CHECK(!run.Cancel().ok() && Ok(run.CloseUnfinished()));
  const auto deadline = Clock::now() + 500ms;
  while (objects.Health().pending && Clock::now() < deadline)
    std::this_thread::sleep_for(1ms);
  Q4T_CHECK(ResponsesState(objects)
                .Retrieve(run.Id(), Access())
                .value.GetString("status") == "in_progress");
  return true;
}

Q4T_TEST(responses_background_batch_origin_survives_restart_without_rebinding) {
  Fixture f;
  std::string id;
  int64_t deadline = 0;
  {
    ObjectStore objects(f.options);
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(Prepare(run)) && run.BindRateDomain(ClientRateDomain::kBatch));
    auto control =
        std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 5s);
    run.BindBackgroundControl(control);
    deadline = run.ExecutionDeadlineAt();
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) &&
              !run.BindRateDomain(ClientRateDomain::kOnline));
    id = run.Id();
    const auto stored = Stored(objects, id);
    Q4T_CHECK(Ok(stored) && stored.value.Find("data")
                                    ->Find("continuation")
                                    ->GetString("rate_domain") == "batch");
  }
  ObjectStore objects(f.options);
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreQueued(id, Config(), Access())) &&
            restored.RateDomain() == ClientRateDomain::kBatch &&
            restored.ExecutionDeadlineAt() == deadline &&
            !restored.BindRateDomain(ClientRateDomain::kOnline));
  Q4T_CHECK(Ok(restored.Cancel()));
  return true;
}

Q4T_TEST(responses_background_legacy_origin_and_unknown_domain_are_strict) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(Prepare(run, R"(,"metadata":{"rate_domain":"batch"})")));
  Q4T_CHECK(run.RateDomain() == ClientRateDomain::kOnline);
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  const auto change = [&](bool legacy) {
    const auto stored = Stored(objects, run.Id());
    if (!stored.ok()) return stored;
    ObjectRequest request;
    request.operation = ObjectOperation::kPut;
    request.kind = ObjectKind::kResponse;
    request.id = run.Id();
    request.scope = Access().scope;
    request.data = *stored.value.Find("data");
    request.expected_revision = stored.value.GetInt("revision");
    request.created_at = stored.value.GetInt("created_at");
    request.expires_at = stored.value.GetInt("expires_at");
    auto& continuation = object_detail::Field(request.data, "continuation");
    if (legacy) {
      std::erase_if(continuation.object, [](const auto& field) {
        return field.first == "rate_domain";
      });
    } else {
      object_detail::Set(&continuation, "rate_domain",
                         object_detail::String("unconfirmed"));
    }
    return objects.Execute(request, Access().deadline);
  };
  Q4T_CHECK(Ok(change(false)));
  ResponsesExecution bad(objects);
  Q4T_CHECK(bad.RestoreQueued(run.Id(), Config(), Access()).code ==
            "response_state_invalid");
  Q4T_CHECK(Ok(change(true)));
  ResponsesExecution legacy(objects);
  Q4T_CHECK(Ok(legacy.RestoreQueued(run.Id(), Config(), Access())) &&
            legacy.RateDomain() == ClientRateDomain::kOnline);
  Q4T_CHECK(Ok(legacy.Cancel()));
  return true;
}

namespace {
Json Turns(const char* context = "current_turn") {
  return Parse(R"({"background":true,"reasoning":{"effort":"none","context":")" +
               std::string(context) + R"("},"input":[
    {"role":"user","content":"old task"},
    {"type":"reasoning","id":"rs_z","summary":[],
     "content":[{"type":"reasoning_text","text":"old thinking"}]},
    {"type":"reasoning","id":"rs_empty","summary":[]},
    {"type":"reasoning","id":"rs_a","summary":[
       {"type":"summary_text","text":"old summary"}],
     "content":[{"type":"reasoning_text","text":"old detail"}]},
    {"role":"assistant","content":"old answer"},
    {"role":"user","content":"current task"},
    {"type":"reasoning","id":"rs_active","summary":[
       {"type":"summary_text","text":"still active"}]}]})");
}
}  // namespace

Q4T_TEST(responses_background_turn_receipt_follows_model_and_queue) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Turns(), Config(), Access(), 42, true)));
  const auto messages = OutputJson(run.Generation().generation_request);
  Q4T_CHECK(messages.find("old thinking") == messages.npos);
  Q4T_CHECK(messages.find("old summary") == messages.npos);
  Q4T_CHECK(messages.find("still active") != messages.npos);
  Q4T_CHECK(run.Generation().input.items.array.size() == 7);
  const auto queued = run.PublicResponse();
  const auto* list = queued.GetArray("input_transformations");
  Q4T_CHECK(list && list->array.size() == 2);
  Q4T_CHECK(list->array[0].GetString("id") == "rs_z");
  Q4T_CHECK(list->array[1].GetString("id") == "rs_a");
  for (const auto& change : list->array) {
    Q4T_CHECK(change.object.size() == 4);
    Q4T_CHECK(change.GetString("type") == "reasoning");
    Q4T_CHECK(change.GetString("action") == "removed");
    Q4T_CHECK(change.GetString("reason") == "turn_boundary");
  }
  const auto receipt = OutputJson(*list);
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(wire.find(receipt) != wire.npos &&
            wire.find(receipt) != wire.rfind(receipt));
  Q4T_CHECK(wire.find("old thinking") == wire.npos);
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreQueued(run.Id(), Config(), Access())));
  Q4T_CHECK(Ok(restored.StartRunning(&wire)) && wire.find(receipt) != wire.npos);
  Q4T_CHECK(restored.Append(Text("answer"), "null", &wire));
  Q4T_CHECK(Ok(restored.Finish(false, 0, {5, 0, 2, 0}, 43, &wire)));
  Q4T_CHECK(wire.find(receipt) != wire.npos);
  const auto saved = ResponsesState(objects).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(saved) && saved.value.Has("input_transformations"));
  Q4T_CHECK(OutputJson(*saved.value.Find("input_transformations")) == receipt);
  Q4T_CHECK(!ResponsesState(objects)
                 .Retrieve(run.Id(), Access("client:other"))
                 .ok());
  return true;
}

Q4T_TEST(responses_background_turn_receipt_only_for_actual_removals) {
  Fixture f;
  ObjectStore objects(f.options);
  for (const auto* context : {"all_turns", "auto", "current_turn"}) {
    auto request = Turns(context);
    if (std::string_view(context) == "current_turn")
      object_detail::Field(request, "input").array.resize(5);
    ResponsesExecution run(objects);
    Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42, true)));
    Q4T_CHECK(!run.PublicResponse().Has("input_transformations"));
    const auto messages = OutputJson(run.Generation().generation_request);
    Q4T_CHECK(messages.find("old thinking") != messages.npos);
  }
  return true;
}

Q4T_TEST(responses_background_turn_receipt_recovery_checks_provenance) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesExecution run(objects);
  Q4T_CHECK(Ok(run.Prepare(Turns(), Config(), Access(), 42, true)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  const auto write = [&](bool events_only, bool legacy) {
    const auto stored = Stored(objects, run.Id());
    if (!stored.ok()) return stored;
    ObjectRequest request;
    request.operation = ObjectOperation::kPut;
    request.kind = ObjectKind::kResponse;
    request.id = run.Id();
    request.scope = Access().scope;
    request.data = *stored.value.Find("data");
    request.expected_revision = stored.value.GetInt("revision");
    request.created_at = stored.value.GetInt("created_at");
    request.expires_at = stored.value.GetInt("expires_at");
    const auto change = [&](Json& resource) {
      if (legacy) {
        std::erase_if(resource.object, [](const auto& field) {
          return field.first == "input_transformations";
        });
      } else {
        auto& list = object_detail::Field(resource, "input_transformations");
        object_detail::Set(&list.array.at(0), "id",
                           object_detail::String("rs_unrelated"));
      }
    };
    if (!events_only) change(object_detail::Field(request.data, "response"));
    for (auto& event : object_detail::Field(request.data, "events").array)
      change(object_detail::Field(event, "response"));
    return objects.Execute(request, Access().deadline);
  };
  for (const bool events_only : {true, false}) {
    Q4T_CHECK(Ok(write(events_only, false)));
    ResponsesExecution bad(objects);
    Q4T_CHECK(bad.RestoreQueued(run.Id(), Config(), Access()).code ==
              "response_state_invalid");
    Q4T_CHECK(!bad.Prepared() && !bad.Begun());
  }
  Q4T_CHECK(Ok(write(false, true)));
  ResponsesExecution old(objects);
  Q4T_CHECK(Ok(old.RestoreQueued(run.Id(), Config(), Access())));
  Q4T_CHECK(Ok(old.StartRunning(&wire)));
  Q4T_CHECK(!old.PublicResponse().Has("input_transformations"));
  Q4T_CHECK(wire.find("input_transformations") == wire.npos);
  Q4T_CHECK(Ok(old.Cancel()));
  return true;
}
