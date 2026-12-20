#include "q4t/server/responses_execution.h"

#include <cstdlib>
#include <algorithm>
#include <filesystem>
#include <fstream>

#include "../src/server/object_protocol.h"
#include "q4t/server/batch_budget.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_tool_history.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/prompt_registry.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_reasoning.h"
#include "q4t/server/responses_tokens.h"
#include "q4t/server/tool_result_contracts.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
Json Read(const std::string& text) {
  Json value;
  const auto status = q4t::io::ParseJson(text, &value, true);
  if (!status) throw std::runtime_error(status.message());
  return value;
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%s %s: %s\n", result.code.c_str(),
                 result.value.GetString("param").c_str(),
                 result.message.c_str());
  return result.ok();
}
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    const char* root = std::getenv("Q4T_TEST_OUTPUT_DIR");
    if (!root) throw std::runtime_error("Missing async fixture output");
    auto directory = (std::filesystem::path(root) / "async-XXXXXX").string();
    if (!mkdtemp(directory.data())) throw std::runtime_error("Async directory");
    options.directory = directory + "/objects";
    options.restart_backoff_ms = 0;
  }
};
StateAccess Access() { return {"client:async", Clock::now() + 5s, {}}; }
ChatPlanConfig Config() {
  ChatPlanConfig result;
  result.model = "cpu";
  result.structured = true;
  return result;
}
Json Request(bool custom = false) {
  auto request = Read(R"({"input":"Read project records and explain LLM",
    "reasoning":{"effort":"none"},"max_output_tokens":64,
    "tools":[{"type":"namespace","name":"project","description":"Records",
      "tools":[{"type":"function","name":"lookup","async":true}]}]})");
  if (custom)
    Set(&Field(Field(request, "tools").array[0], "tools").array[0], "type",
        String("custom"));
  return request;
}
Json Call(bool custom = false) {
  auto call = Read(R"({"type":"function_call","id":"fc_old","call_id":"late",
    "name":"lookup","namespace":"project","arguments":"{}","async":true,
    "status":"completed","caller":{"type":"direct"}})");
  if (custom) {
    Set(&call, "type", String("custom_tool_call"));
    std::erase_if(call.object,
                  [](const auto& field) { return field.first == "arguments"; });
    Set(&call, "input", String("read docs/MODEL.md"));
  }
  return call;
}
Json Result(bool custom = false) {
  return Object({{"type", String(custom ? "custom_tool_call_output"
                                        : "function_call_output")},
                 {"call_id", String("late")},
                 {"output", String("verified project record")}});
}
ResponseDelta Delta(bool custom = false, size_t index = 0) {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.tool_start = true;
  delta.call = {index, "late",
                ResponsesToolModelName("project", "lookup",
                                       custom ? "custom" : "function"),
                custom ? "read docs/MODEL.md" : "{}", custom};
  return delta;
}
ResponseDelta Text() {
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "LLM means large language model.";
  return delta;
}
q4t::Status Measure(const ResponsesGenerationPlan& plan, ChatPlanError* error) {
  std::string prompt;
  std::vector<VisionItem> media;
  return PrepareChatPrompt(
      plan.chat.Request(plan.generation_request), plan.chat.constraints,
      &prompt, &media, &error->param, &error->code, nullptr, false,
      plan.chat.async_tool_call_ids, plan.chat.responses_tool_media);
}
size_t Occurrences(const std::string& text, const std::string& word) {
  size_t count = 0, position = 0;
  while ((position = text.find(word, position)) != text.npos) {
    ++count;
    position += word.size();
  }
  return count;
}
}  // namespace

Q4T_TEST(responses_async_definitions_bind_function_custom_and_direct_caller) {
  for (bool custom : {false, true}) {
    auto request = Request(custom);
    Json tools, choice;
    ChatPlanError error;
    std::vector<ResponsesToolIdentity> identities;
    Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error));
    Q4T_CHECK(PlanResponsesToolIdentities(request, &identities, &error));
    Q4T_CHECK(identities.size() == 1 && identities[0].async);
    auto& definition =
        Field(Field(request, "tools").array[0], "tools").array[0];
    Set(&definition, "async", String("true"));
    Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
    Q4T_CHECK(error.http_status == 400 &&
              error.param == "tools[0].tools[0].async");
    Set(&definition, "async", Boolean(false));
    Set(&definition, "allowed_callers", Array({String("direct")}));
    Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error));
    Q4T_CHECK(PlanResponsesToolIdentities(request, &identities, &error));
    Q4T_CHECK(!identities[0].async);
  }
  return true;
}

Q4T_TEST(responses_async_late_results_preserve_chronology_and_chat_boundary) {
  for (bool custom : {false, true}) {
    auto request = Object(
        {{"input",
          Array({Call(custom),
                 Read(R"({"role":"user","content":"unrelated question"})"),
                 Read(R"({"role":"assistant","content":"independent answer"})"),
                 Result(custom)})}});
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
    Q4T_CHECK(plan.async_tool_call_ids == std::vector<std::string>{"late"});
    Q4T_CHECK(plan.messages.array.size() == 4);
    Q4T_CHECK(plan.messages.array[3].GetString("role") == "tool");
    auto chat = Object(
        {{"messages", plan.messages}, {"enable_thinking", Boolean(false)}});
    Q4T_CHECK(!ValidateChatContract(chat, "cpu", false));
    std::vector<size_t> order;
    Q4T_CHECK(
        PlanToolResultOrder(plan.messages, &order, plan.async_tool_call_ids));
    Q4T_CHECK(order == (std::vector<size_t>{0, 1, 2, 3}));
    auto config = Config();
    config.async_tool_call_ids = plan.async_tool_call_ids;
    ChatRequestPlan ready;
    Q4T_CHECK(PlanChatRequest(chat, config, &ready, &error));
    std::string prompt;
    std::vector<VisionItem> media;
    Q4T_CHECK(PrepareChatPrompt(chat, ready.constraints, &prompt, &media,
                                &error.param, &error.code, nullptr, false,
                                ready.async_tool_call_ids));
    Q4T_CHECK(prompt.find("[Tool call reference: call_1; asynchronous]") <
              prompt.find("unrelated question"));
    Q4T_CHECK(prompt.find("independent answer") <
              prompt.find("[Tool result reference: call_1]"));
    Field(request, "input").array.pop_back();
    Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
    Q4T_CHECK(plan.messages.array.size() == 3);
  }
  return true;
}

Q4T_TEST(responses_async_optional_id_waits_for_unambiguous_result) {
  auto later = Call();
  Set(&later, "id", String("fc_later"));
  Set(&later, "call_id", String("later"));
  auto output = Result();
  Set(&output, "call_id", Json());
  auto request = Object(
      {{"input", Array({Call(), Read(R"({"role":"user","content":"next"})"),
                        later, output})}});
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error) &&
            error.param == "input[3].call_id");
  auto& items = Field(request, "input").array;
  items.insert(items.begin() + 3, Result());
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(plan.items.array.back().GetString("call_id") == "later");
  Set(&items[2], "status", String("incomplete"));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error) &&
            error.param == "input[4].call_id");
  Set(&items[2], "status", String("completed"));
  Set(&items[2], "call_id", String("late"));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  return true;
}

Q4T_TEST(responses_async_mixed_batch_keeps_synchronous_result_requirement) {
  auto sync = Call();
  Set(&sync, "id", String("fc_sync"));
  Set(&sync, "call_id", String("sync"));
  Set(&sync, "async", Boolean(false));
  auto result = Result();
  Set(&result, "call_id", String("sync"));
  auto request = Object(
      {{"input", Array({Call(), sync,
                        Read(R"({"role":"user","content":"continue"})")})}});
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(error.param == "input[1]");
  Field(request, "input")
      .array.insert(Field(request, "input").array.begin() + 2, result);
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(
      PlanToolResultOrder(plan.messages, nullptr, plan.async_tool_call_ids));
  auto& messages = plan.messages.array;
  messages.erase(messages.begin() + 1);
  Q4T_CHECK(
      !PlanToolResultOrder(plan.messages, nullptr, plan.async_tool_call_ids));
  return true;
}

Q4T_TEST(responses_missing_parallel_result_locates_previous_or_reference) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto request = Request();
  Set(&Field(Field(request, "tools").array[0], "tools").array[0], "async",
      Boolean(false));
  ResponsesExecution source(store);
  std::string wire;
  Q4T_CHECK(Ok(source.Prepare(request, Config(), Access(), 42)));
  Q4T_CHECK(Ok(source.Begin(&wire)));
  auto second = Delta(false, 1);
  second.call.id = "second";
  Q4T_CHECK(source.Append(Delta(), "null", &wire));
  Q4T_CHECK(source.Append(second, "null", &wire));
  Q4T_CHECK(Ok(source.Finish(false, 2, {20, 0, 6, 0}, 43, &wire)));
  const auto response = source.PublicResponse();
  const auto& calls = response.GetArray("output")->array;
  Q4T_CHECK(calls.size() == 2);
  const auto reference = [&](size_t i) {
    return Object(
        {{"type", String("item_reference")}, {"id", *calls[i].Find("id")}});
  };
  for (bool previous : {false, true}) {
    auto follow = Request();
    if (previous) Set(&follow, "previous_response_id", String(source.Id()));
    Set(&follow, "input",
        previous ? Array({Result()})
                 : Array({reference(0), reference(1), Result()}));
    ResponsesExecution attempt(store);
    auto rejected = attempt.Prepare(follow, Config(), Access(), 44);
    Q4T_CHECK(rejected.http_status == 400 &&
              rejected.value.GetString("param") ==
                  (previous ? "previous_response_id" : "input[1]"));
    std::erase_if(follow.object, [](const auto& field) {
      return field.first == "max_output_tokens";
    });
    auto counting = Config();
    counting.count_input_only = true;
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan generation;
    const auto count = PrepareResponsesTokenCount(
        follow, counting, store, Access(), &envelope, &generation);
    Q4T_CHECK(count.http_status == 400 &&
              count.value.GetString("param") ==
                  rejected.value.GetString("param"));
  }
  PromptRegistry prompts(store);
  const auto prefix = prompts.Create(
      Read(R"({"request":{"input":"Check both records."},"variables":{}})"),
      Config(), Access());
  Q4T_CHECK(Ok(prefix));
  auto follow = Request();
  Set(&follow, "prompt", Object({{"id", *prefix.value.Find("id")}}));
  Set(&follow, "input", Array({reference(0), reference(1), Result()}));
  ResponsesExecution from_refs(store);
  const auto rejected = from_refs.Prepare(follow, Config(), Access(), 45);
  Q4T_CHECK(rejected.http_status == 400 &&
            rejected.value.GetString("param") == "input[1]");
  return true;
}

Q4T_TEST(responses_parallel_errors_exclude_registered_prompt_prefix) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  PromptRegistry prompts(store);
  const auto a = Read(R"({"type":"function_call","name":"read",
                         "call_id":"late","arguments":"{}"})");
  auto b = a;
  Set(&b, "call_id", String("second"));
  const auto query = Read(R"({"role":"user","content":"Check records"})");
  const auto where = [&](Json prefix, Json items) {
    auto body = prefix.IsNull()
                    ? Object({{"instructions", String("Review the history")}})
                    : Object({{"input", std::move(prefix)}});
    auto created = prompts.Create(
        Object({{"request", std::move(body)}, {"variables", Object()}}),
        Config(), Access());
    if (!Ok(created)) return std::string();
    const auto request =
        Object({{"prompt", Object({{"id", *created.value.Find("id")}})},
                {"input", std::move(items)}});
    ResponsesExecution attempt(store);
    const auto rejected = attempt.Prepare(request, Config(), Access(), 45);
    if (rejected.http_status != 400) return std::string();
    return rejected.value.GetString("param");
  };
  Q4T_CHECK(where(Array({query}), Array({a, b, Result()})) == "input[1]");
  Q4T_CHECK(where(Array({query, a, b}), Array({Result()})) == "prompt");
  Q4T_CHECK(where(Array({query, a, b}), String("continue")) == "prompt");
  auto ambiguous = Result();
  Set(&ambiguous, "call_id", Json());
  Q4T_CHECK(where(Array({query}), Array({a, b, ambiguous})) ==
            "input[2].call_id");
  const auto bad_ref = Read(R"({"type":"item_reference","id":42})");
  const auto bad_summary = Read(R"({"type":"reasoning","summary":42})");
  Q4T_CHECK(where(Json(), Array({bad_ref})) == "input[0].id");
  Q4T_CHECK(where(Array({query}), Array({query, bad_ref})) == "input[1].id");
  Q4T_CHECK(where(Array({query}), Array({bad_summary})) == "input[0].summary");
  return true;
}

Q4T_TEST(responses_async_rejects_late_orphan_duplicate_type_and_caller) {
  const auto base = Object(
      {{"input", Array({Call(), Read(R"({"role":"user","content":"continue"})"),
                        Result()})}});
  for (const auto* change :
       {R"({"call_id":"orphan"})", R"({"type":"custom_tool_call_output"})",
        R"({"name":"wrong"})", R"({"namespace":"wrong"})",
        R"({"caller":{"type":"direct","caller_id":"p"}})"}) {
    auto request = base;
    for (const auto& [key, value] : Read(change).object)
      Set(&Field(request, "input").array.back(), key, value);
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
    Q4T_CHECK(error.http_status == 400);
  }
  auto duplicate = base;
  Field(duplicate, "input").array.push_back(Result());
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(!NormalizeResponsesInput(duplicate, &plan, &error));
  Q4T_CHECK(error.param == "input[3].call_id");
  return true;
}

Q4T_TEST(responses_async_done_precedes_independent_text_and_only_once) {
  for (bool custom : {false, true}) {
    ResponsesOutput output;
    auto request = Request(custom);
    ResponsesEnvelope envelope;
    ChatPlanError error;
    Q4T_CHECK(ParseResponsesEnvelope(request, Config(), &envelope, &error));
    ResponsesGenerationPlan generation;
    Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"),
                                         Config(), &generation, &error));
    Set(&envelope.options, "tools", generation.effective_tools);
    Set(&envelope.options, "tool_choice", String("auto"));
    Set(&envelope.options, "service_tier", String("default"));
    Q4T_CHECK(output.Init(envelope.options, "resp_async", 42, false));
    std::string wire, all;
    Q4T_CHECK(output.Start(&wire));
    all += wire;
    Q4T_CHECK(output.Append(Delta(custom), "null", &wire));
    all += wire;
    bool answer = false;
    Q4T_CHECK(output.CompleteAsyncCalls(1, &answer, &wire) && answer);
    all += wire;
    Q4T_CHECK(wire.find("event: response.output_item.done") != wire.npos);
    auto fragment = Delta(custom);
    fragment.tool_start = false;
    Q4T_CHECK(!output.Append(fragment, "null", &wire));
    Q4T_CHECK(output.Append(Text(), "null", &wire));
    all += wire;
    Q4T_CHECK(output.Finish(false, 0, {20, 0, 10, 0}, 43, &wire));
    all += wire;
    Q4T_CHECK(Occurrences(all, "event: response.output_item.done") == 2);
    Q4T_CHECK(all.find("event: response.output_item.done") <
              all.find("event: response.output_text.delta"));
    const auto& call = output.Snapshot().GetArray("output")->array[0];
    Q4T_CHECK(call.GetBool("async") &&
              call.Find("caller")->GetString("type") == "direct");
    Q4T_CHECK(ValidateResponsesItemShape(ResponsesPublicValue(call),
                                         ResponsesItemShape::kOutput, &error));
    Q4T_CHECK(output.Snapshot().Find("usage")->GetInt("total_tokens") == 30);
    const auto directory =
        std::filesystem::path(std::getenv("Q4T_TEST_OUTPUT_DIR")) / "responses";
    std::filesystem::create_directories(directory);
    const auto name = custom ? "async-custom" : "async-function";
    std::ofstream(directory / (std::string(name) + ".json")) << output.Json();
    std::ofstream(directory / (std::string(name) + ".wire")) << all;
  }
  return true;
}

Q4T_TEST(responses_async_partial_and_mixed_calls_do_not_continue) {
  for (bool mixed : {false, true}) {
    auto request = Request();
    if (mixed)
      Field(request, "tools")
          .array.push_back(Read(R"({"type":"function","name":"sync"})"));
    ResponsesOutput output;
    Q4T_CHECK(output.Init(request, "resp_boundary", 42, false));
    std::string wire;
    Q4T_CHECK(output.Start(&wire));
    Q4T_CHECK(output.Append(Delta(), "null", &wire));
    if (mixed) {
      auto sync = Delta(false, 1);
      sync.call.name = "sync";
      sync.call.id = "sync";
      Q4T_CHECK(output.Append(sync, "null", &wire));
    }
    bool answer = true;
    const auto status =
        output.CompleteAsyncCalls(mixed ? 2 : 0, &answer, &wire);
    Q4T_CHECK(status.ok() == mixed && !answer && wire.empty());
    Q4T_CHECK(output.Finish(!mixed, mixed ? 2 : 0, {10, 0, 5, 0}, 43, &wire));
    if (!mixed)
      Q4T_CHECK(wire.find("event: response.function_call_arguments.done") ==
                wire.npos);
  }
  return true;
}

Q4T_TEST(responses_async_history_definitions_survive_none_without_dispatch) {
  for (bool custom : {false, true}) {
    auto request = Request(custom);
    auto& tools = Field(Field(request, "tools").array[0], "tools").array;
    Set(&tools[0], "description", String("Read approved project documents"));
    auto unused = tools[0];
    Set(&unused, "name", String("unused_reader"));
    Set(&unused, "description", String("UNUSED_DEFINITION"));
    tools.push_back(std::move(unused));
    Set(&request, "tool_choice", String("none"));
    Set(&request, "input",
        Array(
            {Call(custom),
             Read(
                 R"({"role":"user","content":"Explain LLM while pending"})")}));
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan plan;
    ChatPlanError error;
    Q4T_CHECK(ParseResponsesEnvelope(request, Config(), &envelope, &error));
    Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"),
                                         Config(), &plan, &error));
    const auto& chat = plan.chat.Request(plan.generation_request);
    Q4T_CHECK(ConstraintTemplateRequest(chat, plan.chat.constraints)
                  .GetArray("tools")
                  ->array.empty());
    Q4T_CHECK(plan.chat.constraints.choice ==
              OutputConstraints::ToolChoice::kNone);
    std::string prompt;
    std::vector<VisionItem> media;
    ChatPromptLayout layout;
    Q4T_CHECK(PrepareChatPrompt(chat, plan.chat.constraints, &prompt, &media,
                                &error.param, &error.code, &layout, false,
                                plan.chat.async_tool_call_ids));
    Q4T_CHECK(prompt.find("Read approved project documents") != prompt.npos);
    Q4T_CHECK(prompt.find("Historical tool definitions") != prompt.npos);
    Q4T_CHECK(prompt.find("UNUSED_DEFINITION") == prompt.npos);
    Q4T_CHECK(prompt.find("# Tools\n") == prompt.npos);
    Q4T_CHECK(prompt.find("Do not add text after a tool call") == prompt.npos);
    Q4T_CHECK(layout.messages.size() ==
              chat.GetArray("messages")->array.size());
    Q4T_CHECK(prompt.find("read docs/MODEL.md") != prompt.npos || !custom);
    Set(&request, "input",
        Array(
            {Call(custom), Result(custom),
             Read(
                 R"({"role":"user","content":"Now answer from the result"})")}));
    Q4T_CHECK(ParseResponsesEnvelope(request, Config(), &envelope, &error));
    Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"),
                                         Config(), &plan, &error));
    Q4T_CHECK(PrepareChatPrompt(plan.generation_request, plan.chat.constraints,
                                &prompt, &media, &error.param, &error.code,
                                nullptr, false, plan.chat.async_tool_call_ids));
    Q4T_CHECK(prompt.find("# Pending asynchronous calls") == prompt.npos);
  }
  return true;
}

Q4T_TEST(responses_async_execution_restart_queue_late_result_and_isolation) {
  for (bool custom : {false, true}) {
    Fixture fixture;
    std::string id, conversation;
    {
      ObjectStore store(fixture.options);
      ResponsesExecution run(store);
      auto request = Request(custom);
      if (custom) {
        const auto created =
            ConversationState(store).Create({}, Array(), Access());
        Q4T_CHECK(Ok(created));
        conversation = created.value.GetString("id");
        Set(&request, "conversation", String(conversation));
      }
      Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
      Q4T_CHECK(run.HasAsyncTools() && run.VariableInputSteps());
      std::string wire;
      Q4T_CHECK(Ok(run.Begin(&wire)));
      Q4T_CHECK(run.Append(Delta(custom), "null", &wire));
      ResponsesGenerationPlan next;
      bool answer = false;
      Q4T_CHECK(Ok(run.ContinueAsyncTools(1, 9, Config(), Measure, &next,
                                          &answer, &wire)) &&
                answer);
      Q4T_CHECK(next.generation_request.GetInt("max_completion_tokens") == 55);
      Q4T_CHECK(next.generation_request.GetString("tool_choice") == "none");
      Q4T_CHECK(next.chat.async_tool_call_ids ==
                std::vector<std::string>{"late"});
      Q4T_CHECK(next.input.items.array.size() == 3);
      Q4T_CHECK(next.input.items.array.back().GetString("role") == "developer");
      Q4T_CHECK(next.input.items.array.back().GetString("content").find(
                    "results have not arrived") != std::string::npos);
      Q4T_CHECK(run.Generation().input.items.array.size() == 1);
      Q4T_CHECK(Ok(run.ContinueAsyncTools(0, 10, Config(), Measure, &next,
                                          &answer, &wire)) &&
                !answer);
      Q4T_CHECK(run.Append(Text(), "null", &wire));
      Q4T_CHECK(Ok(run.Finish(false, 0, {20, 0, 15, 0}, 43, &wire)));
      id = run.Id();
    }
    ObjectStore store(fixture.options);
    auto follow = Request(custom);
    Set(&follow, custom ? "conversation" : "previous_response_id",
        String(custom ? conversation : id));
    Set(&follow, "background", Boolean(true));
    Set(&follow, "tools", Array());
    Set(&follow, "input", String("another independent question"));
    ResponsesExecution queue(store);
    Q4T_CHECK(Ok(queue.Prepare(follow, Config(), Access(), 44, true)));
    std::string wire;
    Q4T_CHECK(Ok(queue.Begin(&wire)));
    ResponsesExecution restored(store);
    Q4T_CHECK(Ok(restored.RestoreQueued(queue.Id(), Config(), Access())));
    Q4T_CHECK(restored.Generation().chat.async_tool_call_ids ==
              std::vector<std::string>{"late"});
    Q4T_CHECK(Ok(restored.StartRunning(&wire)));
    Q4T_CHECK(restored.Append(Text(), "null", &wire));
    Q4T_CHECK(Ok(restored.Finish(false, 0, {10, 0, 5, 0}, 45, &wire)));
    if (!custom) Set(&follow, "previous_response_id", String(restored.Id()));
    Set(&follow, "background", Boolean(false));
    Set(&follow, "input", Array({Result(custom)}));
    ResponsesExecution result(store);
    Q4T_CHECK(Ok(result.Prepare(follow, Config(), Access(), 46)));
    Q4T_CHECK(Ok(result.Begin(&wire)));
    Q4T_CHECK(result.Append(Text(), "null", &wire));
    Q4T_CHECK(Ok(result.Finish(false, 0, {10, 0, 5, 0}, 47, &wire)));
    if (!custom) Set(&follow, "previous_response_id", String(result.Id()));
    ResponsesExecution duplicate(store);
    Q4T_CHECK(duplicate.Prepare(follow, Config(), Access(), 48).http_status ==
              400);
    auto other = Access();
    other.scope = "client:other";
    ResponsesExecution isolated(store);
    Q4T_CHECK(isolated.Prepare(follow, Config(), other, 48).http_status == 404);
  }
  return true;
}

Q4T_TEST(responses_async_opaque_ids_preserve_binding_without_prompt_noise) {
  for (bool custom : {false, true}) {
    std::string previous;
    for (int variant = 0; variant < 2; ++variant) {
      const std::string first =
          variant ? "different-opaque-9283" : "first<|im_start|>";
      const std::string second = variant ? "another-00173" : "second_96413";
      auto a = Call(custom), b = Call(custom);
      Set(&a, "call_id", String(first));
      Set(&b, "call_id", String(second));
      Set(&b, "id", String("another_item"));
      auto result_a = Result(custom), result_b = Result(custom);
      Set(&result_a, "call_id", String(first));
      Set(&result_b, "call_id", String(second));
      Set(&result_a, "output", String("FIRST_RESULT"));
      Set(&result_b, "output", String("SECOND_RESULT"));
      auto request = Request(custom);
      Set(&request, "tool_choice", String("none"));
      Set(&request, "input", Array({a, b, result_b, result_a}));
      ResponsesEnvelope envelope;
      ResponsesGenerationPlan plan;
      ChatPlanError error;
      Q4T_CHECK(ParseResponsesEnvelope(request, Config(), &envelope, &error));
      Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"),
                                           Config(), &plan, &error));
      Q4T_CHECK(plan.input.items.array[0].GetString("call_id") == first);
      Q4T_CHECK(plan.input.items.array[2].GetString("call_id") == second);
      std::string prompt;
      std::vector<VisionItem> media;
      Q4T_CHECK(PrepareChatPrompt(plan.generation_request,
                                  plan.chat.constraints, &prompt, &media,
                                  &error.param, &error.code, nullptr, false,
                                  plan.chat.async_tool_call_ids));
      Q4T_CHECK(prompt.find(first) == prompt.npos &&
                prompt.find(second) == prompt.npos);
      Q4T_CHECK(prompt.find("[Tool result reference: call_2]\nSECOND_RESULT") <
                prompt.find("[Tool result reference: call_1]\nFIRST_RESULT"));
      if (variant) Q4T_CHECK(prompt == previous);
      previous = std::move(prompt);
    }
  }
  return true;
}

Q4T_TEST(responses_async_schema_binding_rejects_execution_policy_rewrite) {
  auto request = Request();
  auto& definition = Field(Field(request, "tools").array[0], "tools").array[0];
  Set(&definition, "output_schema", Read(R"({"type":"integer"})"));
  auto items = Array({Call()});
  Json contracts;
  Q4T_CHECK(Ok(BindToolResultContracts(request, items, &contracts)));
  Q4T_CHECK(contracts.array[0].GetBool("async"));
  Set(&definition, "async", Boolean(false));
  Set(&definition, "output_schema", Read(R"({"type":"string"})"));
  Q4T_CHECK(Ok(BindToolResultContracts(request, items, &contracts)));
  Q4T_CHECK(contracts.array[0].Find("schema")->GetString("type") == "integer");
  Set(&items.array[0], "async", Boolean(false));
  Json merged;
  Q4T_CHECK(!MergeToolResultContracts(contracts, items, &merged).ok());
  return true;
}

namespace {
// Compare the actual rendered model input. The count endpoint has its own
// options and must never publish or complete an interrupted tool call.
std::string ReplayPrompt(const ResponsesGenerationPlan& plan) {
  ChatPlanError error;
  std::string prompt;
  std::vector<VisionItem> media;
  const auto status = PrepareChatPrompt(
      plan.chat.Request(plan.generation_request), plan.chat.constraints,
      &prompt, &media, &error.param, &error.code, nullptr, false,
      plan.chat.async_tool_call_ids, plan.chat.responses_tool_media,
      plan.chat.HeaderTools(), plan.chat.tool_call_formats,
      plan.chat.prepared_source_data);
  if (!status) throw std::runtime_error(status.message());
  return prompt;
}

Json CompactAgain(ObjectStore& store, const Json& input, bool memory,
                  const char* summary) {
  const auto request = Object({{"model", String("cpu")}, {"input", input}});
  ResponsesExecution run(store, nullptr, false, true);
  auto measure = [](const ResponsesGenerationPlan&, size_t* n, ChatPlanError*) {
    *n = 120;
    return q4t::Status{};
  };
  const auto used = memory ? 8 : 0;
  std::string wire;
  if (!Ok(run.Prepare(request, Config(), Access(), 51)) ||
      !Ok(run.SelectCompaction(500, Config())) ||
      run.Compaction().compacted_items != (memory ? 1 : 0) ||
      !Ok(run.Begin(&wire)) || !Ok(run.StartCompaction(&wire)) ||
      !Ok(run.CompleteCompaction(memory ? summary : "", used, Config(), measure,
                                 &wire)) ||
      !Ok(run.Finish(false, 0, {500, 0, used, 0}, 52, &wire)))
    throw std::runtime_error("Unexpected standalone compaction plan");
  const auto result = Read(run.ResultJson());
  if (!result.GetArray("output"))
    throw std::runtime_error("Missing standalone window");
  return *result.GetArray("output");
}

bool ReplayTwice(ObjectStore& store, const Json& request, bool memory = false) {
  const auto& window = *request.GetArray("input");
  auto counting = Config();
  counting.count_input_only = true;
  auto query = request;
  std::erase_if(query.object, [](const auto& field) {
    return field.first == "max_output_tokens";
  });
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan counted;
  Q4T_CHECK(Ok(PrepareResponsesTokenCount(query, counting, store, Access(),
                                          &envelope, &counted)));
  ResponsesExecution first(store);
  Q4T_CHECK(Ok(first.Prepare(request, Config(), Access(), 50)));
  const auto& expected = first.Generation();
  Q4T_CHECK(OutputJson(counted.input.items) ==
            OutputJson(expected.input.items));
  Q4T_CHECK(!envelope.store);
  const auto before = ReplayPrompt(counted);
  Q4T_CHECK(before == ReplayPrompt(expected));
  if (memory) Q4T_CHECK(Occurrences(before, "First record.") == 1);
  if (window.array.back().GetString("id") == "after") {
    Q4T_CHECK(Occurrences(before, "794") == 1);
    Q4T_CHECK(Occurrences(before, "Reply only with digits.") == 1);
  }

  auto foreign = Access();
  foreign.scope = "client:other";
  Q4T_CHECK(PrepareResponsesTokenCount(query, counting, store, foreign,
                                       &envelope, &counted)
                .http_status == 400);
  ResponsesExecution denied(store, nullptr, false, true);
  const auto compact = Object({{"model", String("cpu")}, {"input", window}});
  Q4T_CHECK(denied.Prepare(compact, Config(), foreign, 50).http_status == 400);

  const auto next = CompactAgain(store, window, memory, "New record.");
  Q4T_CHECK(next.array.size() == window.array.size());
  Q4T_CHECK(next.array.back().GetString("type") == "compaction");
  size_t index = 0;
  for (const auto& item : window.array) {
    if (item.GetString("type") == "compaction") {
      Q4T_CHECK(next.array.back().GetString("id") != item.GetString("id"));
      continue;
    }
    Q4T_CHECK(OutputJson(next.array.at(index++)) == OutputJson(item));
  }
  Q4T_CHECK(index + 1 == next.array.size());
  auto continued = request;
  Set(&continued, "input", next);
  Set(&query, "input", next);
  ResponsesExecution second(store);
  Q4T_CHECK(Ok(second.Prepare(continued, Config(), Access(), 53)));
  Q4T_CHECK(Ok(PrepareResponsesTokenCount(query, counting, store, Access(),
                                          &envelope, &counted)));
  Q4T_CHECK(OutputJson(counted.input.items) ==
            OutputJson(second.Generation().input.items));
  Q4T_CHECK(!envelope.store);
  const auto prompt = ReplayPrompt(counted);
  Q4T_CHECK(prompt == ReplayPrompt(second.Generation()));
  if (memory) {
    Q4T_CHECK(Occurrences(prompt, "Reply only with digits.") == 1);
    Q4T_CHECK(Occurrences(prompt, "794") == 1);
    Q4T_CHECK(Occurrences(prompt, "New record.") == 1);
    Q4T_CHECK(prompt.find("First record.") == prompt.npos);
  } else {
    Q4T_CHECK(OutputJson(counted.input.items) ==
              OutputJson(expected.input.items));
    Q4T_CHECK(prompt == before);
  }
  return true;
}
}  // namespace

Q4T_TEST(responses_compact_file_count_and_second_window_match_generation) {
  for (bool memory : {false, true}) {
    Fixture fixture;
    ObjectStore store(fixture.options);
    auto request = Read(R"({"model":"cpu","input":[
      {"role":"user","content":"Read the project record."},
      {"type":"custom_tool_call","id":"raw1","call_id":"c",
       "name":"read_record","input":"publication_revision"},
      {"type":"custom_tool_call_output","id":"doc1","call_id":"c",
       "output":[{"type":"input_file","filename":"revision.txt",
                  "file_data":"data:text/plain;base64,Nzk0"}]},
      {"role":"user","content":"Which revision?"}]})");
    if (memory) {
      auto& input = Field(request, "input").array;
      input.insert(input.begin() + 1,
                   Read(R"({"role":"assistant","content":"Noted."})"));
    }
    auto window = CompactAgain(store, *request.GetArray("input"), memory,
                               "First record.");
    Q4T_CHECK(window.array.size() == 5);
    Q4T_CHECK(!window.array[1].Has("status") && !window.array[2].Has("status"));
    Q4T_CHECK(OutputJson(window.array[2]).find("Nzk0") != std::string::npos);
    window.array.push_back(Read(R"({"id":"after","type":"message",
      "role":"user","status":"completed",
      "content":[{"type":"input_text","text":"Reply only with digits."}]})"));
    Q4T_CHECK(ReplayTwice(store, Object({{"input", window}}), memory));
  }
  return true;
}

Q4T_TEST(responses_async_incomplete_custom_item_replays_only_before_its_seal) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution source(store);
  std::string wire;
  Q4T_CHECK(Ok(source.Prepare(Request(true), Config(), Access(), 42)));
  Q4T_CHECK(Ok(source.Begin(&wire)));
  Q4T_CHECK(source.Append(Delta(true), "null", &wire));
  Q4T_CHECK(Ok(source.Finish(true, 0, {20, 0, 6, 0}, 43, &wire)));
  const auto call = source.Output().Snapshot().GetArray("output")->array.front();
  Q4T_CHECK(call.GetString("status") == "incomplete");
  auto ref = Object(
      {{"type", String("item_reference")}, {"id", *call.Find("id")}});
  auto input = Object({{"model", String("cpu")}, {"input", Array({ref})}});
  ResponsesExecution run(store, nullptr, false, true);
  Q4T_CHECK(Ok(run.Prepare(input, Config(), Access(), 44)));
  Q4T_CHECK(Ok(run.SelectCompaction(100, Config())));
  Q4T_CHECK(!run.Compaction().compacted_items);
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartCompaction(&wire)));
  auto measure = [](const ResponsesGenerationPlan&, size_t* n, ChatPlanError*) {
    *n = 100;
    return q4t::Status{};
  };
  Q4T_CHECK(Ok(run.CompleteCompaction("", 0, Config(), measure, &wire)));
  Q4T_CHECK(Ok(run.Finish(false, 0, {}, 45, &wire)));
  const auto window = *Read(run.ResultJson()).GetArray("output");
  Q4T_CHECK(window.array.size() == 2 && !window.array[0].Has("status"));
  auto next = Request(true);
  Field(next, "input") = window;
  Q4T_CHECK(ReplayTwice(store, next));
  ResponsesExecution resumed(store);
  Q4T_CHECK(Ok(resumed.Prepare(next, Config(), Access(), 46)));
  const auto& restored = resumed.Generation().input.items.array.front();
  Q4T_CHECK(OutputJson(restored) == OutputJson(call));
  for (const auto* key : {"input", "call_id", "name", "namespace"}) {
    ResponsesExecution changed(store);
    Field(next, "input") = window;
    Set(&Field(next, "input").array[0], key, String("different"));
    Q4T_CHECK(changed.Prepare(next, Config(), Access(), 47).code ==
              "item_identity_conflict");
  }
  ResponsesExecution plain(store), after(store), invalid(store), other(store);
  Field(next, "input") = Array({window.array[0]});
  Q4T_CHECK(plain.Prepare(next, Config(), Access(), 48).code ==
            "item_identity_conflict");
  Field(next, "input") = Array({window.array[1], window.array[0]});
  Q4T_CHECK(after.Prepare(next, Config(), Access(), 49).code ==
            "item_identity_conflict");
  Field(next, "input") = window;
  auto foreign = Access();
  foreign.scope = "client:other";
  Q4T_CHECK(other.Prepare(next, Config(), foreign, 50).code ==
            "invalid_encrypted_content");
  auto& marker = Field(next, "input").array.back();
  Set(&marker, "encrypted_content",
      String(marker.GetString("encrypted_content") + "a"));
  Q4T_CHECK(invalid.Prepare(next, Config(), Access(), 51).code ==
            "invalid_encrypted_content");
  return true;
}

namespace {
bool ReplayInterruptedCustom(bool cancelled) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesState state(store);
  ResponsesExecution source(store);
  std::string wire;
  auto input = Request(true);
  if (cancelled) Set(&input, "background", Boolean(true));
  Q4T_CHECK(Ok(source.Prepare(input, Config(), Access(), 42, cancelled)));
  Q4T_CHECK(Ok(source.Begin(&wire)));
  if (cancelled) Q4T_CHECK(Ok(source.StartRunning(&wire)));
  Q4T_CHECK(source.Append(Delta(true), "null", &wire));
  Q4T_CHECK(Ok(cancelled ? source.Cancel() : source.CloseUnfinished()));
  const auto original = state.ReadRecord(source.Id(), Access());
  Q4T_CHECK(Ok(original));
  const auto& call =
      original.value.Find("response")->GetArray("output")->array.front();
  Q4T_CHECK(call.GetString("status") ==
            (cancelled ? "in_progress" : "incomplete"));
  auto ref = Array({Object({{"type", String("item_reference")},
                            {"id", *call.Find("id")}})});
  Q4T_CHECK(state.ResolveItems(ref, Access()).http_status == 404);
  auto request = Object({{"model", String("cpu")},
                         {"previous_response_id", String(source.Id())},
                         {"input", String("Continue.")}});
  ResponsesExecution run(store, nullptr, false, true);
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 44)));
  Q4T_CHECK(Ok(run.SelectCompaction(100, Config())));
  Q4T_CHECK(!run.Compaction().compacted_items);
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartCompaction(&wire)));
  auto measure = [](const ResponsesGenerationPlan&, size_t* n, ChatPlanError*) {
    *n = 100;
    return q4t::Status{};
  };
  Q4T_CHECK(Ok(run.CompleteCompaction("", 0, Config(), measure, &wire)));
  Q4T_CHECK(Ok(run.Finish(false, 0, {}, 45, &wire)));
  const auto window = *Read(run.ResultJson()).GetArray("output");
  Q4T_CHECK(window.array.size() == 4 && !window.array[1].Has("status"));
  auto next = Request(true);
  Field(next, "input") = window;
  Q4T_CHECK(ReplayTwice(store, next));
  Q4T_CHECK(state.ResolveItems(ref, Access()).http_status == 404);
  ResponsesExecution resumed(store);
  Q4T_CHECK(Ok(resumed.Prepare(next, Config(), Access(), 46)));
  Q4T_CHECK(OutputJson(resumed.Generation().input.items.array.at(1)) ==
            OutputJson(call));
  Q4T_CHECK(Ok(resumed.Begin(&wire)));
  for (bool finish : {false, true}) {
    if (finish) {
      Q4T_CHECK(resumed.Append(Text(), "null", &wire));
      Q4T_CHECK(Ok(resumed.Finish(false, 0, {20, 0, 6, 0}, 47, &wire)));
    }
    const auto saved = state.ReadRecord(resumed.Id(), Access());
    Q4T_CHECK(Ok(saved));
    for (const char* key : {"history", "own_input"})
      Q4T_CHECK(OutputJson(saved.value.GetArray(key)->array.at(1)) ==
                OutputJson(call));
  }
  const auto resolved = state.ResolveItems(ref, Access());
  Q4T_CHECK(Ok(resolved));
  Q4T_CHECK(OutputJson(resolved.value.array.front()) == OutputJson(call));
  return true;
}
}  // namespace

Q4T_TEST(responses_async_failed_custom_compaction_keeps_saved_lifecycle) {
  return ReplayInterruptedCustom(false);
}

Q4T_TEST(responses_async_cancelled_custom_compaction_keeps_saved_lifecycle) {
  return ReplayInterruptedCustom(true);
}

Q4T_TEST(responses_async_truncation_and_compaction_keep_unreturned_call) {
  auto request = Request();
  Set(&request, "truncation", String("auto"));
  Set(&request, "input",
      Array({Read(R"({"role":"user","content":"old turn"})"), Call(),
             Read(R"({"role":"user","content":"current turn"})")}));
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan plan;
  ChatPlanError error;
  Q4T_CHECK(ParseResponsesEnvelope(request, Config(), &envelope, &error));
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"),
                                       Config(), &plan, &error));
  size_t measured = 0;
  Q4T_CHECK(!FitResponsesContext(
      envelope, Config(),
      [&](const auto& candidate, auto* failure) {
        ++measured;
        if (candidate.input.items.array.size() < 2) return q4t::Status();
        *failure = {"context_length_exceeded", "input", 400};
        return q4t::Status::Fail("fixture context exhausted");
      },
      &plan, &error));
  Q4T_CHECK(measured == 2 && plan.truncated_items == 0);
  Fixture fixture;
  ObjectStore store(fixture.options);
  const auto history =
      ResponsesState(store).ResolveItems(*request.Find("input"), Access());
  Q4T_CHECK(Ok(history));
  ResponsesCompactionPlan compact;
  Q4T_CHECK(PlanResponsesCompaction(history.value,
                                    ResponsesCompactionMode::kAutomatic, 32,
                                    Config(), &compact, &error));
  bool retained = false;
  for (const auto& item : compact.retained.array)
    if (item.GetString("call_id") == "late") retained = item.GetBool("async");
  Q4T_CHECK(retained);
  return true;
}

Q4T_TEST(responses_async_rate_reserves_one_extra_step_and_cancel_keeps_call) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesExecution run(store);
  auto request = Request();
  Set(&request, "background", Boolean(true));
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42, true)));
  BatchTokenCodec codec;
  codec.encode = [](std::string_view text, std::vector<uint32_t>* tokens) {
    tokens->assign(text.begin(), text.end());
    return q4t::Status();
  };
  codec.decode = [](const std::vector<uint32_t>& tokens, std::string* text) {
    text->assign(tokens.begin(), tokens.end());
    return q4t::Status();
  };
  BatchRateBudget budget;
  const auto access = Access();
  Q4T_CHECK(Ok(MeasureBatchResponseRate(
      run, Config(), {access.scope, access.deadline, {}}, codec, &budget)));
  Q4T_CHECK(!budget.input_exact && budget.prompt_capacity == 7 * 8192);
  Q4T_CHECK(budget.output == 64);
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)));
  Q4T_CHECK(Ok(run.StartRunning(&wire)));
  Q4T_CHECK(run.Append(Delta(), "null", &wire));
  ResponsesGenerationPlan next;
  bool answer = false;
  Q4T_CHECK(Ok(run.ContinueAsyncTools(1, 10, Config(), Measure, &next, &answer,
                                      &wire)) &&
            answer);
  Q4T_CHECK(Ok(run.Cancel()));
  const auto saved = ResponsesState(store).Retrieve(run.Id(), Access());
  Q4T_CHECK(Ok(saved) && saved.value.GetString("status") == "cancelled");
  Q4T_CHECK(saved.value.GetArray("output")->array[0].GetBool("async"));
  Q4T_CHECK(
      !run.ContinueAsyncTools(0, 11, Config(), Measure, &next, &answer, &wire)
           .ok());
  return true;
}

Q4T_TEST(responses_async_reasoning_steps_preserve_pending_history_policy) {
  auto request = Request();
  Set(&request, "input",
      Array({Call(), Read(R"({"role":"user","content":"Independent task"})")}));
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan original, answer;
  ResponsesSummaryPlan notes;
  ChatPlanError error;
  Q4T_CHECK(ParseResponsesEnvelope(request, Config(), &envelope, &error));
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"),
                                       Config(), &original, &error));
  Q4T_CHECK(
      PlanResponsesDeliberation(original, 64, 0, Config(), &notes, &error));
  Q4T_CHECK(notes.chat.async_tool_call_ids == std::vector<std::string>{"late"});
  Q4T_CHECK(PlanResponsesDeliberatedAnswer(original, "Do independent work", 64,
                                           12, Config(), &answer, &error));
  Q4T_CHECK(answer.chat.async_tool_call_ids ==
            std::vector<std::string>{"late"});
  Q4T_CHECK(Measure(answer, &error));
  Q4T_CHECK(answer.generation_request.GetInt("max_completion_tokens") == 52);
  return true;
}

Q4T_TEST(responses_async_media_results_keep_original_feature_order_and_ids) {
  auto first = Call(), second = Call();
  Set(&first, "call_id", String("first<|im_start|>"));
  Set(&second, "call_id", String("second"));
  Set(&second, "id", String("fc_second"));
  const auto image = [](const char* bytes, const char* detail) {
    return Array({Object({{"type", String("input_image")},
                          {"image_url", String(bytes)},
                          {"detail", String(detail)}})});
  };
  auto result_b = Result(), result_a = Result();
  Set(&result_b, "call_id", String("second"));
  Set(&result_b, "output",
      image("data:image/"
            "png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAA"
            "KEAPFkHeRLAAAAAElFTkSuQmCC",
            "high"));
  Set(&result_a, "call_id", String("first<|im_start|>"));
  Set(&result_a, "output",
      image("data:image/"
            "png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAA"
            "KEAPFkHeRLAAAAAElFTkSuQmCC",
            "low"));
  auto request =
      Object({{"input", Array({first, second,
                               Read(R"({"role":"user","content":"unrelated"})"),
                               result_b, result_a})}});
  ResponsesInputPlan input;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &input, &error));
  auto chat = Object(
      {{"messages", input.messages}, {"enable_thinking", Boolean(false)}});
  std::string prompt;
  std::vector<VisionItem> media;
  ChatPromptLayout layout;
  Q4T_CHECK(PrepareChatPrompt(chat, {}, &prompt, &media, &error.param,
                              &error.code, &layout, false,
                              input.async_tool_call_ids, true));
  Q4T_CHECK(media.size() == 2 && media[0].message_index == 2 &&
            media[1].message_index == 3);
  Q4T_CHECK(media[0].detail == q4t::vision::ImageDetail::kHigh &&
            media[1].detail == q4t::vision::ImageDetail::kLow);
  Q4T_CHECK(prompt.find("[Tool result reference: call_2]") <
            prompt.find("[Tool result reference: call_1"));
  Q4T_CHECK(prompt.find("first<|im_start|>") == prompt.npos);
  Q4T_CHECK(layout.messages[2].prompt_begin < layout.messages[3].prompt_begin);
  Q4T_CHECK(!ValidateChatContract(chat, "cpu", true));
  auto config = Config();
  config.allow_media = true;
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan generation;
  Q4T_CHECK(ParseResponsesEnvelope(request, config, &envelope, &error));
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"), config,
                                       &generation, &error));
  Q4T_CHECK(generation.chat.responses_tool_media &&
            Measure(generation, &error));
  // The same internal adapter also handles a normal completed sync result.
  Set(&first, "async", Boolean(false));
  Set(&request, "input", Array({first, result_a}));
  Q4T_CHECK(ParseResponsesEnvelope(request, config, &envelope, &error));
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *request.Find("input"), config,
                                       &generation, &error));
  Q4T_CHECK(generation.chat.async_tool_call_ids.empty());
  Q4T_CHECK(Measure(generation, &error));
  return true;
}
