#include "q4t/server/responses_execution.h"

#include <sys/socket.h>
#include <unistd.h>

#include <cstdlib>
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <thread>

#include "q4t/server/conversation_state.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_api.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/test.h"
#include "support/object_worker.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
Json Parse(const std::string& raw) {
  Json value;
  if (!q4t::io::ParseJson(raw, &value, true))
    throw std::runtime_error("execution fixture JSON");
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
    const char* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    auto root = std::filesystem::absolute(
        output ? output : ".q4t-work/responses-execution-cpu");
    std::filesystem::create_directories(root);
    auto name = (root / "response-execution-XXXXXX").string();
    if (!mkdtemp(name.data()))
      throw std::runtime_error("execution fixture path");
    options.directory = name + "/objects";
    options.restart_backoff_ms = 0;
  }
};
StateAccess Access() { return {"client:cpu", Clock::now() + 5s, {}}; }
ChatPlanConfig Config() {
  ChatPlanConfig value;
  value.model = "cpu";
  return value;
}
bool Prepare(ResponsesExecution* run, std::string suffix = "") {
  return Ok(run->Prepare(
      Parse(R"({"input":"question","reasoning":{"effort":"none"})" + suffix +
            "}"),
      Config(), Access(), 42));
}
ResponseDelta Text(std::string text) {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = std::move(text);
  return delta;
}
Json ModerationReport(bool flagged) {
  ModerationPlan plan;
  plan.model = "cpu";
  plan.text = true;
  Json result;
  const auto status = ParseModerationResult(
      flagged ? R"({"scores":[0,0,0,0,0,0,0,0,0,0,0,0.9,0]})"
              : R"({"scores":[0,0,0,0,0,0,0,0,0,0,0,0.1,0]})",
      plan, 0.5, &result);
  if (!status) throw std::runtime_error(status.message());
  return result;
}
}  // namespace

Q4T_TEST(responses_custom_agent_name_routes_by_declared_type) {
  for (bool enabled : {false, true}) {
    for (bool allowed : {false, true}) {
      Fixture fixture;
      ObjectStore store(fixture.options);
      auto config = Config();
      config.structured = true;
      config.responses_multi_agent = true;
      auto request = Parse(R"({
        "input":"query project","reasoning":{"effort":"none"},
        "tools":[{"type":"custom","name":"multi_agent_list_agents"}]})");
      if (enabled)
        request.object.emplace_back("multi_agent",
                                    Parse(R"({"enabled":true})"));
      const auto selection = allowed
          ? R"({"type":"allowed_tools","mode":"required","tools":[
                 {"type":"custom","name":"multi_agent_list_agents"}]})"
          : R"({"type":"custom","name":"multi_agent_list_agents"})";
      request.object.emplace_back("tool_choice", Parse(selection));
      ResponsesExecution run(store);
      Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
      std::string wire;
      Q4T_CHECK(Ok(run.Begin(&wire)));
      ResponseDelta delta;
      delta.kind = ResponseDelta::Kind::kTool;
      delta.call = {0, "call_docs", "multi_agent_list_agents", "read ", true};
      Q4T_CHECK(run.Append(delta, {}, &wire));
      Q4T_CHECK(!run.PendingAgents());
      Q4T_CHECK(wire.contains("response.output_item.added"));
      Q4T_CHECK(wire.contains("response.custom_tool_call_input.delta"));
      delta.tool_start = false;
      delta.call = {0, "", "", "title", true};
      Q4T_CHECK(run.Append(delta, {}, &wire));
      Q4T_CHECK(wire.contains("response.custom_tool_call_input.delta"));
      Q4T_CHECK(!run.PendingAgents());
      Q4T_CHECK(Ok(run.Checkpoint()));
      Q4T_CHECK(Ok(run.Finish(false, 1, {8, 0, 3, 0}, 43, &wire)));
      ResponsesReadPlan read;
      read.id = run.Id();
      read.stream = true;
      read.obfuscation = false;
      ResponsesReplay replay;
      Q4T_CHECK(Ok(ReadResponsesState(store, read, Access(), &replay)));
      Q4T_CHECK(replay.wire.contains("response.custom_tool_call_input.done"));
      Q4T_CHECK(!replay.wire.contains("multi_agent_call"));
      auto saved = ResponsesState(store).Retrieve(run.Id(), Access());
      Q4T_CHECK(Ok(saved));
      const auto* items = saved.value.GetArray("output");
      Q4T_CHECK(items && items->array.size() == 1);
      const auto& item = items->array.front();
      Q4T_CHECK(item.GetString("type") == "custom_tool_call");
      Q4T_CHECK(item.GetString("name") == "multi_agent_list_agents");
      Q4T_CHECK(item.GetString("call_id") == "call_docs");
      Q4T_CHECK(item.GetString("input") == "read title");
      auto body = Parse(R"({"input":[{"type":"custom_tool_call_output",
        "call_id":"call_docs","output":"version_794"}]})");
      body.object.emplace_back("previous_response_id",
                               Parse('"' + run.Id() + '"'));
      ResponsesExecution next(store);
      Q4T_CHECK(Ok(next.Prepare(body, config, Access(), 44)));
      const auto prompt = OutputJson(next.Generation().input.messages);
      Q4T_CHECK(prompt.contains("read title") &&
                prompt.contains("version_794"));
    }
  }
  return true;
}

Q4T_TEST(responses_custom_agent_name_rejects_conflicting_call_types) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto config = Config();
  config.structured = true;
  config.responses_multi_agent = true;
  const auto hosted = Parse(R"({"input":"delegate",
    "multi_agent":{"enabled":true}})");
  const auto custom = Parse(R"({"input":"query project",
    "multi_agent":{"enabled":true},
    "tools":[{"type":"custom","name":"multi_agent_list_agents"}],
    "tool_choice":{"type":"custom","name":"multi_agent_list_agents"}})");
  for (bool as_custom : {false, true}) {
    ResponsesExecution run(store);
    Q4T_CHECK(
        Ok(run.Prepare(as_custom ? hosted : custom, config, Access(), 42)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.call = {0, "call_docs", "multi_agent_list_agents", "{}", as_custom};
    Q4T_CHECK(!run.Append(delta, {}, &wire));
    Q4T_CHECK(!run.PendingAgents());
    Q4T_CHECK(run.PublicResponse().GetArray("output")->array.empty());
  }
  return true;
}

Q4T_TEST(responses_hosted_agents_dispatch_to_child_and_return_owned_events) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto config = Config();
  config.responses_multi_agent = true;
  ResponsesExecution run(store);
  const auto request = Parse(R"({"input":"Delegate to a worker","multi_agent":{"enabled":true,"max_concurrent_subagents":1}})");
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
  Q4T_CHECK(run.Generation().generation_request.GetArray("tools")->array.size() == 6);
  std::string wire, published;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_spawn", "multi_agent_spawn_agent", R"({"name":"reader","task":"read data"})"};
  Q4T_CHECK(run.Append(delta, {}, &wire));
  delta.call = {1, "call_wait", "multi_agent_wait_agent", R"({"target":"root/reader"})"};
  Q4T_CHECK(run.Append(delta, {}, &wire));
  int turns = 0;
  const auto step = [&](const ResponsesAgentTree::Turn& turn, bool, Json* message, bool* ok) {
    if (turn.name != "root/reader" || turn.messages.array.front().GetString("content") != "read data")
      throw std::runtime_error("Wrong child turn");
    ++turns;
    *message = Parse(R"({"role":"assistant","content":"37"})");
    *ok = true;
    return ObjectReply{};
  };
  Q4T_CHECK(Ok(run.RunAgents(2, step, [&](const std::string& part) {
    published += part;
    return true;
  })));
  Q4T_CHECK(turns == 1 && !run.PendingAgents());
  Q4T_CHECK(published.find("event: response.output_text.delta") != std::string::npos);
  auto items = run.PublicResponse().GetArray("output")->array;
  Q4T_CHECK(items.size() == 5 && items[3].GetString("type") == "message");
  Q4T_CHECK(items[3].Find("agent")->GetString("agent_name") == "root/reader");
  const auto& returned = items.back().GetArray("output")->array.front();
  Q4T_CHECK(Parse(returned.GetString("text")).GetString("output") == "37");
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(20, config, {}, &next)));
  Q4T_CHECK(run.Append(Text("37"), {}, &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {40, 0, 21, 0}, 43, &wire)));
  Q4T_CHECK(Ok(ResponsesState(store).Retrieve(run.Id(), Access())));
  // The child speaks between the wait action and its matching result.
  // The persisted turn and the replayable inputs keep the original order.
  const auto previous =
      Parse(R"({"model":"cpu","previous_response_id":")" + run.Id() +
            R"(","input":"What did the reader find?"})");
  ResponsesExecution followup(store);
  Q4T_CHECK(Ok(followup.Prepare(previous, config, Access(), 44)));
  const auto& plan = followup.Generation().input;
  Q4T_CHECK(plan.items.array.size() == 8);
  const auto& stored = run.Output().Snapshot().GetArray("output")->array;
  Q4T_CHECK(stored.size() == 6);
  for (size_t i = 0; i < stored.size(); ++i) {
    const auto& replayed = plan.items.array[i + 1];
    Q4T_CHECK(OutputJson(stored[i]) == OutputJson(replayed));
    if (i < items.size())
      Q4T_CHECK(OutputJson(items[i]) ==
                OutputJson(ResponsesWireValue(replayed)));
  }
  Q4T_CHECK(OutputJson(plan.messages).find("[Agent message]") ==
            std::string::npos);
  Q4T_CHECK(OutputJson(plan.messages).find("call_wait") != std::string::npos);

  ResponsesExecution compact(store, nullptr, false, true);
  Q4T_CHECK(Ok(compact.Prepare(previous, config, Access(), 45)));
  Q4T_CHECK(Ok(compact.SelectCompaction(600, config)));
  Q4T_CHECK(compact.Compaction().compacted_items == 6);
  Q4T_CHECK(Ok(compact.Begin(&wire)) && Ok(compact.StartCompaction(&wire)));
  auto measure = [](const ResponsesGenerationPlan&, size_t* n, ChatPlanError*) {
    *n = 80;
    return q4t::Status();
  };
  Q4T_CHECK(Ok(compact.CompleteCompaction("Reader found 37.", 8, config,
                                          measure, &wire)));
  Q4T_CHECK(Ok(compact.Finish(false, 0, {600, 0, 8, 0}, 46, &wire)));
  auto replay = Parse(R"({"model":"cpu"})");
  replay.object.emplace_back("input",
                             *Parse(compact.ResultJson()).Find("output"));
  ResponsesExecution resumed(store);
  Q4T_CHECK(Ok(resumed.Prepare(replay, config, Access(), 47)));
  Q4T_CHECK(
      OutputJson(resumed.Generation().input.items).find("Reader found 37.") !=
      std::string::npos);
  return true;
}

namespace {
// Spending the last tool slot drains the child immediately. There is no
// wait receipt separating that child's message from the parent's next delta.
bool CheckParentAfterChild(bool refused, bool truncated) {
  Fixture fixture;
  std::string id;
  const auto field = refused ? "refusal" : "text";
  {
    ObjectStore store(fixture.options);
    auto config = Config();
    config.responses_multi_agent = true;
    ResponsesExecution run(store);
    const auto request = Parse(R"({"input":"Delegate","stream":true,
      "max_tool_calls":1,"multi_agent":{"enabled":true}})");
    Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
    id = run.Id();
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.call = {0, "call_spawn", "multi_agent_spawn_agent",
                  R"({"name":"reader","task":"read data"})"};
    Q4T_CHECK(run.Append(delta, {}, &wire));
    const auto step = [&](const auto&, bool, Json* message, bool* ok) {
      *message = Parse(refused ? R"({"role":"assistant","refusal":"child"})"
                               : R"({"role":"assistant","content":"child"})");
      *ok = true;
      return ObjectReply{};
    };
    Q4T_CHECK(Ok(run.RunAgents(1, step, {})));
    auto prior = run.PublicResponse();
    auto& output = prior.GetArray("output")->array;
    Q4T_CHECK(!output.empty() && output.back().GetString("type") == "message");
    Q4T_CHECK(output.back().Has("agent") &&
              output.back().GetString("status") == "completed");
    ResponsesGenerationPlan next;
    Q4T_CHECK(Ok(run.ContinueFileSearch(12, config, {}, &next)));
    auto answer = Text("par");
    if (refused) answer.kind = ResponseDelta::Kind::kRefusal;
    Q4T_CHECK(run.Append(answer, {}, &wire));
    Q4T_CHECK(wire.find("response.output_item.added") != wire.npos);
    answer.text = "ent";
    Q4T_CHECK(run.Append(answer, {}, &wire));
    Q4T_CHECK(wire.find("response.output_item.added") == wire.npos);
    Q4T_CHECK(run.Output().SpeechTranscript() == "parent");
    Q4T_CHECK(Ok(run.Finish(truncated, 0, {40, 0, 20, 0}, 43, &wire)));
    auto finished = run.PublicResponse();
    const auto& items = finished.GetArray("output")->array;
    Q4T_CHECK(items.size() == output.size() + 1);
    Q4T_CHECK(OutputJson(items[output.size() - 1]) ==
              OutputJson(output.back()));
    Q4T_CHECK(!items.back().Has("agent") &&
              items.back().GetString("id") != output.back().GetString("id"));
    Q4T_CHECK(items.back().GetString("status") ==
              (truncated ? "incomplete" : "completed"));
  }
  ObjectStore reopened(fixture.options);
  ResponsesReadPlan plan;
  Q4T_CHECK(Ok(PlanResponsesRead("GET", "/v1/responses/" + id + "?stream=true",
                                 "", &plan)));
  ResponsesReplay replay;
  auto saved = ReadResponsesState(reopened, plan, Access(), &replay);
  Q4T_CHECK(Ok(saved) && replay.terminal);
  const auto& items = saved.value.GetArray("output")->array;
  Q4T_CHECK(items.size() >= 2);
  const auto value = [field](const Json& item) {
    return item.GetArray("content")->array.at(0).GetString(field);
  };
  Q4T_CHECK(value(items[items.size() - 2]) == "child");
  Q4T_CHECK(value(items.back()) == "parent");
  return true;
}
}  // namespace

Q4T_TEST(responses_parent_text_after_drained_child_keeps_separate_items) {
  return CheckParentAfterChild(false, false);
}

Q4T_TEST(responses_parent_refusal_cannot_extend_closed_child_refusal) {
  return CheckParentAfterChild(true, false);
}

Q4T_TEST(responses_truncated_parent_cannot_change_completed_child) {
  return CheckParentAfterChild(false, true);
}

namespace {
enum class ChildScores { kValid, kMissing, kExtraCandidate };

bool CheckAgentScores(int top, bool completed,
                      ChildScores mode = ChildScores::kValid) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto config = Config();
  config.responses_multi_agent = true;
  ResponsesExecution run(store);
  const auto request = Parse(
      R"({"input":"Delegate","stream":true,"max_tool_calls":1,
          "multi_agent":{"enabled":true},)" +
      std::string(top ? R"("top_logprobs":1})"
                      : R"("include":["message.output_text.logprobs"]})"));
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_spawn", "multi_agent_spawn_agent",
                R"({"name":"reader","task":"read data"})"};
  Q4T_CHECK(run.Append(delta, {}, &wire));
  const auto scores = Parse(
      R"([{"token":"z","bytes":[122],"logprob":-0.25,"top_logprobs":)" +
      std::string(top || mode == ChildScores::kExtraCandidate
                      ? R"([{"token":"a","bytes":[97],"logprob":-2}]}])"
                      : R"([]}])"));
  Json child = Parse("{}");
  const auto step = [&](const auto& turn, bool tools, Json* message, bool* ok) {
    run.ConfigureAgentModelStep(turn, tools, &child);
    *message = Parse(R"({"role":"assistant","content":"z"})");
    *ok = completed;
    ObjectReply reply;
    if (mode != ChildScores::kMissing) reply.value = scores;
    return reply;
  };
  const auto result = run.RunAgents(1, step, {});
  if (mode != ChildScores::kValid) {
    Q4T_CHECK(!result.ok() && result.code == "agent_output_invalid");
    const auto snapshot = run.PublicResponse();
    for (const auto& item : snapshot.GetArray("output")->array)
      Q4T_CHECK(item.GetString("type") != "message");
    return true;
  }
  Q4T_CHECK(Ok(result));
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(12, config, {}, &next)));
  Q4T_CHECK(OutputJson(next.generation_request).find("\"logprob\":") ==
            std::string::npos);
  Q4T_CHECK(run.Append(Text("y"),
                       R"({"content":[{"token":"y","bytes":[121],
                           "logprob":-0.5,"top_logprobs":[]}]})",
                       &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {40, 0, 20, 0}, 43, &wire)));
  Q4T_CHECK(child.GetBool("logprobs") &&
            child.GetInt("top_logprobs", -1) == top);
  for (bool visible : {false, true}) {
    auto path = "/v1/responses/" + run.Id() + "?stream=true";
    if (visible) path += "&include%5B%5D=message.output_text.logprobs";
    ResponsesReadPlan plan;
    Q4T_CHECK(Ok(PlanResponsesRead("GET", path, "", &plan)));
    ResponsesReplay replay;
    auto saved = ReadResponsesState(store, plan, Access(), &replay);
    Q4T_CHECK(Ok(saved) && replay.terminal);
    const auto& items = saved.value.GetArray("output")->array;
    Q4T_CHECK(items.size() >= 2);
    const auto& agent = items[items.size() - 2];
    Q4T_CHECK(agent.Has("agent") && !items.back().Has("agent"));
    Q4T_CHECK(agent.GetString("status") ==
              (completed ? "completed" : "incomplete"));
    const auto& part = agent.GetArray("content")->array.front();
    Q4T_CHECK(part.GetArray("logprobs") &&
              OutputJson(*part.Find("logprobs")) ==
                  (visible ? OutputJson(scores) : "[]"));
    Q4T_CHECK((replay.wire.find("\"logprob\":-0.25") != replay.wire.npos) ==
              visible);
  }
  return true;
}
}  // namespace

Q4T_TEST(responses_child_scores_follow_include_and_keep_own_bytes) {
  return CheckAgentScores(0, true);
}

Q4T_TEST(responses_truncated_child_preserves_requested_top_logprobs) {
  return CheckAgentScores(1, false);
}

Q4T_TEST(responses_scored_child_requires_actual_rows_before_publication) {
  return CheckAgentScores(0, true, ChildScores::kMissing);
}

Q4T_TEST(responses_scored_child_rejects_unrequested_candidates) {
  return CheckAgentScores(0, true, ChildScores::kExtraCandidate);
}

Q4T_TEST(responses_hosted_agents_interrupt_and_send_before_child_generation) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto config = Config();
  config.responses_multi_agent = true;
  ResponsesExecution run(store);
  Q4T_CHECK(Ok(run.Prepare(Parse(R"({"input":"delegate","multi_agent":{"enabled":true}})"),
                          config, Access(), 42)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  int turns = 0, sequence = 0;
  const auto step = [&](const ResponsesAgentTree::Turn& turn, bool, Json* message, bool* ok) {
    if (turn.messages.array.size() != 3 ||
        turn.messages.array[1].GetString("content") != "new task" ||
        turn.messages.array[2].GetString("content") != "new value")
      throw std::runtime_error("Stale child prompt");
    ++turns;
    *message = Parse(R"({"role":"assistant","content":"new value"})");
    *ok = true;
    return ObjectReply{};
  };
  const auto round = [&](std::string name, std::string arguments) {
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.call = {0, "call_" + std::to_string(++sequence), "multi_agent_" + name, arguments};
    if (!run.Append(delta, {}, &wire) || !Ok(run.RunAgents(1, step, {}))) return false;
    ResponsesGenerationPlan next;
    return Ok(run.ContinueFileSearch(sequence, config, {}, &next));
  };
  Q4T_CHECK(round("spawn_agent", R"({"name":"reader","task":"first"})"));
  Q4T_CHECK(run.QueuedAgents() && turns == 0);
  Q4T_CHECK(round("interrupt_agent", R"({"target":"root/reader"})"));
  Q4T_CHECK(!run.QueuedAgents() && turns == 0);
  Q4T_CHECK(round("followup_task", R"({"target":"root/reader","task":"new task"})"));
  Q4T_CHECK(run.QueuedAgents() && turns == 0);
  Q4T_CHECK(round("send_message", R"({"target":"root/reader","message":"new value"})"));
  Q4T_CHECK(!run.QueuedAgents() && turns == 1);
  Q4T_CHECK(round("list_agents", "{}"));
  Q4T_CHECK(round("wait_agent", R"({"target":"root/reader"})"));
  const auto snapshot = run.PublicResponse();
  const auto& last = snapshot.GetArray("output")->array.back();
  Q4T_CHECK(Parse(last.GetArray("output")->array[0].GetString("text")).GetString("output") == "new value");
  Q4T_CHECK(turns == 1);
  return true;
}

Q4T_TEST(responses_hosted_agents_keep_selection_and_budget_after_queue_recovery) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto selected = Config();
  selected.responses_multi_agent = true;
  const auto request = Parse(R"({"model":"cpu","input":"delegate","background":true,
    "multi_agent":{"enabled":true},"max_tool_calls":1})");
  ResponsesExecution original(store), thawed(store), resumed(store);
  Q4T_CHECK(Ok(original.Prepare(request, selected, Access(), 42, true)));
  Json frozen;
  Q4T_CHECK(Ok(original.FreezeInputs(&frozen)));
  Q4T_CHECK(Ok(thawed.RestoreInputs(frozen, Config(), Access(), 43)));
  Q4T_CHECK(thawed.Generation().generation_request.GetArray("tools")->array.size() == 6);
  std::string wire;
  Q4T_CHECK(Ok(original.Begin(&wire)));
  Q4T_CHECK(Ok(resumed.RestoreQueued(original.Id(), Config(), Access())));
  Q4T_CHECK(Ok(resumed.StartRunning(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "first", "multi_agent_spawn_agent", R"({"name":"a","task":"read"})"};
  Q4T_CHECK(resumed.Append(delta, {}, &wire));
  int turns = 0;
  auto step = [&](const ResponsesAgentTree::Turn&, bool allow_tools, Json* message, bool* complete) {
    if (allow_tools) throw std::runtime_error("Child replenished exhausted tool budget");
    ++turns;
    *message = Parse(R"({"role":"assistant","content":"partial"})");
    *complete = false;
    return ObjectReply{};
  };
  Q4T_CHECK(Ok(resumed.RunAgents(1, step, {})) && turns == 1);
  const auto response = resumed.PublicResponse();
  Q4T_CHECK(response.GetArray("output")->array.back().GetString("status") == "incomplete");
  Q4T_CHECK(!resumed.RunAgents(1, step, {}).ok() && turns == 1);
  return true;
}

Q4T_TEST(responses_multi_agent_history_survives_frozen_and_queued_restore) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  const auto request = Parse(R"({"model":"cpu","background":true,"input":[
    {"role":"user","content":"List the workers."},
    {"type":"multi_agent_call","action":"list_agents","arguments":"{}",
     "call_id":"ac","agent":{"agent_name":"root"}},
    {"type":"multi_agent_call_output","action":"list_agents","call_id":"ac",
     "output":[{"type":"output_text","text":"worker-one"}]},
    {"role":"user","content":"How many workers were returned?"}]})");
  auto config = Config();
  config.responses_multi_agent = true;
  ResponsesExecution source(store);
  Q4T_CHECK(Ok(source.Prepare(request, config, Access(), 42, true)));
  Json frozen;
  Q4T_CHECK(Ok(source.FreezeInputs(&frozen)));
  Q4T_CHECK(frozen.GetBool("multi_agent_beta"));
  ResponsesExecution thawed(store);
  Q4T_CHECK(Ok(thawed.RestoreInputs(frozen, Config(), Access(), 43)));
  std::string wire;
  Q4T_CHECK(Ok(source.Begin(&wire)));
  ResponsesExecution queued(store);
  Q4T_CHECK(Ok(queued.RestoreQueued(source.Id(), Config(), Access())));
  return true;
}

Q4T_TEST(responses_invalid_envelope_fails_before_prompt_state_lookup) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  for (const auto& [field, param] :
       std::vector<std::pair<std::string, std::string>>{
           {R"("input":null)", "input"},
           {R"("input":{})", "input"},
           {R"("user":42)", "user"},
           {R"("prompt_cache_options":null)", "prompt_cache_options"},
           {R"("reasoning":{"mode":null})", "reasoning.mode"},
           {R"("text":null)", "text"},
           {R"("unknown_option":true)", "unknown_option"}}) {
    ResponsesExecution run(store);
    const auto reply = run.Prepare(
        Parse(R"({"prompt":{"id":"prompt_missing"},"instructions":"Answer",)" +
              field + '}'),
        Config(), Access(), 42);
    Q4T_CHECK(reply.http_status == 400 &&
              reply.value.GetString("param") == param);
  }
  ResponsesExecution valid(store);
  Q4T_CHECK(valid.Prepare(Parse(R"({"prompt":{"id":"prompt_missing"}})"),
                           Config(), Access(), 42)
                .http_status == 404);
  return true;
}

Q4T_TEST(responses_service_tiers_report_actual_execution_mode) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  for (const auto* tier :
       {"auto", "default", "flex", "scale", "priority", "fast", "ultrafast"}) {
    ResponsesExecution run(store);
    Q4T_CHECK(Prepare(&run, std::string(R"(,"store":false,"service_tier":")") +
                               tier + '"'));
    Q4T_CHECK(run.Envelope().request.GetString("service_tier") == tier);
    Q4T_CHECK(run.Output().Snapshot().GetString("service_tier") == "default");
  }
  return true;
}

Q4T_TEST(responses_moderation_hold_hides_sse_checkpoint_and_background_replay) {
  for (const bool background : {false, true}) {
    Fixture fixture;
    ObjectStore store(fixture.options);
    ResponsesExecution run(store);
    const auto request = Parse(
        std::string(R"({"input":"question","background":)") +
        (background ? "true" : "false") +
        R"(,"stream":true,"stream_options":{"include_obfuscation":false}})");
    Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42, background)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    if (background) Q4T_CHECK(Ok(run.StartRunning(&wire)));
    Q4T_CHECK(Ok(run.HoldUnreviewedOutput()));
    Q4T_CHECK(run.Append(Text("PRIVATE_UNREVIEWED_OUTPUT"), "null", &wire));
    Q4T_CHECK(wire.empty() && Ok(run.Checkpoint()));
    auto stored = ResponsesState(store).Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(stored) && stored.value.GetArray("output")->array.empty());
    ResponsesReadPlan read;
    read.id = run.Id();
    read.stream = true;
    read.obfuscation = false;
    ResponsesReplay replay;
    Q4T_CHECK(Ok(ReadResponsesState(store, read, Access(), &replay)));
    Q4T_CHECK(!replay.terminal &&
              replay.wire.find("PRIVATE_UNREVIEWED_OUTPUT") ==
                  replay.wire.npos);
    Q4T_CHECK(run.Finish(false, 0, {20, 0, 4, 0}, 43, &wire).code ==
              "moderation_review_pending");
    Q4T_CHECK(run.PublishReviewedOutput(ModerationReport(true), &wire).code ==
              "moderation_not_approved");
    Q4T_CHECK(wire.empty() && run.OutputHeld());
    Q4T_CHECK(Ok(run.PublishReviewedOutput(ModerationReport(false), &wire)));
    Q4T_CHECK(wire.find("PRIVATE_UNREVIEWED_OUTPUT") != wire.npos &&
              !run.OutputHeld());
    Q4T_CHECK(Ok(run.Finish(false, 0, {20, 0, 4, 0}, 43, &wire)));
    stored = ResponsesState(store).Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(stored) && stored.value.GetString("status") == "completed" &&
              OutputJson(stored.value).find("PRIVATE_UNREVIEWED_OUTPUT") !=
                  std::string::npos);
  }
  return true;
}

Q4T_TEST(responses_moderation_cancel_and_errors_discard_all_private_prefixes) {
  for (const bool cancel : {false, true}) {
    Fixture fixture;
    ObjectStore store(fixture.options);
    ResponsesExecution run(store);
    if (cancel)
      Q4T_CHECK(Ok(run.Prepare(
          Parse(R"({"input":"question","background":true})"), Config(),
          Access(), 42, true)));
    else
      Q4T_CHECK(Prepare(&run));
    ResponsesExecution::ObserveUsage(&run, ActualUsage{7, 2, 1, 1, 0});
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    if (cancel) Q4T_CHECK(Ok(run.StartRunning(&wire)));
    Q4T_CHECK(Ok(run.HoldUnreviewedOutput()));
    const std::string private_text = "PRIVATE_PREFIX" + std::string(65536, 'x');
    Q4T_CHECK(run.Append(Text(private_text), "null", &wire) && wire.empty());
    if (cancel) {
      Q4T_CHECK(Ok(run.Cancel()));
    } else {
      wire = ResponsesExecution::RenderStreamError(
          &run, 503, "Classifier unavailable", "moderation_failed",
          "moderation");
      Q4T_CHECK(wire.find("PRIVATE_PREFIX") == wire.npos &&
                wire.find("response.output_text.delta") == wire.npos);
      Q4T_CHECK(Ok(run.CloseUnfinished()));
    }
    const auto record = ResponsesState(store).ReadRecord(run.Id(), Access());
    Q4T_CHECK(Ok(record) &&
              OutputJson(record.value).find("PRIVATE_PREFIX") ==
                  std::string::npos &&
              record.value.Find("response")->GetString("status") ==
                  (cancel ? "cancelled" : "failed"));
    Q4T_CHECK(
        record.value.Find("response")->Find("usage")->GetInt("total_tokens") ==
        9);
    Q4T_CHECK(!run.OutputHeld());
  }
  return true;
}

Q4T_TEST(responses_moderation_rejects_fake_approval_and_late_hold) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution held(store), late(store);
  Q4T_CHECK(Prepare(&held) && Prepare(&late));
  std::string wire;
  Q4T_CHECK(Ok(held.Begin(&wire)) && Ok(held.HoldUnreviewedOutput()));
  Q4T_CHECK(held.Append(Text("private text"), "null", &wire));
  Q4T_CHECK(
      held.PublishReviewedOutput(
              Parse(R"({"type":"moderation_result","flagged":false})"), &wire)
          .code == "moderation_not_approved");
  Q4T_CHECK(held.OutputHeld() && wire.empty() && Ok(held.CloseUnfinished()));
  Q4T_CHECK(Ok(late.Begin(&wire)) &&
            late.Append(Text("public"), "null", &wire));
  Q4T_CHECK(late.HoldUnreviewedOutput().code == "moderation_hold_invalid");
  Q4T_CHECK(Ok(late.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_moderation_lost_approval_receipt_cannot_leak_or_replay) {
  struct Reset {
    ~Reset() { ObjectWorkerEntryForTesting({}); }
  } reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-second-put-lost-ack");
  Fixture fixture;
  // The worker deliberately loses the second Put receipt. Its first Put and
  // cold startup use the default deadline, not an unrelated 100 ms race.
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.HoldUnreviewedOutput()));
  Q4T_CHECK(run.Append(Text("PRIVATE_UNKNOWN_RECEIPT"), "null", &wire));
  Q4T_CHECK(!run.PublishReviewedOutput(ModerationReport(false), &wire).ok());
  Q4T_CHECK(run.CommitUnknown() && run.OutputHeld() && wire.empty());
  wire = ResponsesExecution::RenderStreamError(
      &run, 503, "Review checkpoint receipt unavailable",
      "object_transport_error", "");
  Q4T_CHECK(wire.find("PRIVATE_UNKNOWN_RECEIPT") == wire.npos &&
            wire.find("object_commit_unknown") != wire.npos &&
            wire.find("response.completed") == wire.npos &&
            wire.find("response.failed") == wire.npos);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_moderation_filtered_terminal_retains_usage_without_content) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(
      &run,
      R"(,"stream":true,"stream_options":{"include_obfuscation":false})"));
  std::string wire, all;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  all += wire;
  Q4T_CHECK(Ok(run.HoldUnreviewedOutput()));
  Q4T_CHECK(run.Append(Text("PRIVATE_BLOCKED"), "null", &wire) && wire.empty());
  auto results = Parse(R"({"input":null,"output":null})");
  results.object[0].second = ModerationReport(false);
  results.object[1].second = ModerationReport(true);
  Q4T_CHECK(run.SetModerationResults(results, {100, 40, 2}));
  run.DiscardUnreviewedOutput();
  Q4T_CHECK(Ok(run.Finish(true, 0, {80, 0, 13, 0}, 43, &wire, true)));
  all += wire;
  const auto& output = run.Output().Snapshot();
  Q4T_CHECK(output.GetArray("output")->array.empty() &&
            output.Find("incomplete_details")->GetString("reason") ==
                "content_filter" &&
            output.Find("moderation")->Find("output")->GetBool("flagged"));
  Q4T_CHECK(output.Find("usage")->GetInt("total_tokens") == 93 &&
            output.Find("q4t_moderation_usage")->GetInt("total_tokens") ==
                140 &&
            all.find("PRIVATE_BLOCKED") == all.npos);
  if (const char* directory = std::getenv("Q4T_TEST_OUTPUT_DIR")) {
    std::ofstream(std::filesystem::path(directory) /
                  "moderation-block.json.wire")
        << run.Output().Json();
    std::ofstream(std::filesystem::path(directory) /
                  "moderation-block.sse.wire")
        << all;
  }
  return true;
}

Q4T_TEST(responses_pro_persists_reasoning_mode_usage_and_original_input) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  const auto request = Parse(R"({"input":"17+25?","store":true,"stream":true,
    "stream_options":{"include_obfuscation":false},
    "reasoning":{"mode":"pro","effort":"none"}})");
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
  std::string wire, all;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  all += wire;
  auto note = Text("Checked addition: 17 + 25 = 42.");
  note.kind = ResponseDelta::Kind::kReasoning;
  Q4T_CHECK(run.Append(note, "null", &wire));
  all += wire;
  Q4T_CHECK(run.Append(Text("42"), "null", &wire));
  all += wire;
  Q4T_CHECK(Ok(run.Finish(false, 0, {140, 0, 12, 9}, 43, &wire)));
  all += wire;
  const auto record = ResponsesState(store).ReadRecord(run.Id(), Access());
  Q4T_CHECK(Ok(record));
  Q4T_CHECK(OutputJson(*record.value.Find("response")) == run.Output().Json());
  const auto& output = run.Output().Snapshot();
  Q4T_CHECK(output.Find("reasoning")->GetString("mode") == "pro" &&
            output.Find("reasoning")->GetString("effort") == "none");
  Q4T_CHECK(output.Find("usage")->GetInt("total_tokens") == 152 &&
            output.Find("usage")->Find("output_tokens_details")
                    ->GetInt("reasoning_tokens") == 9);
  Q4T_CHECK(OutputJson(*record.value.Find("own_input")).find("Checked addition")
                == std::string::npos);
  Q4T_CHECK(output.GetArray("output")->array.size() == 2 &&
            all.find("response.reasoning_text.delta") != std::string::npos);
  if (const char* directory = std::getenv("Q4T_TEST_OUTPUT_DIR")) {
    std::ofstream(std::filesystem::path(directory) / "pro.json.wire")
        << run.Output().Json();
    std::ofstream(std::filesystem::path(directory) / "pro.sse.wire") << all;
  }
  return true;
}

Q4T_TEST(responses_pro_queued_restore_cancel_and_no_started_replay) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution queued(store);
  const auto request = Parse(R"({"input":"17+25?","background":true,
    "reasoning":{"mode":"pro","effort":"none"}})");
  Q4T_CHECK(Ok(queued.Prepare(request, Config(), Access(), 42, true)));
  std::string wire;
  Q4T_CHECK(Ok(queued.Begin(&wire)));
  ResponsesExecution restored(store);
  Q4T_CHECK(Ok(restored.RestoreQueued(queued.Id(), Config(), Access())));
  Q4T_CHECK(restored.Envelope().reasoning_mode == "pro");
  Q4T_CHECK(Ok(restored.StartRunning(&wire)));
  auto note = Text("Partial actual working note");
  note.kind = ResponseDelta::Kind::kReasoning;
  Q4T_CHECK(restored.Append(note, "null", &wire));
  Q4T_CHECK(Ok(restored.Checkpoint()));
  Q4T_CHECK(Ok(restored.Cancel()));
  const auto record = ResponsesState(store).Retrieve(queued.Id(), Access());
  Q4T_CHECK(Ok(record) && record.value.GetString("status") == "cancelled");
  Q4T_CHECK(record.value.Find("reasoning")->GetString("mode") == "pro" &&
            OutputJson(*record.value.GetArray("output"))
                    .find("Partial actual working note") != std::string::npos);
  ResponsesExecution again(store);
  Q4T_CHECK(again.RestoreQueued(queued.Id(), Config(), Access()).code ==
              "response_not_queued");
  return true;
}

Q4T_TEST(responses_cache_prewarm_empty_output_usage_and_diagnostics_persist) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  const auto request = Parse(R"({"input":"prefix","store":true,
    "prompt_cache_key":"customer","reasoning":{"effort":"none"},
    "prompt_cache_options":{"prewarm":true,"ttl":"12h"}})");
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
  Q4T_CHECK(run.Envelope().cache.prewarm);
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  run.CacheDiagnostics(Parse(R"({"type":"unavailable"})"));
  Q4T_CHECK(Ok(run.Finish(false, 0, {1400, 0, 0, 0, 1300}, 43, &wire)));
  const auto& snapshot = run.Output().Snapshot();
  Q4T_CHECK(snapshot.GetString("status") == "completed" &&
            snapshot.GetArray("output")->array.empty());
  Q4T_CHECK(snapshot.Find("usage")->GetInt("output_tokens") == 0 &&
            snapshot.Find("usage")->Find("input_tokens_details")
                ->GetInt("cache_write_tokens") == 1300);
  Q4T_CHECK(snapshot.Find("prompt_cache_options")->GetString("ttl") == "12h" &&
            !snapshot.Find("prompt_cache_options")->Has("prewarm"));
  const auto record = ResponsesState(store).ReadRecord(run.Id(), Access());
  Q4T_CHECK(Ok(record));
  Q4T_CHECK(OutputJson(*record.value.Find("response")) == run.Output().Json());
  const auto& terminal = record.value.GetArray("events")->array.back();
  Q4T_CHECK(terminal.GetString("type") == "response.completed" &&
            OutputJson(*terminal.Find("response")) == run.Output().Json());
  Q4T_CHECK(wire.find("output_item.added") == wire.npos);
  // Inspect the actual C++ terminal against the separately generated SDK
  // schema; the Python check does not manufacture missing output properties.
  if (const char* output = std::getenv("Q4T_TEST_OUTPUT_DIR")) {
    std::ofstream(std::filesystem::path(output) / "cache-prewarm.json.wire")
        << run.Output().Json();
    std::ofstream(std::filesystem::path(output) / "cache-prewarm.sse.wire")
        << wire;
  }
  return true;
}

Q4T_TEST(responses_cache_usage_cannot_double_count_reads_and_writes) {
  ObjectStoreOptions options;
  options.directory = "invalid";
  ObjectStore store(options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run, R"(,"store":false,"prompt_cache_options":{"mode":"explicit"})"));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(!run.Finish(false, 0, {1400, 1000, 0, 0, 500}, 43, &wire).ok());
  Q4T_CHECK(!run.Finished() && wire.empty());
  Q4T_CHECK(Ok(run.Finish(false, 0, {1400, 1000, 0, 0, 400}, 43, &wire)));
  Q4T_CHECK(store.Health().workers_started == 0);
  return true;
}

namespace {
Json ContextRequest(bool background = false) {
  auto request =
      Parse(R"({"input":[{"role":"user","content":")" + std::string(2000, 'x') +
            R"("},{"role":"assistant","content":")" + std::string(2000, 'y') +
            R"("},{"role":"user","content":"current question"}],
    "truncation":"auto","reasoning":{"effort":"none"},
    "stream":true,"stream_options":{"include_obfuscation":false}})");
  request.object.emplace_back("background",
                              Parse(background ? "true" : "false"));
  return request;
}
q4t::Status ContextMeasure(const ResponsesGenerationPlan& candidate,
                           ChatPlanError* failure) {
  const auto& request = candidate.chat.Request(candidate.generation_request);
  std::string prompt;
  std::vector<VisionItem> media;
  auto status = PrepareChatPrompt(request, candidate.chat.constraints, &prompt,
                                  &media, &failure->param, &failure->code);
  if (!status) return status;
  auto config = Config();
  config.max_len = 1024;
  std::vector<uint32_t> tokens;
  ChatPromptBudget budget;
  return EncodeChatPrompt(
      request, config, prompt,
      [](std::string_view value, std::vector<uint32_t>* out) {
        out->assign(value.begin(), value.end());
        return q4t::Status();
      },
      &tokens, &budget, failure);
}
}  // namespace

Q4T_TEST(responses_context_execution_keeps_stored_history_and_input_items) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Ok(run.Prepare(ContextRequest(), Config(), Access(), 42)));
  const auto history = OutputJson(run.Generation().input.items);
  const auto identity = run.Id();
  Q4T_CHECK(Ok(run.FitContext(Config(), ContextMeasure)));
  Q4T_CHECK(run.Generation().truncated_items == 2 && run.Id() == identity);
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(run.Append(Text("42"), "null", &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {7, 0, 2, 0}, 43, &wire)));
  const auto saved = ResponsesState(store).ReadRecord(identity, Access());
  Q4T_CHECK(Ok(saved));
  Q4T_CHECK(OutputJson(*saved.value.Find("history")) == history);
  Q4T_CHECK(OutputJson(*saved.value.Find("own_input")) == history);
  ResponsesReadPlan read;
  Q4T_CHECK(Ok(PlanResponsesRead(
      "GET", "/v1/responses/" + identity + "/input_items?order=asc", "",
      &read)));
  ResponsesReplay replay;
  const auto input = ReadResponsesState(store, read, Access(), &replay);
  Q4T_CHECK(Ok(input) && OutputJson(*input.value.Find("data")) == history);
  // A subsequent turn resolves full durable history, including dropped items.
  ResponsesExecution next(store);
  Q4T_CHECK(
      Ok(next.Prepare(Parse(R"({"input":"followup","previous_response_id":")" +
                            identity + R"(","truncation":"auto"})"),
                      Config(), Access(), 44)));
  Q4T_CHECK(next.Generation().input.items.array.size() == 5);
  Q4T_CHECK(OutputJson(next.Generation().input.items.array[0]) ==
            OutputJson(Parse(history).array[0]));
  Q4T_CHECK(Ok(next.FitContext(Config(), ContextMeasure)));
  return true;
}

Q4T_TEST(responses_context_background_restore_keeps_events_and_history) {
  Fixture f;
  std::string id, history, events;
  {
    ObjectStore store(f.options);
    ResponsesExecution run(store);
    Q4T_CHECK(
        Ok(run.Prepare(ContextRequest(true), Config(), Access(), 42, true)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    id = run.Id();
    const auto saved = ResponsesState(store).ReadRecord(id, Access());
    Q4T_CHECK(Ok(saved));
    history = OutputJson(*saved.value.Find("history"));
    events = OutputJson(*saved.value.Find("events"));
  }
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Ok(run.RestoreQueued(id, Config(), Access())));
  std::string wire;
  Q4T_CHECK(Ok(run.StartRunning(&wire)));
  Q4T_CHECK(Ok(run.FitContext(Config(), ContextMeasure)));
  Q4T_CHECK(run.Generation().truncated_items == 2 && run.Id() == id);
  Q4T_CHECK(run.Output().Snapshot().GetInt("created_at") == 42);
  const auto running = ResponsesState(store).ReadRecord(id, Access());
  Q4T_CHECK(Ok(running) &&
            OutputJson(*running.value.Find("history")) == history);
  const auto prefix = Parse(events);
  for (size_t i = 0; i < prefix.array.size(); ++i)
    Q4T_CHECK(OutputJson(running.value.GetArray("events")->array[i]) ==
              OutputJson(prefix.array[i]));
  Q4T_CHECK(run.Append(Text("answer"), "null", &wire));
  Q4T_CHECK(!run.FitContext(Config(), ContextMeasure).ok());
  Q4T_CHECK(Ok(run.Finish(false, 0, {9, 0, 1, 0}, 43, &wire)));
  const auto done = ResponsesState(store).ReadRecord(id, Access());
  Q4T_CHECK(Ok(done) && OutputJson(*done.value.Find("history")) == history);
  const auto* ordered = done.value.GetArray("events");
  Q4T_CHECK(ordered &&
            ordered->array.back().GetString("type") == "response.completed");
  for (size_t i = 0; i < ordered->array.size(); ++i)
    Q4T_CHECK(ordered->array[i].GetInt("sequence_number") ==
              static_cast<int64_t>(i));
  return true;
}

Q4T_TEST(responses_context_deadline_cancel_and_missing_measurement_are_atomic) {
  ObjectStoreOptions options;
  options.directory = "invalid";
  ObjectStore store(options);
  for (const bool expire : {false, true}) {
    ResponsesExecution run(store);
    auto request = ContextRequest();
    request.object.emplace_back("store", Parse("false"));
    Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
    const auto original = OutputJson(run.Generation().input.items);
    Q4T_CHECK(run.FitContext(Config(), {}).code ==
              "response_executor_unavailable");
    bool stop = false;
    run.BindCancellation(expire ? Clock::now() - 1s : Clock::now() + 5s,
                         [&] { return stop; });
    int checks = 0;
    const auto failure =
        run.FitContext(Config(), [&](const auto& candidate, auto* error) {
          if (++checks == 2) {
            stop = true;
            return q4t::Status();
          }
          return ContextMeasure(candidate, error);
        });
    Q4T_CHECK(failure.http_status == (expire ? 408 : 499));
    Q4T_CHECK(checks == (expire ? 0 : 2));
    Q4T_CHECK(OutputJson(run.Generation().input.items) == original);
    Q4T_CHECK(!run.Begun() && run.Generation().truncated_items == 0);
  }
  Q4T_CHECK(store.Health().workers_started == 0);
  return true;
}

Q4T_TEST(responses_summary_checkpoint_replay_and_followup_keep_derived_item) {
  for (const bool background : {false, true}) {
    Fixture fixture;
    ObjectStore store(fixture.options);
    ResponsesExecution run(store);
    auto request = Parse(R"({"input":"17 plus 25", "stream":true,
      "reasoning":{"effort":"low","summary":"concise"}})");
    request.object.emplace_back("background",
                                Parse(background ? "true" : "false"));
    Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42, background)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    if (background) Q4T_CHECK(Ok(run.StartRunning(&wire)));
    auto reasoning = Text("17 + 25 = 42. Check addition.");
    reasoning.kind = ResponseDelta::Kind::kReasoning;
    Q4T_CHECK(run.Append(reasoning, "null", &wire));
    Q4T_CHECK(run.Append(Text("42"), "null", &wire));
    Q4T_CHECK(run.AppendSummary("Added the values", &wire));
    Q4T_CHECK(Ok(run.Checkpoint()));
    ResponsesReadPlan read;
    read.id = run.Id();
    read.stream = true;
    read.obfuscation = false;
    ResponsesReplay prefix;
    Q4T_CHECK(Ok(ReadResponsesState(store, read, Access(), &prefix)));
    Q4T_CHECK(!prefix.terminal &&
              prefix.wire.find("reasoning_summary_text.delta") !=
                  prefix.wire.npos);
    Q4T_CHECK(prefix.wire.find("response.completed") == prefix.wire.npos);
    Q4T_CHECK(run.AppendSummary(" and checked the result.", &wire));
    Q4T_CHECK(Ok(run.Finish(false, 0, {43, 0, 16, 10}, 43, &wire)));
    read.starting_after = prefix.last_sequence;
    ResponsesReplay tail;
    Q4T_CHECK(Ok(ReadResponsesState(store, read, Access(), &tail)));
    Q4T_CHECK(tail.terminal &&
              tail.wire.find("reasoning_summary_part.done") != tail.wire.npos);
    const auto stored = ResponsesState(store).Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(stored));
    const auto& item = stored.value.GetArray("output")->array.back();
    Q4T_CHECK(!item.Has("content") &&
              item.GetArray("summary")->array[0].GetString("text") ==
                  "Added the values and checked the result.");
    ResponsesExecution next(store);
    Q4T_CHECK(Ok(
        next.Prepare(Parse(R"({"input":"continue","previous_response_id":")" +
                           run.Id() + R"("})"),
                     Config(), Access(), 44)));
    Q4T_CHECK(
        OutputJson(next.Generation().input.items).find(item.GetString("id")) !=
        std::string::npos);
  }
  return true;
}

Q4T_TEST(
    responses_summary_checkpoint_failure_preserves_prefix_without_success) {
  struct Reset {
    ~Reset() { ObjectWorkerEntryForTesting({}); }
  } reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-second-put-lost-ack");
  Fixture fixture;
  // The worker deliberately loses the second Put receipt. Its first Put and
  // cold startup use the default deadline, not an unrelated 100 ms race.
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  const auto next = *run.Sequence();
  Q4T_CHECK(!run.AppendSummary(std::string(65536, 's'), &wire));
  Q4T_CHECK(run.CommitUnknown() && wire.empty());
  const auto failed = ResponsesExecution::RenderStreamError(
      &run, 503, "missing receipt", "object_transport_error", "");
  Q4T_CHECK(failed.find("reasoning_summary_text.delta") != failed.npos &&
            failed.find("object_commit_unknown") != failed.npos &&
            failed.find("response.completed") == failed.npos &&
            failed.find("summary_text.done") == failed.npos);
  size_t begin = 0;
  int64_t sequence = next;
  while ((begin = failed.find("data: ", begin)) != failed.npos) {
    const auto end = failed.find("\r\n", begin);
    Q4T_CHECK(Parse(failed.substr(begin + 6, end - begin - 6))
                  .GetInt("sequence_number") == sequence++);
    begin = end;
  }
  Q4T_CHECK(sequence == next + 4);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_execution_stateless_does_not_depend_on_storage) {
  ObjectStoreOptions options;
  options.directory = "invalid";
  ObjectStore store(options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run, R"(,"store":false)"));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && wire.find("response.created") != wire.npos);
  Q4T_CHECK(run.Append(Text("actual "), "null", &wire));
  Q4T_CHECK(run.Append(Text("answer"), "null", &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {7, 0, 2, 0}, 43, &wire)));
  Q4T_CHECK(wire.find("response.completed") != wire.npos &&
            wire.find("[DONE]") == wire.npos);
  Q4T_CHECK(run.Finished() &&
            run.Output().Snapshot().GetString("status") == "completed");
  Q4T_CHECK(store.Health().workers_started == 0);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_execution_echoes_public_tool_choice) {
  ObjectStoreOptions options;
  options.directory = "invalid";
  ObjectStore store(options);
  const std::string tools = R"(,"tools":[{"type":"function","name":"read",
    "parameters":{"type":"object","properties":{},
      "additionalProperties":false},"strict":false}])";
  for (const auto& selection :
       {std::string(), std::string(R"("auto")"), std::string(R"("none")"),
        std::string(R"("required")"),
        std::string(R"({"type":"function","name":"read"})"),
        std::string(R"({"type":"allowed_tools","mode":"required",
             "tools":[{"type":"function","name":"read"}]})")}) {
    ResponsesExecution run(store);
    auto config = Config();
    config.structured = true;
    const auto suffix =
        selection.empty() ? "" : ",\"tool_choice\":" + selection;
    Q4T_CHECK(Ok(run.Prepare(
        Parse(R"({"input":"question","store":false)" + tools + suffix + "}"),
        config, Access(), 42)));
    const auto* actual = run.Output().Snapshot().Find("tool_choice");
    Q4T_CHECK(actual);
    const auto public_choice = OutputJson(*actual);
    Q4T_CHECK(public_choice ==
              OutputJson(Parse(selection.empty() ? R"("auto")" : selection)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    Q4T_CHECK(wire.find("\"tool_choice\":" + public_choice) != wire.npos);
    Q4T_CHECK(Ok(run.CloseUnfinished()));
  }
  return true;
}

Q4T_TEST(responses_execution_commits_actual_ordered_events_and_usage) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponsesState state(store);
  Q4T_CHECK(state.Retrieve(run.Id(), Access()).value.GetString("status") ==
            "in_progress");
  Q4T_CHECK(run.Append(Text("42"), "null", &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {7, 3, 2, 0}, 43, &wire)));
  auto read = state.Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(read) && OutputJson(read.value) == run.Output().Json());
  ObjectRequest request;
  request.kind = ObjectKind::kResponse;
  request.id = run.Id();
  request.scope = Access().scope;
  auto saved = store.Execute(request, Clock::now() + 5s);
  Q4T_CHECK(Ok(saved));
  const auto* events = saved.value.Find("data")->GetArray("events");
  Q4T_CHECK(events && events->array.size() >= 6);
  for (size_t i = 0; i < events->array.size(); ++i)
    Q4T_CHECK(events->array[i].GetInt("sequence_number") ==
              static_cast<int64_t>(i));
  Q4T_CHECK(events->array.back().GetString("type") == "response.completed");
  Q4T_CHECK(read.value.Find("usage")->GetInt("total_tokens") == 9);
  Q4T_CHECK(read.value.Find("usage")
                ->Find("input_tokens_details")
                ->GetInt("cached_tokens") == 3);
  return true;
}

Q4T_TEST(
    responses_execution_conflict_cannot_publish_completed_or_consume_sequence) {
  Fixture f;
  ObjectStore store(f.options);
  ConversationState conversations(store);
  auto conversation = conversations.Create(Parse("{}"), Parse("[]"), Access());
  Q4T_CHECK(Ok(conversation));
  const auto id = conversation.value.GetString("id");
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run, ",\"conversation\":\"" + id + '"'));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(run.Append(Text("answer"), "null", &wire));
  Q4T_CHECK(
      Ok(conversations.Update(id, Parse(R"({"new":"metadata"})"), Access())));
  const auto sequence = *run.Sequence();
  auto failed = run.Finish(false, 0, {7, 0, 1, 0}, 43, &wire);
  Q4T_CHECK(!failed.ok() && failed.http_status == 409 && wire.empty());
  Q4T_CHECK(!run.Output().Terminal() && *run.Sequence() == sequence);
  ResponsesExecution::ObserveError(&run, failed.http_status, failed.message,
                                   failed.code);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  Q4T_CHECK(ResponsesState(store)
                .Retrieve(run.Id(), Access())
                .value.GetString("status") == "failed");
  Q4T_CHECK(conversations.ListItems(id, {}, Access())
                .value.GetArray("data")
                ->array.empty());
  return true;
}

Q4T_TEST(
    responses_execution_truncated_tool_is_stored_incomplete_without_done_arguments) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_actual", "lookup", "{\"query\":"};
  Q4T_CHECK(run.Append(delta, "null", &wire));
  Q4T_CHECK(Ok(run.Finish(true, 0, {7, 0, 4, 0}, 43, &wire)));
  Q4T_CHECK(wire.find("arguments.done") == wire.npos);
  Q4T_CHECK(wire.find("response.incomplete") != wire.npos);
  const auto response = ResponsesState(store).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(response) && response.value.GetString("status") == "incomplete");
  return true;
}

Q4T_TEST(responses_execution_http_errors_close_after_cancelled_caller_cleanup) {
  Fixture f;
  ObjectStore store(f.options);
  for (const bool stream : {false, true}) {
    ResponsesExecution run(store);
    Q4T_CHECK(Prepare(&run, stream ? R"(,"stream":true)" : ""));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    int sockets[2];
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sockets) == 0);
    {
      detail::HttpResponseContext context(sockets[0]);
      context.SetErrorObserver(&ResponsesExecution::ObserveError, &run);
      context.SetUsageObserver(&ResponsesExecution::ObserveUsage, &run);
      context.Usage().Enable();
      context.Usage().BeginStep();
      ActualUsage work{9, 4, 2, 1, 3};
      struct Refresh {
        detail::HttpResponseContext* http;
        ActualUsage* work;
      };
      Refresh refresh{&context, &work};
      context.SetUsageRefresh(
          [](void* value) noexcept {
            auto& current = *static_cast<Refresh*>(value);
            current.http->Usage().Observe(*current.work);
          },
          &refresh);
      context.SetResponsesStream(&ResponsesExecution::RenderStreamError, &run,
                                 run.Sequence());
      if (stream) {
        Q4T_CHECK(detail::BeginStreamingResponse(sockets[0], context.State()));
        Q4T_CHECK(detail::WriteAll(sockets[0], wire));
      }
      detail::SendError(sockets[0], 503, "constraint worker unavailable", {},
                        "constraint_dependency_unavailable");
      run.BindCancellation(Clock::now() - 1s, [] { return true; });
      Q4T_CHECK(Ok(run.CloseUnfinished()));
      context.SetErrorObserver(nullptr, nullptr);
      context.SetUsageRefresh(nullptr, nullptr);
      context.SetUsageObserver(nullptr, nullptr);
      context.SetResponsesStream(nullptr, nullptr, nullptr);
    }
    shutdown(sockets[0], SHUT_WR);
    std::string received;
    char buffer[4096];
    for (ssize_t count; (count = read(sockets[1], buffer, sizeof(buffer))) > 0;)
      received.append(buffer, count);
    close(sockets[0]);
    close(sockets[1]);
    Q4T_CHECK(received.find("[DONE]") == received.npos);
    if (stream) {
      Q4T_CHECK(received.find("response.failed") != received.npos);
      Q4T_CHECK(received.find("\"total_tokens\":13") != received.npos);
    } else
      Q4T_CHECK(received.find("\"usage\"") == received.npos);
    const auto result = ResponsesState(store).Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(result) && result.value.GetString("status") == "failed");
    Q4T_CHECK(result.value.Find("usage")->GetInt("total_tokens") == 13 &&
              result.value.Find("usage")
                      ->Find("input_tokens_details")
                      ->GetInt("cache_write_tokens") == 3);
    Q4T_CHECK(result.value.Find("error")->GetString("code") ==
              "constraint_dependency_unavailable");
  }
  return true;
}

Q4T_TEST(responses_execution_lost_commit_receipt_never_overwrites_or_replays) {
  struct Reset {
    ~Reset() { ObjectWorkerEntryForTesting({}); }
  } reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-commit-pause");
  Fixture f;
  auto owner = q4t::test::OpenFixtureObjectStore(f.options);
  auto& store = *owner;
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(run.Append(Text("committed answer"), "null", &wire));
  const auto journal =
      std::filesystem::path(f.options.directory) / ".q4t-transaction";
  bool journal_seen = false;
  run.BindCancellation(Clock::now() + 5s, [&] {
    journal_seen |= std::filesystem::exists(journal);
    return journal_seen;
  });
  auto result = run.Finish(false, 0, {7, 0, 2, 0}, 43, &wire);
  Q4T_CHECK(journal_seen && result.code == "object_cancelled" &&
            result.commit_unknown && run.CommitUnknown());
  Q4T_CHECK(result.ClientCode() == "object_commit_unknown" &&
            result.ClientMessage().find(run.Id()) != std::string::npos);
  Q4T_CHECK(wire.empty() &&
            result.message.find(run.Id()) != result.message.npos);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  auto error = ResponsesExecution::RenderStreamError(&run, 503, result.message,
                                                     result.code, "");
  Q4T_CHECK(error.find("event: error") != error.npos &&
            error.find("response.failed") == error.npos);
  q4t::test::WaitForRetiredObjectWorker(store);
  ObjectWorkerEntryForTesting({});
  auto actual = ResponsesState(store).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(actual) && actual.value.GetString("status") == "completed");
  return true;
}

Q4T_TEST(responses_checkpoint_failure_delivers_original_prefix_before_error) {
  struct Reset {
    ~Reset() { ObjectWorkerEntryForTesting({}); }
  } reset;
  ObjectWorkerEntryForTesting("--q4t-object-worker-second-put-lost-ack");
  Fixture f;
  // Inject a lost second Put receipt, not a cold-start timeout at Begin.
  // Keep the default I/O deadline for normal setup and the bounded lost ack.
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  const auto next = *run.Sequence();
  const std::string generated(65536, 'x');
  Q4T_CHECK(!run.Append(Text(generated), "null", &wire));
  Q4T_CHECK(run.CommitUnknown());
  const auto error = ResponsesExecution::RenderStreamError(
      &run, 503, "missing checkpoint receipt", "object_transport_error", "");
  size_t offset = 0, events = 0;
  bool text = false, terminal = false;
  while ((offset = error.find("data: ", offset)) != std::string::npos) {
    const auto end = error.find("\r\n", offset);
    const auto event = Parse(error.substr(offset + 6, end - offset - 6));
    Q4T_CHECK(!terminal && event.GetInt("sequence_number") ==
                               next + static_cast<int64_t>(events++));
    if (event.GetString("type") == "response.output_text.delta")
      text = event.GetString("delta") == generated;
    if (event.GetString("type") == "error") {
      terminal = true;
      Q4T_CHECK(event.GetString("code") == "object_commit_unknown");
    }
    offset = end;
  }
  Q4T_CHECK(text && terminal && events == 4);
  Q4T_CHECK(error.find("response.completed") == error.npos &&
            error.find("response.failed") == error.npos);
  const auto repeated = ResponsesExecution::RenderStreamError(
      &run, 503, "missing checkpoint receipt", "object_transport_error", "");
  Q4T_CHECK(repeated.find("response.output_text.delta") == repeated.npos);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_execution_active_checkpoint_preserves_replay_prefix) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponsesState state(store);
  auto initial = state.ReadRecord(run.Id(), Access());
  Q4T_CHECK(Ok(initial));
  const auto* first = initial.value.GetArray("events");
  Q4T_CHECK(first && first->array.size() == 2);
  Q4T_CHECK(first->array[0].GetString("type") == "response.created");
  Q4T_CHECK(first->array[1].GetString("type") == "response.in_progress");
  Q4T_CHECK(initial.value.GetString("terminal_reserve").size() == 4096);
  Q4T_CHECK(run.Append(Text("partial answer"), "null", &wire));
  Q4T_CHECK(Ok(run.Checkpoint()));
  ResponsesReadPlan plan;
  plan.id = run.Id();
  plan.stream = true;
  plan.obfuscation = false;
  plan.starting_after = 1;
  ResponsesReplay partial;
  auto result = ReadResponsesState(store, plan, Access(), &partial);
  Q4T_CHECK(Ok(result) && !partial.terminal && partial.last_sequence > 1);
  Q4T_CHECK(partial.wire.find("partial answer") != partial.wire.npos);
  Q4T_CHECK(partial.wire.find("response.completed") == partial.wire.npos);
  auto checkpoint = state.ReadRecord(run.Id(), Access());
  Q4T_CHECK(Ok(checkpoint));
  const auto prefix = *checkpoint.value.GetArray("events");
  Q4T_CHECK(run.Append(Text(" finished"), "null", &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {7, 0, 2, 0}, 43, &wire)));
  auto terminal = state.ReadRecord(run.Id(), Access());
  Q4T_CHECK(Ok(terminal) && !terminal.value.Has("terminal_reserve"));
  const auto& events = terminal.value.GetArray("events")->array;
  for (size_t i = 0; i < prefix.array.size(); ++i)
    Q4T_CHECK(OutputJson(events[i]) == OutputJson(prefix.array[i]));
  plan.starting_after = partial.last_sequence;
  ResponsesReplay tail;
  Q4T_CHECK(Ok(ReadResponsesState(store, plan, Access(), &tail)));
  Q4T_CHECK(tail.terminal && tail.wire.find("response.completed") != wire.npos);
  Q4T_CHECK(tail.wire.find("partial answer\"") == tail.wire.npos);
  return true;
}

Q4T_TEST(responses_execution_size_checkpoint_is_visible_before_terminal) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  Q4T_CHECK(Prepare(&run));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(run.Append(Text(std::string(70000, 'x')), "null", &wire));
  const auto saved = ResponsesState(store).ReadRecord(run.Id(), Access());
  Q4T_CHECK(Ok(saved));
  Q4T_CHECK(saved.value.Find("response")->GetString("status") == "in_progress");
  Q4T_CHECK(saved.value.GetArray("events")->array.size() > 2);
  const auto& item = saved.value.Find("response")->GetArray("output")->array[0];
  Q4T_CHECK(item.GetArray("content")->array[0].GetString("text").size() ==
            70000);
  Q4T_CHECK(Ok(run.CloseUnfinished()));
  return true;
}

Q4T_TEST(responses_execution_size_and_quota_rejection_retain_failure) {
  for (const bool quota : {false, true}) {
    Fixture f;
    f.options.max_object_bytes = quota ? 512 * 1024 : 16 * 1024;
    f.options.max_client_bytes = f.options.max_object_bytes;
    f.options.max_total_bytes = 2 * f.options.max_object_bytes;
    ObjectStore store(f.options);
    ResponsesExecution run(store);
    Q4T_CHECK(Prepare(&run));
    ResponsesExecution::ObserveUsage(&run, ActualUsage{7, 2, 1, 1, 0});
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    if (quota) {
      ObjectRequest filler;
      filler.operation = ObjectOperation::kPut;
      filler.kind = ObjectKind::kFile;
      filler.scope = Access().scope;
      filler.id = "file_retained";
      filler.data = Parse('"' + std::string(480 * 1024, 'x') + '"');
      Q4T_CHECK(Ok(store.Execute(filler, Clock::now() + 5s)));
    }
    Q4T_CHECK(run.Append(Text(std::string(24000, 'x')), "null", &wire));
    const auto rejected = run.Finish(false, 0, {7, 0, 2, 0}, 43, &wire);
    std::fprintf(stderr, "terminal quota=%d status=%d code=%s message=%s\n",
                 quota, rejected.http_status, rejected.code.c_str(),
                 rejected.message.c_str());
    Q4T_CHECK(rejected.code ==
              (quota ? "object_quota_exceeded" : "object_too_large"));
    Q4T_CHECK(wire.empty() && !run.Finished() && !run.CommitUnknown());
    ResponsesExecution::ObserveError(&run, rejected.http_status,
                                     rejected.message, rejected.code);
    Q4T_CHECK(Ok(run.CloseUnfinished()) && run.Finished());
    const auto record = ResponsesState(store).ReadRecord(run.Id(), Access());
    Q4T_CHECK(Ok(record));
    const auto* response = record.value.Find("response");
    Q4T_CHECK(response->GetString("status") == "failed");
    Q4T_CHECK(response->GetArray("output")->array.empty());
    Q4T_CHECK(response->Find("usage")->GetInt("total_tokens") == 9);
    Q4T_CHECK(response->Find("error")->GetString("code") == rejected.code);
    Q4T_CHECK(record.value.GetArray("events")->array.empty());
    Q4T_CHECK(!record.value.GetBool("events_retained", true));
    Q4T_CHECK(!record.value.Has("terminal_reserve"));
    Q4T_CHECK(record.value.GetArray("history")->array.size() == 1);
    ResponsesReadPlan plan;
    plan.id = run.Id();
    plan.stream = true;
    ResponsesReplay replay;
    Q4T_CHECK(ReadResponsesState(store, plan, Access(), &replay).code ==
              "response_events_unavailable");
    ObjectRequest items;
    items.operation = ObjectOperation::kList;
    items.kind = ObjectKind::kConversationItem;
    items.scope = Access().scope;
    const auto listed = store.Execute(items, Clock::now() + 5s);
    Q4T_CHECK(Ok(listed) && listed.value.GetArray("data")->array.empty());
    Q4T_CHECK(Ok(run.CloseUnfinished()));
  }
  return true;
}

Q4T_TEST(responses_cancel_usage_distinguishes_queued_drained_and_unknown) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  for (const int mode : {0, 1, 2}) {
    ResponsesExecution run(store);
    Q4T_CHECK(Ok(run.Prepare(Parse(R"({"input":"question","background":true})"),
                             Config(), Access(), 42, true)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    if (mode != 0) Q4T_CHECK(Ok(run.StartRunning(&wire)));
    if (mode == 1) {
      ResponsesExecution::ObserveUsage(&run, ActualUsage{8, 3, 2, 1, 0});
      Q4T_CHECK(Ok(run.Checkpoint()));
    }
    auto before = ResponsesState(store).Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(before) && before.value.Find("usage")->IsNull());
    Q4T_CHECK(Ok(run.Cancel()));
    const auto after = ResponsesState(store).Retrieve(run.Id(), Access());
    Q4T_CHECK(Ok(after) && after.value.GetString("status") == "cancelled");
    const auto* usage = after.value.Find("usage");
    Q4T_CHECK(usage);
    if (mode == 2)
      Q4T_CHECK(usage->IsNull());
    else
      Q4T_CHECK(usage->GetInt("total_tokens") == (mode == 1 ? 11 : 0));
  }
  return true;
}

Q4T_TEST(responses_namespace_persistence_restart_and_queued_history) {
  Fixture fixture;
  auto config = Config();
  config.structured = true;
  std::string response_id, call_item_id;
  const auto alias = ResponsesToolModelName("crm", "lookup", "function");
  {
    ObjectStore store(fixture.options);
    ResponsesExecution run(store);
    const auto request = Parse(R"({"input":"Find the project release",
      "reasoning":{"effort":"none"},"tools":[{"type":"namespace",
       "name":"crm","description":"Project records","tools":[
       {"type":"function","name":"lookup"}]}]})");
    Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
    Q4T_CHECK(run.Generation()
                  .generation_request.GetArray("tools")
                  ->array[0]
                  .Find("function")
                  ->GetString("name") == alias);
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.tool_start = true;
    delta.call = {0, "call_project", alias, "{}", false};
    Q4T_CHECK(run.Append(delta, "null", &wire));
    Q4T_CHECK(Ok(run.Finish(false, 1, {12, 0, 3, 0}, 43, &wire)));
    response_id = run.Id();
    const auto saved = ResponsesState(store).Retrieve(response_id, Access());
    Q4T_CHECK(Ok(saved));
    const auto& call = saved.value.GetArray("output")->array[0];
    Q4T_CHECK(call.GetString("name") == "lookup" &&
              call.GetString("namespace") == "crm");
    call_item_id = call.GetString("id");
  }
  // Actual store worker restart, a changed current tool list, original output
  // identity and a queued restore all preserve the historical model spelling.
  {
    ObjectStore store(fixture.options);
    auto request = Parse(R"({"background":true,"reasoning":{"effort":"none"},
      "input":[{"type":"function_call_output","call_id":"call_project",
                "output":"rev94"}],
      "tools":[{"type":"namespace","name":"support","description":"Tickets",
                "tools":[{"type":"function","name":"lookup"}]}]})");
    request.object.emplace_back("previous_response_id",
                                Parse('"' + response_id + '"'));
    ResponsesExecution run(store);
    Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 44, true)));
    Q4T_CHECK(OutputJson(run.Generation().input.messages).find(alias) !=
              std::string::npos);
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    ResponsesExecution restored(store);
    Q4T_CHECK(Ok(restored.RestoreQueued(run.Id(), config, Access())));
    Q4T_CHECK(OutputJson(restored.Generation().input.messages).find(alias) !=
              std::string::npos);
    Q4T_CHECK(Ok(restored.Cancel()));
    auto references = ResponsesState(store).ResolveItems(
        Parse("[{\"id\":\"" + call_item_id + "\"}]"), Access());
    Q4T_CHECK(Ok(references) &&
              references.value.array[0].GetString("namespace") == "crm");
    auto other = Access();
    other.scope = "client:other";
    Q4T_CHECK(ResponsesState(store).Retrieve(response_id, other).http_status ==
              404);
  }
  return true;
}

Q4T_TEST(responses_custom_output_projection_keeps_conversation_lifecycle) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ConversationState conversations(store);
  auto conversation = conversations.Create(Parse("{}"), Parse("[]"), Access());
  Q4T_CHECK(Ok(conversation));
  const auto id = conversation.value.GetString("id");
  auto config = Config();
  config.structured = true;
  auto request =
      Parse(R"({"input":"query project","reasoning":{"effort":"none"},
    "tools":[{"type":"namespace","name":"project","description":"Records",
    "tools":[{"type":"custom","name":"query"}]}]})");
  request.object.emplace_back("conversation", Parse('"' + id + '"'));
  ResponsesExecution run(store);
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.tool_start = true;
  delta.call = {0, "call_query",
                ResponsesToolModelName("project", "query", "custom"),
                "SELECT release", true};
  Q4T_CHECK(run.Append(delta, "null", &wire));
  Q4T_CHECK(Ok(run.Checkpoint()));
  ResponsesReadPlan read;
  read.id = run.Id();
  read.stream = true;
  read.obfuscation = false;
  ResponsesReplay replay;
  Q4T_CHECK(Ok(ReadResponsesState(store, read, Access(), &replay)));
  Q4T_CHECK(replay.wire.find("\"namespace\":\"project\"") != wire.npos);
  Q4T_CHECK(Ok(run.Finish(false, 1, {8, 0, 3, 0}, 43, &wire)));
  const auto response = ResponsesState(store).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(response));
  const auto& call = response.value.GetArray("output")->array[0];
  Q4T_CHECK(!call.Has("status") && call.GetString("namespace") == "project");
  ChatPlanError error;
  Q4T_CHECK(
      ValidateResponsesItemShape(call, ResponsesItemShape::kOutput, &error));
  const auto stored =
      conversations.RetrieveItem(id, call.GetString("id"), {}, Access());
  Q4T_CHECK(Ok(stored) && !stored.value.Has("status"));
  Q4T_CHECK(ValidateResponsesItemShape(
      stored.value, ResponsesItemShape::kConversation, &error));
  ResponsesExecution next(store);
  auto follow = Parse(R"({"input":[{"type":"custom_tool_call_output",
    "call_id":"call_query","output":"rev94"}]})");
  follow.object.emplace_back("conversation", Parse('"' + id + '"'));
  Q4T_CHECK(Ok(next.Prepare(follow, config, Access(), 44)));
  Q4T_CHECK(
      OutputJson(next.Generation().input.messages).find("SELECT release") !=
      std::string::npos);
  Q4T_CHECK(Ok(next.Begin(&wire)));
  read.id = next.Id();
  read.operation = ResponsesReadPlan::Operation::kInputItems;
  auto inputs = ReadResponsesState(store, read, Access(), &replay);
  Q4T_CHECK(Ok(inputs));
  bool seen = false;
  for (const auto& item : inputs.value.GetArray("data")->array) {
    if (item.GetString("type") == "custom_tool_call") {
      seen = true;
      Q4T_CHECK(item.GetString("status") == "completed" &&
                item.GetString("namespace") == "project");
    }
  }
  Q4T_CHECK(seen);
  Q4T_CHECK(next.Append(Text("rev94"), "null", &wire));
  Q4T_CHECK(Ok(next.Finish(false, 1, {10, 0, 1, 0}, 45, &wire)));
  if (const auto* out = std::getenv("Q4T_TEST_OUTPUT_DIR")) {
    const auto root = std::filesystem::path(out) / "responses";
    std::filesystem::create_directories(root);
    std::ofstream(root / "custom-conversation.json")
        << OutputJson(stored.value);
    std::ofstream(root / "custom-input-list.json") << OutputJson(inputs.value);
    const auto items = conversations.ListItems(id, {}, Access());
    Q4T_CHECK(Ok(items));
    std::ofstream(root / "custom-conversation-list.json")
        << OutputJson(items.value);
  }
  return true;
}

Q4T_TEST(responses_custom_grammar_standard_shape_reaches_generation_plan) {
  Fixture f;
  ObjectStore objects(f.options);
  auto config = Config();
  config.structured = true;
  ResponsesExecution run(objects);
  auto request = Parse(R"({"input":"Use raw to read docs/MODEL.md",
    "reasoning":{"effort":"none"},"parallel_tool_calls":false,
    "tools":[{"type":"namespace","name":"project","description":"records",
      "tools":[{"type":"custom","name":"raw","format":{"type":"grammar",
        "syntax":"regex","definition":"read docs/MODEL\\.md"}}]}],
    "tool_choice":{"type":"custom","name":"project.raw"}})");
  Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42)));
  const auto& generation = run.Generation();
  Q4T_CHECK(generation.generation_request.GetArray("tools") &&
            generation.generation_request.GetArray("tools")
                    ->array[0]
                    .Find("custom")
                    ->Find("format")
                    ->Find("grammar")
                    ->GetString("syntax") == "regex");
  return true;
}

namespace {
Json& QueuedField(Json& value, const char* name) {
  for (auto& [key, item] : value.object)
    if (key == name) return item;
  throw std::runtime_error("missing queued fixture field");
}
ObjectRequest QueuedRecord(const std::string& id) {
  ObjectRequest request;
  request.kind = ObjectKind::kResponse;
  request.id = id;
  request.scope = Access().scope;
  return request;
}
}  // namespace

Q4T_TEST(responses_queued_restore_preserves_preupgrade_effective_effort) {
  for (int variant = 0; variant < 3; ++variant) {
    Fixture fixture;
    ObjectStore store(fixture.options);
    ResponsesExecution queued(store);
    Q4T_CHECK(Ok(queued.Prepare(
        Parse(
            R"({"input":"17+25?","background":true,"reasoning":{"effort":"xhigh"}})"),
        Config(), Access(), 42, true)));
    std::string wire;
    Q4T_CHECK(Ok(queued.Begin(&wire)));
    auto request = QueuedRecord(queued.Id());
    auto original = store.Execute(request, Clock::now() + 5s);
    Q4T_CHECK(Ok(original));
    request.operation = ObjectOperation::kPut;
    request.expected_revision = original.value.GetInt("revision");
    request.data = *original.value.Find("data");
    auto& input = QueuedField(request.data, "request");
    if (variant == 0) {
      std::erase_if(input.object,
                    [](const auto& pair) { return pair.first == "reasoning"; });
    } else {
      QueuedField(input, "reasoning") =
          variant == 1 ? Json() : Parse(R"({"effort":null})");
    }
    const auto original_input = OutputJson(input);
    const auto original_events =
        OutputJson(QueuedField(request.data, "events"));
    Q4T_CHECK(Ok(store.Execute(request, Clock::now() + 5s)));
    ResponsesExecution restored(store);
    Q4T_CHECK(Ok(restored.RestoreQueued(queued.Id(), Config(), Access())));
    Q4T_CHECK(restored.Envelope().reasoning_effort == "xhigh");
    Q4T_CHECK(
        restored.Envelope().request.Find("reasoning")->GetString("effort") ==
        "xhigh");
    auto saved = store.Execute(QueuedRecord(queued.Id()), Clock::now() + 5s);
    Q4T_CHECK(Ok(saved));
    Q4T_CHECK(OutputJson(*saved.value.Find("data")->Find("request")) ==
              original_input);
    Q4T_CHECK(OutputJson(*saved.value.Find("data")->Find("events")) ==
              original_events);
    Q4T_CHECK(Ok(restored.StartRunning(&wire)));
    Q4T_CHECK(wire.find("\"effort\":\"xhigh\"") != wire.npos);
    Q4T_CHECK(Ok(restored.Cancel()));
  }
  return true;
}

Q4T_TEST(responses_queued_rejects_invalid_or_conflicting_frozen_effort) {
  for (int variant = 0; variant < 4; ++variant) {
    Fixture fixture;
    ObjectStore store(fixture.options);
    ResponsesExecution queued(store);
    Q4T_CHECK(Ok(queued.Prepare(
        Parse(
            R"({"input":"q","background":true,"reasoning":{"effort":"xhigh"}})"),
        Config(), Access(), 42, true)));
    std::string wire;
    Q4T_CHECK(Ok(queued.Begin(&wire)));
    auto request = QueuedRecord(queued.Id());
    auto original = store.Execute(request, Clock::now() + 5s);
    Q4T_CHECK(Ok(original));
    request.operation = ObjectOperation::kPut;
    request.expected_revision = original.value.GetInt("revision");
    request.data = *original.value.Find("data");
    auto& response = QueuedField(request.data, "response");
    if (variant == 0) QueuedField(response, "reasoning") = Json();
    if (variant == 1)
      QueuedField(response, "reasoning") = Parse(R"({"effort":"unknown"})");
    if (variant == 2)
      QueuedField(response, "reasoning") = Parse(R"({"effort":"medium"})");
    if (variant == 3) {
      auto& event = QueuedField(request.data, "events").array[0];
      QueuedField(QueuedField(event, "response"), "reasoning") =
          Parse(R"({"effort":"medium"})");
    }
    Q4T_CHECK(Ok(store.Execute(request, Clock::now() + 5s)));
    ResponsesExecution restored(store);
    const auto result = restored.RestoreQueued(queued.Id(), Config(), Access());
    Q4T_CHECK(result.code == "response_state_invalid" &&
              result.http_status == 503);
    const auto current = ResponsesState(store).Retrieve(queued.Id(), Access());
    Q4T_CHECK(Ok(current) && current.value.GetString("status") == "queued");
  }
  return true;
}

Q4T_TEST(responses_queued_legacy_attribution_requires_frozen_agreement) {
  for (int variant = 0; variant < 4; ++variant) {
    Fixture fixture;
    ObjectStore store(fixture.options);
    ResponsesExecution queued(store);
    Q4T_CHECK(Ok(queued.Prepare(
        Parse(R"({"input":"q","background":true,"safety_identifier":"old"})"),
        Config(), Access(), 42, true)));
    std::string wire;
    Q4T_CHECK(Ok(queued.Begin(&wire)));
    auto request = QueuedRecord(queued.Id());
    auto original = store.Execute(request, Clock::now() + 5s);
    Q4T_CHECK(Ok(original));
    request.operation = ObjectOperation::kPut;
    request.expected_revision = original.value.GetInt("revision");
    request.data = *original.value.Find("data");
    const auto legacy =
        Parse("\"" + std::string(variant == 3 ? 4097 : 4096, 'x') + "\"");
    QueuedField(QueuedField(request.data, "request"), "safety_identifier") =
        legacy;
    if (variant != 1)
      QueuedField(QueuedField(request.data, "response"), "safety_identifier") =
          legacy;
    for (auto& event : QueuedField(request.data, "events").array)
      if (variant != 2)
        QueuedField(QueuedField(event, "response"), "safety_identifier") =
            legacy;
    Q4T_CHECK(Ok(store.Execute(request, Clock::now() + 5s)));
    ResponsesExecution restored(store);
    const auto result = restored.RestoreQueued(queued.Id(), Config(), Access());
    if (variant == 0) {
      Q4T_CHECK(Ok(result));
      Q4T_CHECK(restored.Envelope().options.GetString("safety_identifier") ==
                legacy.str);
      Q4T_CHECK(restored.Envelope().request.GetString("safety_identifier") ==
                legacy.str);
      Q4T_CHECK(Ok(restored.StartRunning(&wire)));
      Q4T_CHECK(Ok(restored.Cancel()));
    } else {
      Q4T_CHECK(result.http_status == 503 &&
                result.code == "response_state_invalid");
    }
  }
  return true;
}
