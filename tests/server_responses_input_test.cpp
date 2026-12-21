#include "q4t/server/responses_input.h"

#include <algorithm>

#include "../src/server/responses_json.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/chat_template.h"
#include "q4t/server/chat_tool_history.h"
#include "q4t/server/output_constraints.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/request_json.h"
#include "q4t/test.h"

namespace {
using q4t::io::Json;
using namespace q4t::server;
Json Read(const std::string& text) {
  Json value;
  const auto status = q4t::io::ParseJson(text, &value, true, kSchemaJsonLimits);
  if (!status) throw std::runtime_error(status.message());
  return value;
}
bool Input(const std::string& text, ResponsesInputPlan* plan,
           ChatPlanError* error) {
  return NormalizeResponsesInput(Read(text), plan, error).ok();
}

Q4T_TEST(responses_resolved_history_checks_offsets_before_rendering) {
  ResponsesInputPlan plan;
  ChatPlanError error;
  for (const auto* index : {"3", "4", "1.5", "0"}) {
    const auto text = std::string(
        R"({"input":[{"role":"assistant","content":[
          {"type":"output_text","text":"中🌱","annotations":[
          {"type":"url_citation","title":"x","url":"doc:a",
           "start_index":0,"end_index":)") + index + "}]}]}]}";
    Q4T_CHECK(!Input(text, &plan, &error));
    Q4T_CHECK(error.http_status == 400 && error.code == "invalid_request" &&
              error.param == "input[0].content[0].annotations[0].end_index");
  }
  Q4T_CHECK(!Input(R"({"input":[{"role":"assistant","content":[
    {"type":"output_text","text":"a","logprobs":[{}]}]}]})", &plan, &error));
  Q4T_CHECK(error.param == "input[0].content[0].logprobs[0].logprob");
  return true;
}

Q4T_TEST(responses_optional_function_output_id_uses_pending_owner) {
  auto request = Read(R"({"input":[
    {"type":"function_call","call_id":"a","name":"read","arguments":"{}",
     "namespace":"project"},
    {"type":"function_call","call_id":"b","name":"read","arguments":"{}",
     "namespace":"release"},
    {"type":"function_call_output","namespace":"release","output":"b"},
    {"type":"function_call_output","call_id":null,"name":null,
     "namespace":null,"caller":{"type":"direct"},"output":"a"}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(plan.items.array[2].GetString("call_id") == "b" &&
            plan.items.array[3].GetString("call_id") == "a");
  Q4T_CHECK(!request.GetArray("input")->array[2].Has("call_id"));
  auto& items = request.object.front().second.array;
  const auto second = items[2];
  // Isolate each bad output. A second unqualified result would itself be
  // ambiguous when the first entry fails to consume a call.
  items[3] = Read(R"({"type":"function_call_output","call_id":"a",
                      "output":"a"})");
  for (const auto* invalid :
       {R"({"type":"function_call_output","output":"ambiguous"})",
        R"({"type":"function_call_output","name":"read","output":"x"})",
        R"({"type":"function_call_output","name":"write","output":"x"})",
        R"({"type":"function_call_output","namespace":"other","output":"x"})",
        R"({"type":"function_call_output","call_id":"","output":"x"})",
        R"({"type":"function_call_output","call_id":"bad","output":"x"})",
        R"({"type":"function_call_output","call_id":4,"output":"x"})",
        R"({"type":"custom_tool_call_output","output":"x"})"}) {
    items[2] = Read(invalid);
    Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
    Q4T_CHECK(error.param == "input[2].call_id");
  }
  items[2] = second;
  items.push_back(second);
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error) &&
            error.param == "input[4].call_id");
  items = {second, items[1]};
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error) &&
            error.param == "input[0].call_id");
  return true;
}

Q4T_TEST(responses_optional_function_output_requires_same_program_parent) {
  auto request = Read(R"({"input":[
    {"type":"program","id":"p","call_id":"parent","code":"pass",
     "fingerprint":"history-only"},
    {"type":"function_call","call_id":"child","name":"read","arguments":"{}",
     "caller":{"type":"program","caller_id":"parent"}},
    {"type":"function_call_output","output":"ok",
     "caller":{"type":"program","caller_id":"parent"}}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(plan.items.array.back().GetString("call_id") == "child");
  auto& items = request.object.front().second.array;
  for (const auto* invalid :
       {R"({"type":"function_call_output","output":"ok"})",
        R"({"type":"function_call_output","output":"ok","caller":null})",
        R"({"type":"function_call_output","output":"ok",
            "caller":{"type":"program","caller_id":"wrong"}})"}) {
    items[2] = Read(invalid);
    Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error) &&
              error.param == "input[2].call_id");
  }
  return true;
}

Q4T_TEST(responses_consecutive_synchronous_tool_rounds_keep_call_boundaries) {
  const auto prior = Read(R"({"type":"function_call","call_id":"first",
                             "name":"read","arguments":"{}"})");
  const auto reply = Read(R"({"type":"function_call_output","call_id":"first",
                             "output":"one"})");
  const auto next = Read(R"({"type":"function_call","call_id":"second",
                            "name":"read","arguments":"{}"})");
  const auto end = Read(R"({"type":"function_call_output","call_id":"second",
                            "output":"two"})");
  auto request = Read(R"({"input":[]})");
  auto& history = request.object.front().second.array;
  history = {prior, reply, next, end};
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  const auto& messages = plan.messages.array;
  Q4T_CHECK(messages.size() == 4 &&
            messages[0].GetArray("tool_calls")->array.size() == 1 &&
            messages[1].GetString("tool_call_id") == "first" &&
            messages[2].GetArray("tool_calls")->array.size() == 1 &&
            messages[3].GetString("tool_call_id") == "second");
  const auto pending = Read(R"({"type":"function_call","call_id":"pending",
                               "name":"read","arguments":"{}"})");
  history.insert(history.begin() + 1, pending);
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  history = {prior, reply, next, reply};
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  return true;
}
Q4T_TEST(responses_only_waiting_for_this_child_allows_interleaved_reply) {
  auto request = Read(R"({"input":[
    {"type":"multi_agent_call","action":"wait_agent","call_id":"wait",
     "arguments":"{\"target\":\"root/reader\"}","agent":{"agent_name":"root"}},
    {"type":"message","role":"assistant","status":"completed","id":"msg_1",
     "agent":{"agent_name":"root/reader"},
     "content":[{"type":"output_text","text":"child","annotations":[]}]},
    {"type":"multi_agent_call_output","action":"wait_agent","call_id":"wait",
     "output":[{"type":"output_text","text":"answer"}]}]})");
  auto& items = request.object.front().second.array;
  const auto call = items[0], child = items[1], result = items[2];
  ResponsesInputPlan plan;
  ChatPlanError error;
  const auto normalize = [&] {
    return NormalizeResponsesInput(request, &plan, &error, false, false, false,
                                   nullptr, false, nullptr, true);
  };
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(normalize() && plan.messages.array.size() == 2);
  Q4T_CHECK(OutputJson(plan.items) == OutputJson(*request.Find("input")));
  Q4T_CHECK(plan.messages.array[1].GetString("role") == "tool");
  Q4T_CHECK(plan.messages.array[1].GetString("tool_call_id") == "wait");
  Q4T_CHECK(plan.messages.array[1].GetString("content").find("answer") !=
            std::string::npos);
  const auto rendered = OutputJson(plan.messages);
  items = {call, result};
  Q4T_CHECK(normalize() && OutputJson(plan.messages) == rendered);
  items = {call, result, child};
  Q4T_CHECK(normalize() && OutputJson(plan.messages).find("[Agent message]") !=
                               std::string::npos);

  items = {call, child};
  Q4T_CHECK(!normalize() && error.param == "input[0]");
  for (const char* name : {"root", "root/other", "root/reader/other"}) {
    auto other = child;
    responses_detail::Set(
        &other, "agent",
        Read(std::string(R"({"agent_name":")") + name + R"("})"));
    items = {call, other, result};
    Q4T_CHECK(!normalize() && error.param == "input[0]");
  }
  auto other = child;
  responses_detail::Set(&other, "id", Read(R"("msg_2")"));
  items = {call, child, other, result};
  Q4T_CHECK(!normalize());
  responses_detail::Set(&other, "unknown", Read("true"));
  items = {call, other, result};
  Q4T_CHECK(!normalize());
  items = {Read(R"({"type":"function_call","name":"wait_agent",
                    "arguments":"{\"target\":\"root/reader\"}",
                    "call_id":"wait"})"),
           child, Read(R"({"type":"function_call_output","call_id":"wait",
                           "output":"answer"})")};
  Q4T_CHECK(!normalize() && error.param == "input[0]");
  return true;
}

Q4T_TEST(responses_multi_agent_history_validates_and_renders_typed_pairs) {
  auto request = Read(R"({"input":[
    {"type":"multi_agent_call","action":"list_agents","call_id":"ac",
     "id":null,"arguments":"{}","agent":{"agent_name":"root"}},
    {"type":"multi_agent_call_output","action":"list_agents","call_id":"ac",
     "output":[{"type":"output_text","text":"worker-one","annotations":[]}]}
  ]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  const auto normalize = [&](bool selected) {
    return NormalizeResponsesInput(request, &plan, &error, false, false, false,
                                   nullptr, false, nullptr, selected);
  };
  Q4T_CHECK(!normalize(false));
  Q4T_CHECK(normalize(true));
  Q4T_CHECK(OutputJson(plan.items) == OutputJson(*request.Find("input")));
  Q4T_CHECK(plan.messages.array.size() == 2);
  const auto& call = plan.messages.array[0].GetArray("tool_calls")->array[0];
  Q4T_CHECK(call.GetString("id") == "ac");
  Q4T_CHECK(call.Find("function")->GetString("name") == "multi_agent_list_agents");
  Q4T_CHECK(plan.messages.array[1].GetString("role") == "tool");
  Q4T_CHECK(plan.messages.array[1].GetString("tool_call_id") == "ac");
  Q4T_CHECK(plan.messages.array[1].GetString("content").find("worker-one") !=
            std::string::npos);
  Q4T_CHECK(Read(plan.messages.array[1].GetString("content"))
                .Find("call_agent")->GetString("agent_name") == "root");
  auto& items = request.object.at(0).second.array;
  const auto messages = OutputJson(plan.messages);
  items[1].object.emplace_back("id", Read(R"("item_other_id")"));
  Q4T_CHECK(normalize(true) && OutputJson(plan.messages) == messages);
  items[1] = Read(R"({"type":"multi_agent_call_output","action":"wait_agent",
                      "call_id":"ac","output":[]})");
  Q4T_CHECK(!normalize(true) && error.param == "input[1].call_id");
  items[0] = Read(R"({"type":"multi_agent_call","action":"bad_action",
                      "call_id":"ac","arguments":"{}"})");
  Q4T_CHECK(!normalize(true));
  return true;
}
}  // namespace

Q4T_TEST(responses_input_malformed_tool_type_is_not_unresolved_capability) {
  for (const auto* definition : {"{}", "null", "42", R"({"type":null})",
                                 R"({"type":true})", R"({"type":""})"}) {
    Json tools, choice;
    ChatPlanError error;
    Q4T_CHECK(!NormalizeResponsesTools(
        Read(std::string("{\"tools\":[") + definition + "]}"), &tools, &choice,
        &error));
    Q4T_CHECK(error.http_status == 400 && error.code == "invalid_request" &&
              error.param.starts_with("tools[0]"));
  }
  return true;
}

Q4T_TEST(responses_input_web_history_preserves_observed_status_and_action) {
  for (const std::string state :
       {"in_progress", "searching", "failed", "incomplete", "completed"}) {
    const auto item =
        std::string(R"({"id":"ws_old","type":"web_search_call",)") +
        R"("action":{"type":"search","query":"release"},"status":")" + state +
        R"("})";
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(Input(R"({"input":[)" + item + "]}", &plan, &error));
    Q4T_CHECK(plan.messages.array.size() == 2);
    const auto& call =
        plan.messages.array.front().GetArray("tool_calls")->array.front();
    const auto& reply = plan.messages.array.back();
    Q4T_CHECK(Read(call.Find("function")->GetString("arguments"))
                  .GetString("query") == "release");
    const auto result = Read(reply.GetString("content"));
    Q4T_CHECK(reply.GetString("tool_call_id") == call.GetString("id") &&
              result.GetString("status") == state &&
              !result.GetBool("results_available", true) &&
              result.Find("retrieved_sources")->IsNull());
  }
  return true;
}

Q4T_TEST(responses_input_interpreter_status_and_unknown_code_round_trip) {
  for (const std::string state :
       {"in_progress", "interpreting", "failed", "incomplete", "completed"}) {
    const auto item =
        std::string(R"({"type":"code_interpreter_call","id":"ci_old",)") +
        R"("container_id":"cntr_old","code":null,"outputs":null,"status":")" +
        state + R"("})";
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(Input(R"({"input":[)" + item + "]}", &plan, &error));
    Q4T_CHECK(plan.messages.array.size() == 2);
    const auto& call =
        plan.messages.array.front().GetArray("tool_calls")->array.front();
    const auto args = Read(call.Find("function")->GetString("arguments"));
    Q4T_CHECK(args.Find("code") && args.Find("code")->IsNull());
    const auto& reply = plan.messages.array.back();
    const auto result = Read(reply.GetString("content"));
    Q4T_CHECK(reply.GetString("tool_call_id") == call.GetString("id") &&
              result.GetString("status") == state &&
              result.GetString("container_id") == "cntr_old" &&
              result.Find("outputs")->IsNull());
  }
  return true;
}

Q4T_TEST(responses_input_hosted_history_keeps_later_client_call_independent) {
  const auto request = R"({"input":[
    {"type":"code_interpreter_call","id":"ci_old","status":"completed",
     "container_id":"cntr_old","code":"6+0","outputs":[]},
    {"type":"function_call","name":"read_release","call_id":"history_python_0",
     "arguments":"{}"},
    {"type":"function_call_output","call_id":"history_python_0","output":"668"}]})";
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Input(request, &plan, &error));
  std::vector<std::string> ids;
  std::vector<std::string> outputs;
  for (const auto& message : plan.messages.array) {
    if (const auto* calls = message.GetArray("tool_calls")) {
      for (const auto& call : calls->array) ids.push_back(call.GetString("id"));
    } else if (message.GetString("role") == "tool") {
      outputs.push_back(message.GetString("tool_call_id"));
    }
  }
  Q4T_CHECK(ids.size() == 2 && ids == outputs && ids[0] != ids[1] &&
            ids[1] == "history_python_0" &&
            plan.messages.array.back().GetString("content") == "668");
  return true;
}

Q4T_TEST(responses_input_tool_status_is_specific_to_its_item_type) {
  for (const auto* item : {
           R"({"type":"web_search_call","id":"ws","status":"interpreting",
               "action":{"type":"search","query":"release"}})",
           R"({"type":"code_interpreter_call","id":"ci","status":"searching",
               "container_id":"cntr_old","code":null,"outputs":null})",
           R"({"type":"file_search_call","id":"fs","status":"interpreting",
               "queries":["release"]})",
           R"({"type":"function_call","call_id":"call_a","name":"read_release",
               "arguments":"{}","status":"failed"})"}) {
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(
        !Input(std::string(R"({"input":[)") + item + "]}", &plan, &error));
    Q4T_CHECK(error.code == "invalid_request" && error.http_status == 400 &&
              error.param.starts_with("input[0]") && plan.messages.IsNull());
  }
  return true;
}

Q4T_TEST(responses_input_instructions_roles_and_original_metadata) {
  const auto request = Read(R"({"instructions":"总规则",
    "input":[{"role":"developer","content":"补充规则"},
      {"role":"user","content":[{"type":"input_text","text":"用户内容"}]},
      {"type":"message","id":"msg_old","role":"assistant",
       "status":"completed","phase":"commentary",
       "content":[{"type":"output_text","text":"说明",
         "annotations":[],"logprobs":[]}]}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(plan.messages.array.size() == 4);
  Q4T_CHECK(plan.messages.array[0].GetString("role") == "developer");
  Q4T_CHECK(plan.messages.array[0].GetString("content") == "总规则");
  Q4T_CHECK(plan.items.array[2].GetString("id") == "msg_old");
  Q4T_CHECK(plan.items.array[2].GetString("phase") == "commentary");
  Q4T_CHECK(plan.messages.array[3].GetArray("content")->array[0].GetString(
                "text") == "[Response phase: commentary]\n");
  Q4T_CHECK(ValidateChatMessageProfile(plan.messages));
  std::string param = "messages[0].content";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "instructions");
  param = "messages[2].content[0].text";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "input[1].content[0].text");
  return true;
}

Q4T_TEST(responses_budget_errors_use_public_field_names) {
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Input(R"({"input":"text"})", &plan, &error));
  std::string param = "messages";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "input");
  param = "max_completion_tokens";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "max_output_tokens");
  param = "temperature";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "temperature");
  return true;
}

Q4T_TEST(responses_input_plain_text_empty_parts_and_refusal_order) {
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Input(R"({"input":"中文\n🙂"})", &plan, &error));
  Q4T_CHECK(plan.messages.array[0].GetString("content") == "中文\n🙂");
  Q4T_CHECK(Input(R"({"input":[{"role":"user","content":[]},
    {"role":"assistant","content":[
       {"type":"output_text","text":"之前"},
       {"type":"refusal","refusal":"拒绝部分"},
       {"type":"output_text","text":"之后"}]}]})",
                  &plan, &error));
  Q4T_CHECK(plan.messages.array.size() == 2);
  Q4T_CHECK(plan.messages.array[0].GetString("content") == "");
  const auto* parts = plan.messages.array[1].GetArray("content");
  Q4T_CHECK(parts && parts->array.size() == 3);
  Q4T_CHECK(parts->array[0].GetString("text") == "之前" &&
            parts->array[1].GetString("type") == "refusal" &&
            parts->array[1].GetString("refusal") == "拒绝部分" &&
            parts->array[2].GetString("text") == "之后");
  Q4T_CHECK(plan.message_paths == std::vector<std::string>(
                {"input[0]", "input[1]"}));
  std::string param = "messages[1].content[2].text";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "input[1].content[2].text");
  Q4T_CHECK(ValidateChatMessageProfile(plan.messages));
  return true;
}

Q4T_TEST(responses_input_reasoning_parallel_calls_and_reverse_results) {
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Input(R"({"input":[{"role":"user","content":"资料查询"},
    {"type":"reasoning","id":"rs_a","summary":[],
     "content":[{"type":"reasoning_text","text":"需要两份资料"}]},
    {"type":"function_call","call_id":"a","name":"read","arguments":
     "{\"limit\":9007199254740993,\"path\":\"A\"}"},
    {"type":"function_call","call_id":"b","name":"read","arguments":
     "{\"path\":\"B\"}"},
    {"type":"function_call_output","call_id":"b","name":"read","output":"乙"},
    {"type":"function_call_output","call_id":"a","output":
     [{"type":"input_text","text":"甲"}]}]})",
                  &plan, &error));
  Q4T_CHECK(plan.messages.array.size() == 4);
  const auto& assistant = plan.messages.array[1];
  Q4T_CHECK(assistant.GetString("reasoning") == "需要两份资料");
  Q4T_CHECK(assistant.GetArray("tool_calls")
                ->array[0]
                .Find("function")
                ->GetString("arguments")
                .find("9007199254740993") != std::string::npos);
  std::vector<size_t> order;
  Q4T_CHECK(PlanToolResultOrder(plan.messages, &order));
  Q4T_CHECK(order == std::vector<size_t>({0, 1, 3, 2}));
  Q4T_CHECK(plan.items.array[4].GetString("call_id") == "b");
  return true;
}

Q4T_TEST(responses_input_custom_history_keeps_unstructured_bytes) {
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Input(R"({"input":[{"type":"custom_tool_call","call_id":"c",
    "name":"query","input":"not JSON\n中文 <think>"},
    {"type":"custom_tool_call_output","call_id":"c","output":"result"}]})",
                  &plan, &error));
  Q4T_CHECK(plan.messages.array[0]
                .GetArray("tool_calls")
                ->array[0]
                .Find("custom")
                ->GetString("input") == "not JSON\n中文 <think>");
  Q4T_CHECK(PlanToolResultOrder(plan.messages));
  return true;
}

Q4T_TEST(responses_input_rejected_arguments_need_their_actual_tool_result) {
  const auto request = [](bool async, bool complete) {
    std::string raw =
        R"({"input":[{"type":"function_call","call_id":"c","name":"read","arguments":"{\"path\":" )";
    if (async) raw += R"(,"async":true)";
    raw += '}';
    if (complete)
      raw +=
          R"(,{"type":"function_call_output","call_id":"c","output":"Missing path"})";
    return raw + "]}";
  };
  ResponsesInputPlan plan;
  ChatPlanError error;
  for (bool async : {false, true}) {
    Q4T_CHECK(Input(request(async, true), &plan, &error));
    Q4T_CHECK(plan.messages.array.size() == 2);
    const auto& call = plan.messages.array[0].GetArray("tool_calls")->array[0];
    Q4T_CHECK(call.Find("function")->GetString("arguments") == "{\"path\":");
    Q4T_CHECK(plan.messages.array[1].GetString("content") == "Missing path");
    Q4T_CHECK(!Input(request(async, false), &plan, &error));
    Q4T_CHECK(plan.messages.IsNull() && error.http_status == 400);
    if (async) Q4T_CHECK(error.param == "input[0].arguments");
  }
  return true;
}

Q4T_TEST(responses_input_missing_result_points_to_unanswered_invocation) {
  ResponsesInputPlan plan;
  ChatPlanError error;
  auto request = Read(R"({"input":[
    {"type":"function_call","call_id":"old","name":"read","arguments":"{}"},
    {"type":"function_call_output","call_id":"old","output":"done"},
    {"type":"reasoning","id":"rs_a","summary":[]},
    {"type":"function_call","call_id":"a","name":"read","arguments":"{}"},
    {"type":"custom_tool_call","call_id":"b","name":"video","input":"file"},
    {"type":"function_call_output","call_id":"a","output":"794"}]})");
  const auto missing = [&](const std::string& path) {
    return !NormalizeResponsesInput(request, &plan, &error) &&
           error.http_status == 400 && error.param == path &&
           plan.messages.IsNull();
  };
  Q4T_CHECK(missing("input[4]"));
  auto& items = responses_detail::Field(request, "input").array;
  items.back() = Read(R"({"type":"custom_tool_call_output","call_id":"b",
                          "output":"first and last colors"})");
  Q4T_CHECK(missing("input[3]"));
  items.push_back(Read(R"({"role":"user","content":"continue"})"));
  items.push_back(Read(R"({"role":"developer","content":"wait"})"));
  Q4T_CHECK(missing("input[3]"));
  return true;
}

Q4T_TEST(responses_input_invalid_tools_never_fabricate_results) {
  for (
      const auto* input :
      {R"([{"type":"function_call_output","call_id":"missing","output":"x"}])",
       R"([{"type":"function_call","call_id":"c","name":"read","arguments":"{}"}])",
       R"([{"type":"function_call","call_id":"c","name":"read","arguments":"{"}])",
       R"([{"type":"function_call","call_id":"c","name":"read","arguments":"{}"},
          {"type":"custom_tool_call_output","call_id":"c","output":"x"}])",
       R"([{"type":"function_call","call_id":"c","name":"read","arguments":"{}"},
          {"type":"function_call_output","call_id":"c","name":"wrong","output":"x"}])",
       R"([{"type":"function_call","call_id":"c","name":"read","arguments":"{}"},
          {"type":"function_call_output","call_id":"c","output":"x"},
          {"type":"function_call_output","call_id":"c","output":"x"}])",
       R"([{"type":"function_call","call_id":"c","name":"read","arguments":"{}","async":"yes"}])"}) {
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(!Input("{\"input\":" + std::string(input) + '}', &plan, &error));
    Q4T_CHECK(error.http_status == 400 && error.param.starts_with("input["));
    Q4T_CHECK(plan.messages.IsNull());
  }
  return true;
}

Q4T_TEST(responses_input_image_detail_and_tool_media_not_dropped) {
  for (const auto* detail : {"auto", "low", "high", "original"}) {
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(
        Input("{\"input\":[{\"role\":\"user\",\"content\":["
              "{\"type\":\"input_image\",\"image_url\":\"data:image/"
              "png;base64,AA==\","
              "\"detail\":\"" +
                  std::string(detail) + "\"}]}]}",
              &plan, &error));
    const auto& part = plan.messages.array[0].GetArray("content")->array[0];
    Q4T_CHECK(part.Find("image_url")->GetString("detail") == detail);
  }
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Input(R"({"input":[{"type":"function_call","name":"view",
    "call_id":"c","arguments":"{}"},{"type":"function_call_output",
    "call_id":"c","output":[{"type":"input_image","image_url":
    "data:image/png;base64,AA==","detail":"high"}]}]})",
                  &plan, &error));
  Q4T_CHECK(plan.messages.array[1]
                .GetArray("content")
                ->array[0]
                .Find("image_url")
                ->GetString("detail") == "high");
  // This checks lossless adapter output, not media execution. A10 must consume
  // the actual detail and tool role; its backend validation is still required.
  return true;
}

Q4T_TEST(responses_input_unresolved_state_explicit_and_malformed_distinct) {
  for (
      const auto* input :
      {R"([{"type":"item_reference","id":"item_a"}])",
       R"([{"type":"reasoning","id":"rs_a","summary":[],"encrypted_content":"blob"}])",
       R"([{"role":"user","content":[{"type":"input_image","file_id":"file_a"}]}])"}) {
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(!Input("{\"input\":" + std::string(input) + '}', &plan, &error));
    Q4T_CHECK(error.code == "responses_input_resolution_required");
    Q4T_CHECK(plan.messages.IsNull());
  }
  for (
      const auto* input :
      {"null", "42", R"([{"role":"user","type":null,"content":"x"}])",
       R"([{"role":"user","content":[{"type":"refusal","refusal":"x"}]}])",
       R"([{"role":"assistant","phase":"wrong","content":"x"}])",
       R"([{"role":"user","id":"same","content":"a"},{"role":"user","id":"same","content":"b"}])"}) {
    ResponsesInputPlan plan;
    ChatPlanError error;
    Q4T_CHECK(!Input("{\"input\":" + std::string(input) + '}', &plan, &error));
    Q4T_CHECK(error.http_status == 400);
  }
  return true;
}

Q4T_TEST(responses_input_tools_resolve_strict_defaults_and_effective_schema) {
  const auto request = Read(R"({"tools":[{"type":"function","name":"read",
    "parameters":{"type":"object","properties":{"config":{"type":"object",
      "properties":{"value":{"type":["string","null"]}}}}}}]})");
  Json tools, choice, effective;
  ChatPlanError error;
  Q4T_CHECK(
      NormalizeResponsesTools(request, &tools, &choice, &error, &effective));
  const auto& tool = effective.array[0];
  Q4T_CHECK(tool.GetBool("strict"));
  const auto& schema = *tool.Find("parameters");
  Q4T_CHECK(schema.GetArray("required")->array[0].str == "config");
  Q4T_CHECK(!schema.GetBool("additionalProperties", true));
  Q4T_CHECK(schema.Find("properties")
                ->Find("config")
                ->GetArray("required")
                ->array[0]
                .str == "value");
  Q4T_CHECK(ValidateOutputSchema(schema, true));
  Q4T_CHECK(!request.GetArray("tools")->array[0].Has("strict"));
  Q4T_CHECK(tools.array[0].Find("function")->GetBool("strict"));
  return true;
}

Q4T_TEST(responses_input_tools_strict_opt_out_fallback_and_explicit_failure) {
  Json tools, choice, effective;
  ChatPlanError error;
  for (const auto* strict : {"", ",\"strict\":false"}) {
    const auto request = Read(
        "{\"tools\":[{\"type\":\"function\",\"name\":\"map\","
        "\"parameters\":{\"type\":\"object\",\"additionalProperties\":true}" +
        std::string(strict) + "}]}");
    Q4T_CHECK(
        NormalizeResponsesTools(request, &tools, &choice, &error, &effective));
    Q4T_CHECK(!effective.array[0].GetBool("strict", true));
    Q4T_CHECK(
        effective.array[0].Find("parameters")->GetBool("additionalProperties"));
  }
  Q4T_CHECK(!NormalizeResponsesTools(Read(R"({"tools":[{"type":"function",
    "name":"read","strict":true,"parameters":{"type":"object",
    "properties":{"x":{"type":"string"}}}}]})"),
                                     &tools, &choice, &error));
  Q4T_CHECK(error.param.starts_with("tools[0].parameters"));
  Q4T_CHECK(NormalizeResponsesTools(Read(R"({"tools":[{"type":"function",
    "name":"noop","parameters":null,"strict":null}]})"),
                                    &tools, &choice, &error, &effective));
  Q4T_CHECK(effective.array[0].GetBool("strict"));
  Q4T_CHECK(effective.array[0]
                .Find("parameters")
                ->GetArray("required")
                ->array.empty());
  return true;
}

Q4T_TEST(responses_input_tools_allowed_custom_and_source_errors) {
  auto request =
      Read(R"({"tools":[{"type":"function","name":"read","strict":false},
    {"type":"custom","name":"query","format":{"type":"text"}}],
    "tool_choice":{"type":"allowed_tools","mode":"required","tools":[
      {"type":"function","name":"read"},{"type":"custom","name":"query"}]}})");
  Json tools, choice;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error));
  auto chat = Read(R"({"messages":[{"role":"user","content":"lookup"}]})");
  chat.object.emplace_back("tools", tools);
  chat.object.emplace_back("tool_choice", choice);
  OutputConstraints constraints;
  Q4T_CHECK(PlanOutputConstraints(chat, &constraints));
  Q4T_CHECK(constraints.AllowsTool("read") && constraints.AllowsTool("query"));
  Q4T_CHECK(!constraints.AllowsTool("other"));
  Q4T_CHECK(!NormalizeResponsesTools(Read(R"({"tools":[{"type":"function",
      "name":"read","description":42}]})"),
                                     &tools, &choice, &error));
  Q4T_CHECK(error.param == "tools[0].description");
  Q4T_CHECK(!NormalizeResponsesTools(Read(R"({"tool_choice":null})"), &tools,
                                     &choice, &error));
  Q4T_CHECK(error.http_status == 400 && error.param == "tool_choice");
  return true;
}

Q4T_TEST(
    responses_namespace_definitions_preserve_public_identity_and_defaults) {
  auto request = Read(R"({"tools":[
    {"type":"namespace","name":"crm","description":"Customer records",
      "tools":[{"type":"function","name":"read"}]},
    {"type":"namespace","name":"support","description":"Ticket records",
      "tools":[{"type":"function","name":"read"},
               {"type":"custom","name":"query"}]},
    {"type":"function","name":"q4t_ns_public"}]})");
  Json tools, choice, effective;
  ChatPlanError error;
  Q4T_CHECK(
      NormalizeResponsesTools(request, &tools, &choice, &error, &effective));
  Q4T_CHECK(tools.array.size() == 4 && effective.array.size() == 3);
  const auto& customer = *tools.array[0].Find("function");
  const auto& support = *tools.array[1].Find("function");
  Q4T_CHECK(customer.GetString("name") != support.GetString("name"));
  Q4T_CHECK(customer.GetString("description").find("Customer records") !=
            std::string::npos);
  Q4T_CHECK(customer.GetString("description").find("crm") != std::string::npos);
  const auto& original = effective.array[0].GetArray("tools")->array[0];
  Q4T_CHECK(original.GetString("name") == "read" && original.GetBool("strict"));
  Q4T_CHECK(original.Find("parameters") && !original.Has("namespace"));
  Q4T_CHECK(tools.array[2].Find("custom")->GetString("name") ==
            ResponsesToolModelName("support", "query", "custom"));
  Q4T_CHECK(tools.array[3].Find("function")->GetString("name") !=
            "q4t_ns_public");
  return true;
}

Q4T_TEST(responses_namespace_selection_is_explicit_and_never_arbitrary) {
  for (const bool allowed : {false, true}) {
    for (const auto* name : {"crm.read", "support.read", "read"}) {
      auto request = Read(R"({"tools":[
        {"type":"namespace","name":"crm","description":"customers",
         "tools":[{"type":"function","name":"read"}]},
        {"type":"namespace","name":"support","description":"tickets",
         "tools":[{"type":"function","name":"read"}]}]})");
      auto selector =
          Read(std::string(R"({"type":"function","name":")") + name + R"("})");
      if (allowed)
        selector =
            Read(R"({"type":"allowed_tools","mode":"required","tools":[)" +
                 OutputJson(selector) + "]}");
      request.object.emplace_back("tool_choice", selector);
      Json tools, choice;
      ChatPlanError error;
      auto status = NormalizeResponsesTools(request, &tools, &choice, &error);
      if (std::string(name) == "read") {
        Q4T_CHECK(!status && error.http_status == 400 &&
                  error.param == (allowed ? "tool_choice.tools[0].name"
                                          : "tool_choice.name"));
      } else {
        Q4T_CHECK(status);
        const auto& picked =
            allowed ? choice.Find("allowed_tools")->GetArray("tools")->array[0]
                    : choice;
        const auto space =
            std::string(name).substr(0, std::string(name).find('.'));
        Q4T_CHECK(picked.Find("function")->GetString("name") ==
                  ResponsesToolModelName(space, "read", "function"));
      }
    }
  }
  return true;
}

Q4T_TEST(responses_namespace_paths_duplicates_and_callable_budget) {
  for (
      const auto& [body, path] :
      std::vector<std::pair<std::string, std::string>>{
          {R"({"type":"namespace","name":"crm","description":"x","tools":[]})",
           "tools[0].tools"},
          {R"({"type":"namespace","name":"crm","description":null,"tools":[{"type":"function","name":"x"}]})",
           "tools[0].description"},
          {R"({"type":"namespace","name":"crm","description":"x","tools":[{"type":"file_search"}]})",
           "tools[0].tools[0].type"},
          {R"({"type":"namespace","name":"crm","description":"x","tools":[{"type":"function","name":"x"},{"type":"custom","name":"x"}]})",
           "tools[0].tools[1].name"},
          {R"({"type":"namespace","name":"crm","description":"x","tools":[{"type":"function","name":"x","description":42}]})",
           "tools[0].tools[0].description"}}) {
    Json tools, choice;
    ChatPlanError error;
    Q4T_CHECK(!NormalizeResponsesTools(Read("{\"tools\":[" + body + "]}"),
                                       &tools, &choice, &error));
    Q4T_CHECK(error.param == path && error.http_status == 400);
  }
  auto request = Read(R"({"tools":[{"type":"namespace","name":"crm",
    "description":"bounded","tools":[]}]})");
  auto& children = request.object[0].second.array[0].object[3].second.array;
  for (size_t i = 0; i < 129; ++i) {
    children.push_back(
        Read(R"({"type":"function","name":"f)" + std::to_string(i) + R"("})"));
    if (i < 127) continue;
    Json tools, choice;
    ChatPlanError error;
    const auto result =
        NormalizeResponsesTools(request, &tools, &choice, &error);
    Q4T_CHECK(i == 127 ? result.ok()
                       : !result && error.http_status == 503 &&
                             error.code == "tool_resource_exhausted");
  }
  return true;
}

Q4T_TEST(responses_namespace_history_maps_without_current_declarations) {
  auto request = Read(R"({"input":[
    {"type":"function_call","namespace":"crm","name":"read",
     "call_id":"a","arguments":"{}"},
    {"type":"custom_tool_call","namespace":"support","name":"read",
     "call_id":"b","input":"raw\n中文"},
    {"type":"custom_tool_call_output","call_id":"b","output":"ticket"},
    {"type":"function_call_output","call_id":"a","output":"customer"}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  const auto& calls = plan.messages.array[0].GetArray("tool_calls")->array;
  Q4T_CHECK(calls[0].Find("function")->GetString("name") ==
            ResponsesToolModelName("crm", "read", "function"));
  Q4T_CHECK(calls[1].Find("custom")->GetString("name") ==
            ResponsesToolModelName("support", "read", "custom"));
  Q4T_CHECK(plan.items.array[0].GetString("namespace") == "crm");
  Q4T_CHECK(PlanToolResultOrder(plan.messages));
  auto& result = request.object[0].second.array[3];
  result.object.emplace_back("namespace", Read(R"("support")"));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(error.param == "input[3].namespace");
  return true;
}

Q4T_TEST(responses_completed_assistant_text_keeps_pending_parallel_batch) {
  using q4t::server::responses_detail::Field;
  auto request = Read(R"({"input":[
    {"type":"function_call","call_id":"a","name":"read","arguments":"{}"},
    {"id":"msg_gap","type":"message","role":"assistant","status":"completed",
     "content":[{"type":"output_text","text":"\n","annotations":[],"logprobs":[]}]},
    {"type":"function_call","call_id":"b","name":"read","arguments":"{}"},
    {"type":"function_call_output","call_id":"b","output":"second result"},
    {"type":"function_call_output","call_id":"a","output":"first result"}]})");
  auto& items = Field(request, "input").array;
  auto& gap = items[1];
  ResponsesInputPlan plan;
  ChatPlanError error;
  for (const auto* text : {"\n", "Waiting for both records."}) {
    Field(Field(gap, "content").array[0], "text").str = text;
    Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
    Q4T_CHECK(OutputJson(plan.items) == OutputJson(*request.Find("input")));
    Q4T_CHECK(plan.messages.array.size() == 3);
    const auto& assistant = plan.messages.array[0];
    Q4T_CHECK(assistant.GetString("role") == "assistant" &&
              assistant.GetString("content") == text &&
              assistant.GetArray("tool_calls")->array.size() == 2);
    std::vector<size_t> order;
    Q4T_CHECK(PlanToolResultOrder(plan.messages, &order) &&
              order == std::vector<size_t>({0, 2, 1}));
  }
  Field(gap, "status").str = "incomplete";
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Field(gap, "status").str = "completed";
  auto interleaved = request;
  auto& partial = Field(interleaved, "input").array;
  // An assistant message after a client result is a different turn.
  std::rotate(partial.begin() + 1, partial.begin() + 2, partial.begin() + 4);
  Q4T_CHECK(!NormalizeResponsesInput(interleaved, &plan, &error));
  Field(items[3], "call_id").str = "a";
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Field(items[3], "call_id").str = "b";
  items.pop_back();
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  return true;
}

Q4T_TEST(responses_mcp_decision_between_parallel_results_preserves_owners) {
  using q4t::server::responses_detail::Field;
  auto request = Read(R"({"input":[
    {"type":"function_call","name":"rev","call_id":"a","arguments":"{}"},
    {"type":"custom_tool_call","name":"notes","call_id":"b","input":"line"},
    {"type":"mcp_approval_request","id":"ask","server_label":"project",
     "name":"read","arguments":"{}"},
    {"type":"custom_tool_call_output","call_id":"b","output":"ok"},
    {"role":"user","content":"Use the records"},
    {"type":"mcp_approval_response","approval_request_id":"ask",
     "approve":false,"reason":"private"},
    {"type":"function_call_output","call_id":"a","output":"794"}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  auto& items = Field(request, "input").array;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(OutputJson(plan.items) == OutputJson(*request.Find("input")));
  Q4T_CHECK(plan.message_paths == std::vector<std::string>(
      {"input[0]", "input[3]", "input[6]", "input[2]", "input[4]", "input[5]"}));
  const auto& rows = plan.messages.array;
  Q4T_CHECK(rows[1].GetString("tool_call_id") == "b" &&
            rows[2].GetString("tool_call_id") == "a");
  Q4T_CHECK(rows[3].GetString("role") == "assistant" &&
            rows[3].GetString("content") ==
                "[MCP approval]\n" + OutputJson(items[2]));
  Q4T_CHECK(rows[4].GetString("role") == "user" &&
            rows[4].GetString("content") == "Use the records");
  Q4T_CHECK(rows[5].GetString("role") == "user" &&
            rows[5].GetString("content") ==
                "[MCP approval]\n" + OutputJson(items[5]));
  std::vector<size_t> order;
  Q4T_CHECK(PlanToolResultOrder(plan.messages, &order));
  Q4T_CHECK(order == std::vector<size_t>({0, 2, 1, 3, 4, 5}));
  std::string param = "messages[2].content";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "input[6].content");
  // The execution owner supplies the final public item mapping.
  plan.public_origins.resize(items.size());
  plan.public_origins[6] = {ResponsesInputOrigin::Kind::kToolOutput, 6};
  param = "messages[2].content";
  ResponsesInputErrorParam(plan, &param);
  Q4T_CHECK(param == "input[6].output");
  std::swap(items[1], items[2]);  // Proposal between parallel calls.
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  auto extra = items[0];
  Field(extra, "call_id").str = "other";
  items.insert(items.end() - 1, extra);
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(error.param == "input[0]");
  items.erase(items.end() - 2);
  for (const auto* id : {"b", "other"}) {
    Field(items.back(), "call_id").str = id;
    Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
    Q4T_CHECK(error.param == "input[6].call_id");
  }
  items.pop_back();
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(error.param == "input[0]");
  items[0].object.emplace_back("async", Read("true"));
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(plan.async_tool_call_ids == std::vector<std::string>({"a"}));
  return true;
}

Q4T_TEST(responses_steered_user_input_preserves_saved_call_and_canonical_order) {
  using q4t::server::responses_detail::Field;
  auto request = Read(R"({"input":[
    {"role":"user","content":"read the release"},
    {"type":"function_call","name":"read_release_record","call_id":"call_read","arguments":"{}"},
    {"role":"user","content":"first steering instruction"},
    {"type":"message","role":"user","content":"second steering instruction"},
    {"type":"function_call_output","call_id":"call_read","name":"read_release_record","output":"754"},
    {"role":"user","content":"final question"}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(OutputJson(plan.items) == OutputJson(*request.Find("input")));
  Q4T_CHECK(plan.message_paths == std::vector<std::string>(
      {"input[0]", "input[1]", "input[4]", "input[2]", "input[3]", "input[5]"}));
  Q4T_CHECK(plan.messages.array[2].GetString("role") == "tool" &&
            plan.messages.array[2].GetString("tool_call_id") == "call_read");
  for (const auto* role : {"assistant", "system", "developer"}) {
    auto invalid = request;
    Field(Field(invalid, "input").array[2], "role").str = role;
    Q4T_CHECK(!NormalizeResponsesInput(invalid, &plan, &error));
  }
  auto& items = Field(request, "input").array;
  Field(items[4], "call_id").str = "call_other";
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items.erase(items.begin() + 4);
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  return true;
}

Q4T_TEST(responses_search_choice_requires_a_public_function) {
  using namespace responses_detail;
  for (const auto& tool :
       {Read(R"({"type":"web_search"})"),
        Read(R"({"type":"web_search_preview"})"),
        Read(R"({"type":"file_search","vector_store_ids":["vs_docs"]})")}) {
    const auto type = tool.GetString("type");
    const std::string name =
        type == "file_search" ? "q4t_file_search_0" : "q4t_web_search_0";
    const auto ref =
        Object({{"type", String("function")}, {"name", String(name)}});
    const auto typed = Object({{"type", String(type)}});
    for (bool list : {false, true}) {
      for (auto use :
           {ResponsesToolUse::kGeneration, ResponsesToolUse::kRegistration,
            ResponsesToolUse::kInputCount}) {
        Json tools, choice;
        ChatPlanError error;
        auto request = Object({{"tools", Array({tool})}});
        const auto select = [&](const Json& item) {
          auto selector = item;
          if (list)
            selector = Object({{"type", String("allowed_tools")},
                               {"mode", String("required")},
                               {"tools", Array({item})}});
          Set(&request, "tool_choice", std::move(selector));
          return NormalizeResponsesTools(request, &tools, &choice, &error,
                                         nullptr, nullptr, nullptr, use);
        };
        const auto selected = [&] {
          const auto& item =
              list
                  ? choice.Find("allowed_tools")->GetArray("tools")->array.at(0)
                  : choice;
          return item.Find("function")->GetString("name");
        };
        const auto* param =
            list ? "tool_choice.tools[0].name" : "tool_choice.name";
        Q4T_CHECK(!select(ref) && error.http_status == 400 &&
                  error.param == param);
        Q4T_CHECK(select(typed) && selected() == name);
        Set(&request, "tools", Array({tool, ref}));
        Q4T_CHECK(select(ref) && selected() == name);
        Q4T_CHECK(select(typed) && selected() == name + "_0");
        auto alias = ref;
        Set(&alias, "name", String(name + "_0"));
        Q4T_CHECK(!select(alias) && error.param == param);
      }
    }
  }
  return true;
}

Q4T_TEST(responses_namespace_native_search_preserves_original_binding_index) {
  auto request = Read(R"({"tools":[
    {"type":"namespace","name":"crm","description":"records","tools":[
      {"type":"function","name":"read"},
      {"type":"function","name":"q4t_file_search_1"}]},
    {"type":"file_search","vector_store_ids":["vs_project"]}],
    "tool_choice":{"type":"allowed_tools","mode":"required","tools":[
      {"type":"function","name":"crm.read"},{"type":"file_search"}]}})");
  Json tools, choice, effective;
  ChatPlanError error;
  Q4T_CHECK(
      NormalizeResponsesTools(request, &tools, &choice, &error, &effective));
  Q4T_CHECK(tools.array.size() == 3 && effective.array.size() == 2);
  Q4T_CHECK(tools.array[2].Find("function")->GetString("name") ==
            "q4t_file_search_1");
  const auto& selected = choice.Find("allowed_tools")->GetArray("tools")->array;
  Q4T_CHECK(selected.size() == 2);
  Q4T_CHECK(selected[1].Find("function")->GetString("name") ==
            "q4t_file_search_1");
  OutputConstraints constraints;
  auto chat = Read(R"({"tools":[],"tool_choice":null,"messages":[]})");
  chat.object[0].second = tools;
  chat.object[1].second = choice;
  Q4T_CHECK(PlanOutputConstraints(chat, &constraints));
  return true;
}

Q4T_TEST(responses_custom_grammar_flat_format_preserves_public_definition) {
  for (const bool namespaced : {false, true}) {
    for (const auto* syntax : {"regex", "lark"}) {
      const auto tool =
          std::string(R"({"type":"custom","name":"raw","format":{)") +
          R"("type":"grammar","syntax":")" + syntax +
          R"(","definition":"read docs/MODEL.md"}})";
      const auto tools =
          namespaced
              ? R"({"type":"namespace","name":"project","description":"records","tools":[)" +
                    tool + "]}"
              : tool;
      const auto request = Read("{\"tools\":[" + tools + "]}");
      Json normalized, choice, effective;
      ChatPlanError error;
      Q4T_CHECK(NormalizeResponsesTools(request, &normalized, &choice, &error,
                                        &effective));
      const auto* format = normalized.array[0].Find("custom")->Find("format");
      Q4T_CHECK(format->Find("grammar")->GetString("syntax") == syntax &&
                format->Find("grammar")->GetString("definition") ==
                    "read docs/MODEL.md");
      Q4T_CHECK(OutputJson(effective) == OutputJson(*request.Find("tools")));
    }
  }
  for (const auto& [format, param] :
       std::vector<std::pair<std::string, std::string>>{
           {R"({"type":"grammar","syntax":"other","definition":"x"})",
            "syntax"},
           {R"({"type":"grammar","syntax":"regex","definition":""})",
            "definition"},
           {R"({"type":"text","syntax":"regex"})", "syntax"},
           {R"({"type":"grammar","grammar":{}})", "grammar"}}) {
    const auto request = Read(R"({"tools":[{"type":"namespace","name":"project",
      "description":"records","tools":[{"type":"custom","name":"raw","format":)" +
                              format + "}]}]}");
    Json normalized, choice;
    ChatPlanError error;
    Q4T_CHECK(!NormalizeResponsesTools(request, &normalized, &choice, &error) &&
              error.param == "tools[0].tools[0].format." + param);
  }
  return true;
}

Q4T_TEST(responses_python_callers_checked_before_tool_filtering) {
  using namespace responses_detail;
  for (auto use :
       {ResponsesToolUse::kGeneration, ResponsesToolUse::kRegistration,
        ResponsesToolUse::kInputCount}) {
    for (const auto* mode : {"none", "auto"}) {
      auto tool = Read(R"({"type":"code_interpreter",
                           "container":{"type":"auto"}})");
      ChatPlanError error;
      Json tools, choice;
      const auto normalize = [&](const char* callers) {
        Set(&tool, "allowed_callers", Read(callers));
        auto request =
            Object({{"tools", Array({tool})}, {"tool_choice", String(mode)}});
        return NormalizeResponsesTools(request, &tools, &choice, &error,
                                       nullptr, nullptr, nullptr, use);
      };
      for (const auto* callers :
           {"null", R"(["direct"])", R"(["programmatic"])",
            R"(["programmatic","direct"])"})
        Q4T_CHECK(normalize(callers));
      for (const auto* callers :
           {"[]", R"(["direct","direct"])", R"(["other"])", R"("direct")"})
        Q4T_CHECK(!normalize(callers) && error.http_status == 400 &&
                  error.param == "tools[0].allowed_callers");
    }
  }
  return true;
}

Q4T_TEST(hosted_python_tool_choice_is_mapped_to_an_owned_builtin) {
  Json tools, choice, effective;
  ChatPlanError error;
  auto input = Read(
      R"({"tools":[{"type":"code_interpreter","container":{"type":"auto"}}],"tool_choice":{"type":"code_interpreter"}})");
  const auto mapped =
      NormalizeResponsesTools(input, &tools, &choice, &error, &effective);
  Q4T_CHECK(mapped);
  Q4T_CHECK(tools.array.size() == 1 &&
            tools.array[0].Find("function")->GetString("name") ==
                "q4t_builtin_code_interpreter");
  Q4T_CHECK(choice.Find("function")->GetString("name") ==
            "q4t_builtin_code_interpreter");
  Q4T_CHECK(effective.array[0].GetString("type") == "code_interpreter");
  auto invalid = Read(
      R"({"tools":[{"type":"code_interpreter","container":"/home/other"}]})");
  Q4T_CHECK(
      !NormalizeResponsesTools(invalid, &tools, &choice, &error, &effective));
  return true;
}

Q4T_TEST(responses_local_shell_history_binds_real_argv_and_result) {
  auto request = Read(R"({"input":[{"type":"local_shell_call","id":"item_1",
      "call_id":"call_7","status":"completed","action":{"type":"exec",
      "command":["cat","docs/MODEL.md"],"env":{}}},
      {"type":"local_shell_call_output","id":"result_2","call_id":"call_7",
       "output":"model record","status":null}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  const auto& messages = plan.messages.array;
  Q4T_CHECK(messages.size() == 2 &&
            messages[0].GetArray("tool_calls")->array[0].GetString("id") ==
                "call_7" &&
            messages[1].GetString("tool_call_id") == "call_7" &&
            messages[1].GetString("content") == "model record");
  auto& out = request.object.front().second.array[1];
  out =
      Read(R"({"type":"local_shell_call_output","id":"call_7","output":"ok"})");
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  out = Read(R"({"type":"local_shell_call_output","id":"result_2",
                  "call_id":"wrong","output":"ok"})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  out = Read(
      R"({"type":"function_call_output","call_id":"call_7","output":"ok"})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  return true;
}

Q4T_TEST(responses_computer_selects_one_declared_family) {
  Json tools, choice;
  ChatPlanError error;
  auto request = Read(R"({"tools":[{"type":"computer"}],
                          "tool_choice":{"type":"computer"}})");
  for (auto use : {ResponsesToolUse::kGeneration, ResponsesToolUse::kRegistration,
                   ResponsesToolUse::kInputCount}) {
    Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error,
                                      nullptr, nullptr, nullptr, use));
    const auto name = tools.array.at(0).Find("function")->GetString("name");
    Q4T_CHECK(name == "q4t_builtin_computer" &&
              choice.Find("function")->GetString("name") == name);
  }
  auto& declared = responses_detail::Field(request, "tools").array;
  const auto preview = Read(R"({"type":"computer_use_preview",
      "display_width":20,"display_height":10,"environment":"browser"})");
  declared.push_back(preview);
  Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
  declared.erase(declared.begin());
  Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
  responses_detail::Set(&request, "tool_choice",
      Read(R"({"type":"allowed_tools","mode":"required",
                "tools":[{"type":"computer_use_preview"}]})"));
  Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error));
  for (const auto* invalid : {"null", "true", "0", "-1", "2.5",
                              "1.00000000000000001", "9007199254740992"}) {
    responses_detail::Set(&declared.front(), "display_width", Read(invalid));
    Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
    Q4T_CHECK(error.param == "tools[0].display_width");
  }
  declared[0] = preview;
  responses_detail::Set(&declared[0], "environment", Read(R"("unknown")"));
  Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
  return true;
}

Q4T_TEST(responses_public_selectors_cannot_name_private_adapters) {
  using namespace responses_detail;
  const auto alias =
      Read(R"({"type":"function","name":"q4t_builtin_computer"})");
  const auto allowed = Read(R"({"type":"allowed_tools","mode":"required",
      "tools":[{"type":"function","name":"q4t_builtin_computer"}]})");
  const auto public_name =
      ResponsesToolModelName("", "q4t_builtin_computer", "function");
  for (const auto& tool :
       {Read(R"({"type":"computer"})"), Read(R"({"type":"computer_use_preview",
           "display_width":20,"display_height":10,"environment":"browser"})")}) {
    for (const auto& selector : {alias, allowed}) {
      const bool direct = selector.GetString("type") == "function";
      for (auto use :
           {ResponsesToolUse::kGeneration, ResponsesToolUse::kRegistration,
            ResponsesToolUse::kInputCount}) {
        Json tools, choice;
        ChatPlanError error;
        auto request =
            Object({{"tools", Array({tool})}, {"tool_choice", selector}});
        const auto normalize = [&] {
          return NormalizeResponsesTools(request, &tools, &choice, &error,
                                         nullptr, nullptr, nullptr, use);
        };
        Q4T_CHECK(!normalize() && error.http_status == 400);
        Q4T_CHECK(error.param ==
                  (direct ? "tool_choice.name" : "tool_choice.tools[0].name"));
        Set(&request, "tools", Array({tool, alias}));
        Q4T_CHECK(normalize());
        const auto& selected =
            direct
                ? choice
                : choice.Find("allowed_tools")->GetArray("tools")->array.at(0);
        Q4T_CHECK(selected.Find("function")->GetString("name") == public_name);
        auto internal = alias;
        Set(&internal, "name", String(public_name));
        Set(&request, "tool_choice", internal);
        Q4T_CHECK(!normalize() && error.param == "tool_choice.name");
      }
    }
  }
  return true;
}

Q4T_TEST(responses_computer_pairs_exact_checks_and_a_single_screenshot) {
  using namespace responses_detail;
  auto request = Read(R"({"input":[
    {"type":"computer_call","id":"cu_a","call_id":"c","status":"completed",
     "pending_safety_checks":[{"id":"a","code":"confirm"},{"id":"b"}],
     "actions":[{"type":"move","x":3,"y":7},{"type":"screenshot"}]},
    {"type":"computer_call_output","call_id":"c",
     "acknowledged_safety_checks":[{"id":"b"},{"id":"a","code":"confirm"}],
     "output":{"type":"computer_screenshot",
               "image_url":"data:image/png;base64,AQ=="}}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  const auto& messages = plan.messages.array;
  Q4T_CHECK(messages.size() == 2 &&
            messages[1].GetString("tool_call_id") == "c");
  const auto* function =
      messages[0].GetArray("tool_calls")->array.at(0).Find("function");
  Q4T_CHECK(function && function->GetString("name") == "q4t_builtin_computer");
  const auto args = Read(function->GetString("arguments"));
  Q4T_CHECK(args.GetArray("actions")->array.at(0).GetInt("y") == 7);
  const auto& part = messages[1].GetArray("content")->array.at(0);
  Q4T_CHECK(part.GetString("type") == "image_url" &&
            part.Find("image_url")->GetString("url") ==
                "data:image/png;base64,AQ==");
  auto& items = Field(request, "input").array;
  const auto original = items;
  for (const auto* checks : {"null", "[]", R"([{"id":"b"}])",
                             R"([{"id":"b"},{"id":"b"}])",
                             R"([{"id":"b"},{"id":"x"}])",
                             R"([{"id":"b"},{"id":"a","code":"other"}])",
                             R"([{"id":"b","message":"extra"},{"id":"a"}])"}) {
    Set(&items[1], "acknowledged_safety_checks", Read(checks));
    Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error, false, true));
    Q4T_CHECK(error.param == "input[1].acknowledged_safety_checks");
  }
  items = original;
  Set(&items[1], "call_id", String("cu_a"));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items = original;
  items.push_back(original.back());
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items = original;
  Set(&items[0], "action", Read(R"({"type":"wait"})"));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items = original;
  Set(&items[0], "status", String("incomplete"));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items = original;
  Set(&Field(items[1], "output"), "file_id", String("file_a"));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error, false, true));
  Q4T_CHECK(error.param == "input[1].output");
  Set(&items[1], "output",
      Read(R"({"type":"computer_screenshot","file_id":"file_a"})"));
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error, false, true));
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  Q4T_CHECK(error.param == "input[1].output.file_id");
  return true;
}

Q4T_TEST(responses_local_shell_selectors_require_the_declared_builtin) {
  auto request = Read(R"({"tools":[{"type":"local_shell"}],
                          "tool_choice":{"type":"local_shell"}})");
  Json tools, choice;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error));
  const auto name = tools.array[0].Find("function")->GetString("name");
  Q4T_CHECK(name == "q4t_builtin_local_shell" &&
            choice.Find("function")->GetString("name") == name);
  request = Read(R"({"tools":[{"type":"local_shell"}],"tool_choice":{
       "type":"allowed_tools","mode":"required","tools":[{"type":"local_shell"}]}})");
  Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error));
  request = Read(R"({"tool_choice":{"type":"local_shell"}})");
  Q4T_CHECK(!NormalizeResponsesTools(request, &tools, &choice, &error));
  return true;
}

Q4T_TEST(responses_patch_history_preserves_the_operation_and_failure) {
  auto request = Read(R"({"input":[
      {"type":"apply_patch_call","id":null,"call_id":"patch_1",
       "status":"completed","operation":{"type":"update_file",
       "path":"notes.md","diff":"@@\n-old\n+new"}},
      {"type":"apply_patch_call_output","call_id":"patch_1","status":"failed",
       "output":"context mismatch"}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  const auto& messages = plan.messages.array;
  Q4T_CHECK(messages.size() == 2 &&
            messages[0].GetString("role") == "assistant" &&
            messages[1].GetString("role") == "tool" &&
            messages[1].GetString("tool_call_id") == "patch_1");
  const auto& call = messages[0].GetArray("tool_calls")->array.front();
  const auto* function = call.Find("function");
  Q4T_CHECK(function && call.GetString("id") == "patch_1" &&
            function->GetString("name") == "q4t_builtin_apply_patch");
  const auto args = Read(function->GetString("arguments"));
  Q4T_CHECK(args.GetString("path") == "notes.md" &&
            args.GetString("diff") == "@@\n-old\n+new");
  auto result = Read(messages[1].GetString("content"));
  Q4T_CHECK(result.GetString("status") == "failed" &&
            result.GetString("output") == "context mismatch");

  request = Read(R"({"input":[{"type":"apply_patch_call","call_id":"delete",
       "status":"completed","operation":{"type":"delete_file","path":"old"}},
       {"type":"apply_patch_call_output","call_id":"delete","status":"completed"}]})");
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  result = Read(plan.messages.array.back().GetString("content"));
  Q4T_CHECK(result.GetString("status") == "completed" && !result.Has("output"));
  auto& items = request.object.front().second.array;
  items.back() = Read(R"({"type":"function_call_output","call_id":"delete",
                          "output":"wrong tool family"})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items.front() = Read(R"({"type":"function_call","call_id":"delete",
                            "name":"read","arguments":"{}"})");
  items.back() = Read(R"({"type":"apply_patch_call_output","call_id":"delete",
                           "status":"completed"})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  return true;
}

Q4T_TEST(responses_program_patch_results_require_original_family_and_parent) {
  auto request = Read(R"json({"input":[
    {"type":"program","id":"p","call_id":"parent","code":"text('ok')",
     "fingerprint":"history-only"},
    {"type":"apply_patch_call","call_id":"child","status":"completed",
     "operation":{"type":"create_file","path":"draft","diff":"+draft"},
     "caller":{"type":"program","caller_id":"parent"}},
    {"type":"apply_patch_call_output","call_id":"child","status":"failed",
     "output":"client declined","caller":{"type":"program","caller_id":"parent"}}]})json");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  const auto prompt = OutputJson(plan.messages);
  Q4T_CHECK(prompt.find("history-only") == prompt.npos &&
            prompt.find("client declined") == prompt.npos);
  auto& items = request.object.front().second.array;
  items[2] = Read(R"({"type":"custom_tool_call_output","call_id":"child",
      "output":"not a patch result","caller":{"type":"program","caller_id":"parent"}})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items[1] = Read(R"({"type":"function_call","call_id":"child","name":"read",
      "arguments":"{}","caller":{"type":"program","caller_id":"parent"}})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  items[2] = Read(R"({"type":"function_call_output","call_id":"child",
      "output":"ok","caller":{"type":"program","caller_id":"wrong"}})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error));
  return true;
}

Q4T_TEST(responses_shell_history_preserves_actions_and_each_command_outcome) {
  auto request = Read(R"({"input":[
    {"type":"shell_call","id":null,"call_id":"shell","status":null,
     "environment":{"type":"local"},"action":{"commands":["read a","read b"],
     "timeout_ms":2000,"max_output_length":256}},
    {"type":"shell_call_output","call_id":"shell","status":"incomplete",
     "max_output_length":256,"output":[{"stdout":"a","stderr":"b",
     "outcome":{"type":"exit","exit_code":7}},{"stdout":"partial","stderr":"",
     "outcome":{"type":"timeout"}}]}]})");
  ResponsesInputPlan plan;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error));
  const auto& inputs = request.GetArray("input")->array;
  const auto& messages = plan.messages.array;
  Q4T_CHECK(messages.size() == 2 && messages[1].GetString("role") == "tool" &&
            messages[1].GetString("tool_call_id") == "shell");
  const auto& fn =
      *messages[0].GetArray("tool_calls")->array[0].Find("function");
  const auto action = Read(fn.GetString("arguments"));
  Q4T_CHECK(fn.GetString("name") == kShellToolName &&
            action.Find("environment")->GetString("type") == "local" &&
            action.GetInt("timeout_ms") == 2000 &&
            action.GetInt("max_output_length") == 256 &&
            OutputJson(*action.Find("commands")) ==
                OutputJson(*inputs[0].Find("action")->Find("commands")));
  const auto result = Read(messages[1].GetString("content"));
  Q4T_CHECK(result.GetString("status") == "incomplete" &&
            result.GetInt("max_output_length") == 256 &&
            OutputJson(*result.Find("output")) ==
                OutputJson(*inputs[1].Find("output")));
  auto& output = request.object.front().second.array[1];
  output = Read(R"({"type":"apply_patch_call_output","call_id":"shell",
                    "status":"completed"})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error) &&
            error.param == "input[1].call_id");
  output = Read(R"({"type":"shell_call_output","call_id":"shell",
                    "status":"in_progress","output":[]})");
  Q4T_CHECK(!NormalizeResponsesInput(request, &plan, &error) &&
            error.param == "input[1].status");
  output =
      Read(R"({"type":"shell_call_output","call_id":"shell","output":[]})");
  Q4T_CHECK(NormalizeResponsesInput(request, &plan, &error) &&
            Read(plan.messages.array.back().GetString("content"))
                    .GetString("status") == "completed");
  return true;
}

Q4T_TEST(responses_local_shell_environment_selection_and_skill_metadata) {
  auto request =
      Read(R"({"tools":[{"type":"shell","environment":{"type":"local",
    "skills":[{"name":"release","description":"Check project metadata","path":"/client/skills/release"}]}}],
    "tool_choice":{"type":"shell"}})");
  ChatPlanError error;
  Json tools, choice;
  Q4T_CHECK(NormalizeResponsesTools(request, &tools, &choice, &error));
  Q4T_CHECK(choice.Find("function")->GetString("name") == kShellToolName &&
            tools.array[0]
                    .Find("function")
                    ->GetString("description")
                    .find("/client/skills/release") != std::string::npos);
  auto allowed =
      Read(R"({"tools":[{"type":"shell","environment":{"type":"local"}}],
    "tool_choice":{"type":"allowed_tools","mode":"required","tools":[{"type":"shell"}]}})");
  Q4T_CHECK(NormalizeResponsesTools(allowed, &tools, &choice, &error));
  for (
      const auto* text :
      {R"({"tools":[{"type":"shell","environment":{"type":"local","skills":[{"name":"a","path":"/x"}]}}]})",
       R"({"tools":[{"type":"shell","environment":{"type":"local","unknown":true}}]})",
       R"({"tools":[{"type":"shell","environment":{"type":"local"}},{"type":"shell","environment":{"type":"local"}}]})",
       R"({"tools":[{"type":"shell","environment":{"type":"local"},"allowed_callers":["programmatic"]}],"tool_choice":{"type":"shell"}})",
       R"({"tools":[],"tool_choice":{"type":"shell"}})"}) {
    Q4T_CHECK(!NormalizeResponsesTools(Read(text), &tools, &choice, &error));
  }
  return true;
}
