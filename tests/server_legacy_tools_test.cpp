#include "q4t/server/legacy_tools.h"

#include "q4t/server/chat_choices.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/chat_plan.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_response_parser.h"
#include "q4t/server/chat_template.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "q4t/test.h"

namespace {
using q4t::io::Json;
using namespace q4t::server;
constexpr auto kPrefix = "<|im_start|>assistant\n<think>\n\n</think>\n\n";

Json Parse(const std::string& text) {
  Json value;
  q4t::io::ParseJson(text, &value, true);
  return value;
}
Json Request(std::string_view extra = {}) {
  return Parse(
      std::string(R"({"messages":[{"role":"user","content":"q"}],)"
                  R"("enable_thinking":false,"functions":[{)"
                  R"("name":"read","parameters":{"type":"object",)"
                  R"("properties":{"path":{"type":"string"}},)"
                  R"("required":["path"],"additionalProperties":false}}])") +
      std::string(extra) + '}');
}
ChatPlanConfig Config() {
  ChatPlanConfig config;
  config.model = "m";
  config.structured = true;
  return config;
}
std::string Call(std::string_view text = "docs/MODEL.md") {
  return "<tool_call><function=read><parameter=path>\n" + std::string(text) +
         "\n</parameter></function></tool_call>";
}
}  // namespace

Q4T_TEST(legacy_tools_plan_template_and_original_immutable) {
  const auto request = Request(R"(,"function_call":{"name":"read"})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(PlanChatRequest(request, Config(), &plan, &error));
  Q4T_CHECK(plan.legacy_output && plan.normalized_request.has_value());
  const auto& canonical = plan.Request(request);
  Q4T_CHECK(request.Has("functions") && !request.Has("tools"));
  Q4T_CHECK(!canonical.Has("functions") && canonical.Has("tools"));
  Q4T_CHECK(plan.constraints.active && !plan.constraints.parallel);
  std::string first, second;
  std::vector<VisionItem> items;
  Q4T_CHECK(PrepareChatPrompt(request, plan.constraints, &first, &items,
                              &error.param));
  Q4T_CHECK(PrepareChatPrompt(canonical, plan.constraints, &second, &items,
                              &error.param));
  Q4T_CHECK(first == second && first.find("read") != first.npos);
  return true;
}

Q4T_TEST(legacy_strict_schema_preserves_single_function_wire) {
  const auto request = Parse(R"({
    "messages":[{"role":"user","content":"read"}],
    "enable_thinking":false,
    "functions":[{"name":"read","strict":true,"parameters":{
      "type":"object","additionalProperties":false,"required":["path"],
      "properties":{"path":{"type":"string","enum":["docs/MODEL.md"]}}
    }}],"function_call":{"name":"read"}})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(PlanChatRequest(request, Config(), &plan, &error));
  Q4T_CHECK(plan.legacy_output && !plan.constraints.parallel);
  Q4T_CHECK(plan.constraints.active &&
            !plan.constraints.structural_tag.empty());
  const auto* tools = plan.Request(request).GetArray("tools");
  Q4T_CHECK(tools && tools->array.size() == 1);
  Q4T_CHECK(tools->array[0].Find("function")->GetBool("strict"));
  Q4T_CHECK(request.Has("functions") && !request.Has("tools"));

  ChatResponseParser parser;
  std::vector<ResponseDelta> deltas;
  Q4T_CHECK(parser.Init(request, kPrefix, "strict", true));
  Q4T_CHECK(parser.Append(Call(), &deltas));
  Q4T_CHECK(parser.Finish(false, &deltas));
  Q4T_CHECK(std::string_view(parser.ToolFinishReason()) == "function_call");
  const auto message = Parse(parser.MessageJson());
  Q4T_CHECK(message.Has("function_call") && !message.Has("tool_calls"));
  const auto& function = *message.Find("function_call");
  Q4T_CHECK(function.GetString("name") == "read");
  const auto arguments = function.GetString("arguments");
  Q4T_CHECK(Parse(arguments).GetString("path") == "docs/MODEL.md");
  std::string received;
  for (const auto& delta : deltas) {
    const auto value = Parse(delta.ToJson());
    Q4T_CHECK(!value.Has("tool_calls"));
    if (const auto* part = value.Find("function_call"))
      received += part->GetString("arguments");
  }
  Q4T_CHECK(received == arguments);

  for (const auto& invalid : {Call("other"), Call() + Call()}) {
    ChatResponseParser rejected;
    deltas.clear();
    Q4T_CHECK(rejected.Init(request, kPrefix, "strict", true));
    Q4T_CHECK(!rejected.Append(invalid, &deltas) ||
              !rejected.Finish(false, &deltas));
  }
  return true;
}

Q4T_TEST(legacy_strict_stop_and_json_require_complete_visible_output) {
  const auto request = Parse(R"({
    "messages":[{"role":"user","content":"read"}],
    "enable_thinking":false,"stop":"END",
    "response_format":{"type":"json_object"},
    "functions":[{"name":"read","strict":true,"parameters":{
      "type":"object","additionalProperties":false,"required":["path"],
      "properties":{"path":{"type":"string","enum":["docs/MODEL.md"]}}
    }}]})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(PlanChatRequest(request, Config(), &plan, &error));
  Q4T_CHECK(plan.legacy_output && plan.constraints.json_output);
  for (const bool collect : {false, true}) {
    for (const auto& [visible, valid] :
         std::vector<std::pair<std::string, bool>>{
             {Call(), true}, {Call("other"), false},
             {Call().substr(0, Call().size() - 2), false},
             {R"({"a":1})", true}, {R"({"a":)", false}, {"plain", false}}) {
      ChatResponseParser parser;
      std::vector<ResponseDelta> deltas;
      Q4T_CHECK(parser.Init(request, kPrefix, "stopped", collect));
      const bool complete = parser.Append(visible, &deltas) &&
                            parser.Finish(false, &deltas, true);
      Q4T_CHECK(complete == valid);
    }
  }
  return true;
}

Q4T_TEST(legacy_strict_uses_original_function_paths) {
  const auto check = [](std::string_view definition, std::string_view path) {
    const auto request = Parse(
        R"({"messages":[{"role":"user","content":"q"}],"functions":[)" +
        std::string(R"({"name":"other"},)") + std::string(definition) + "]}");
    ChatRequestPlan plan;
    ChatPlanError error;
    return !PlanChatRequest(request, Config(), &plan, &error) &&
           error.param == path;
  };
  Q4T_CHECK(check(R"({"name":"read","strict":"false"})",
                  "functions[1].strict"));
  Q4T_CHECK(check(R"({"name":"read","strict":true,
    "parameters":{"type":"object","properties":{},"required":[],
                  "additionalProperties":true}})",
                  "functions[1].parameters.additionalProperties"));
  Q4T_CHECK(check(R"({"name":"read","strict":true,
    "parameters":{"type":"object","properties":{"n":{"type":"integer"}},
                  "required":[],"additionalProperties":false}})",
                  "functions[1].parameters.required"));
  return true;
}

Q4T_TEST(legacy_tools_error_paths_and_ambiguous_controls) {
  for (const auto& [extra, path] :
       std::vector<std::pair<std::string, std::string>>{
           {R"(,"function_call":{"name":"missing"})", "function_call.name"},
           {R"(,"function_call":"required")", "function_call"},
           {R"(,"function_call":{"name":"read","extra":1})",
            "function_call.extra"},
           {R"(,"tools":[])", "tools"},
           {R"(,"tool_choice":"auto")", "tool_choice"},
           {R"(,"parallel_tool_calls":null)", "parallel_tool_calls"},
           {R"(,"parallel_tool_calls":"true")", "parallel_tool_calls"},
           {R"(,"parallel_tool_calls":1)", "parallel_tool_calls"},
           {R"(,"parallel_tool_calls":true,"tools":[])", "tools"},
           {R"(,"parallel_tool_calls":true,"tool_choice":"auto")",
            "tool_choice"},
           {R"(,"parallel_tool_calls":true,"function_call":{"name":"bad"})",
            "function_call.name"}}) {
    ChatRequestPlan plan;
    ChatPlanError error;
    Q4T_CHECK(!PlanChatRequest(Request(extra), Config(), &plan, &error));
    Q4T_CHECK(error.param == path);
  }
  const auto request = Parse(R"({"messages":[{"role":"user","content":"q"}],
    "functions":[{"name":"read","parameters":"bad"}]})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(!PlanChatRequest(request, Config(), &plan, &error));
  Q4T_CHECK(error.param == "functions[0].parameters");
  return true;
}

Q4T_TEST(legacy_parallel_selects_ids_before_the_first_delta) {
  const auto request = Parse(R"({
    "messages":[{"role":"user","content":"read"}],
    "enable_thinking":false, "function_call":"auto",
    "tools":null, "tool_choice":null, "parallel_tool_calls":true,
    "functions":[{"name":"read","strict":true,"parameters":{
      "type":"object","additionalProperties":false,"required":["path"],
      "properties":{"path":{"type":"string","enum":["first","second"]}}
    }}]})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(PlanChatRequest(request, Config(), &plan, &error));
  Q4T_CHECK(!plan.legacy_output && plan.constraints.parallel);
  Q4T_CHECK(plan.constraints.active &&
            !plan.constraints.structural_tag.empty());
  const auto& normalized = plan.Request(request);
  Q4T_CHECK(!normalized.Has("functions") && !normalized.Has("function_call"));
  Q4T_CHECK(normalized.GetBool("parallel_tool_calls"));
  Q4T_CHECK(normalized.GetString("tool_choice") == "auto");
  const std::string text = Call("first") + Call("second");
  for (const auto* input : {&request, &normalized}) {
    ChatResponseParser parser;
    std::vector<ResponseDelta> deltas;
    Q4T_CHECK(
        parser.Init(*input, kPrefix, "parallel", true, plan.legacy_output));
    for (const char c : text)
      Q4T_CHECK(parser.Append(std::string(1, c), &deltas));
    Q4T_CHECK(parser.Finish(false, &deltas));
    Q4T_CHECK(std::string_view(parser.ToolFinishReason()) == "tool_calls");
    const auto message = Parse(parser.MessageJson());
    const auto* calls = message.GetArray("tool_calls");
    Q4T_CHECK(!message.Has("function_call") && calls &&
              calls->array.size() == 2);
    std::string ids[2], arguments[2];
    for (const auto& delta : deltas) {
      const auto value = Parse(delta.ToJson());
      Q4T_CHECK(!value.Has("function_call"));
      const auto* parts = value.GetArray("tool_calls");
      if (!parts) continue;
      for (const auto& part : parts->array) {
        const auto i = part.GetInt("index", -1);
        Q4T_CHECK(i == 0 || i == 1);
        if (part.Has("id")) {
          Q4T_CHECK(ids[i].empty());
          ids[i] = part.GetString("id");
        }
        Q4T_CHECK(!ids[i].empty() && part.Has("function"));
        arguments[i] += part.Find("function")->GetString("arguments");
      }
    }
    Q4T_CHECK(ids[0] != ids[1]);
    for (int i = 0; i < 2; ++i) {
      const auto& call = calls->array[i];
      Q4T_CHECK(call.GetString("id") == ids[i] && call.Has("function"));
      Q4T_CHECK(call.Find("function")->GetString("arguments") == arguments[i]);
      Q4T_CHECK(Parse(arguments[i]).GetString("path") ==
                (i ? "second" : "first"));
    }
  }
  ChatResponseParser invalid;
  std::vector<ResponseDelta> deltas;
  Q4T_CHECK(invalid.Init(request, kPrefix, "invalid", true));
  Q4T_CHECK(!invalid.Append(Call("first") + Call("bad"), &deltas) ||
            !invalid.Finish(false, &deltas));
  return true;
}

Q4T_TEST(legacy_parallel_named_and_none_remain_restricted) {
  const auto named =
      Request(R"(,"parallel_tool_calls":true,"function_call":{"name":"read"})");
  ChatResponseParser parser;
  std::vector<ResponseDelta> deltas;
  Q4T_CHECK(parser.Init(named, kPrefix, "single", true));
  Q4T_CHECK(parser.Append(Call(), &deltas));
  Q4T_CHECK(parser.Finish(false, &deltas));
  Q4T_CHECK(std::string_view(parser.ToolFinishReason()) == "tool_calls");
  const auto message = Parse(parser.MessageJson());
  const auto* calls = message.GetArray("tool_calls");
  Q4T_CHECK(calls && calls->array.size() == 1);
  Q4T_CHECK(!calls->array.front().GetString("id").empty());
  const auto serial = Request(R"(,"parallel_tool_calls":false)");
  const auto none =
      Request(R"(,"parallel_tool_calls":true,"function_call":"none")");
  for (const auto* request : {&named, &serial, &none}) {
    ChatResponseParser denied;
    deltas.clear();
    Q4T_CHECK(denied.Init(*request, kPrefix, "deny", true));
    Q4T_CHECK(
        !denied.Append(request == &none ? Call() : Call() + Call(), &deltas));
  }
  return true;
}

Q4T_TEST(legacy_tools_empty_modern_history_matches_omitted_calls) {
  const auto request = [](std::string field) {
    return Parse(R"({"messages":[{"role":"user","content":"q"},
      {"role":"assistant","function_call":{"name":"read","arguments":"{}"})" +
                 field + R"(},{"role":"function","name":"read","content":"ok"}],
      "tools":[{"type":"function","function":{"name":"read"}}]})");
  };
  std::string expected;
  for (const auto* field :
       {"", R"(,"tool_calls":null)", R"(,"tool_calls":[])"}) {
    const auto input = request(field);
    const auto before = EncodeSchemaJson(input);
    ChatRequestPlan plan;
    ChatPlanError error;
    Q4T_CHECK(PlanChatRequest(input, Config(), &plan, &error));
    Q4T_CHECK(!plan.legacy_output && plan.normalized_request.has_value());
    Q4T_CHECK(EncodeSchemaJson(input) == before);
    const auto& normalized = plan.Request(input);
    const auto* messages = normalized.GetArray("messages");
    Q4T_CHECK(messages && messages->array.size() == 3);
    const auto* calls = messages->array[1].GetArray("tool_calls");
    Q4T_CHECK(calls && calls->array.size() == 1);
    Q4T_CHECK(calls->array[0].GetString("id") == "q4t_legacy_1");
    Q4T_CHECK(messages->array[2].GetString("tool_call_id") == "q4t_legacy_1");
    if (expected.empty()) expected = EncodeSchemaJson(normalized);
    Q4T_CHECK(EncodeSchemaJson(normalized) == expected);
  }
  for (const auto* calls : {"{}", "0", "false", R"("")", "[null]",
                            R"([{"type":"function","id":"a","function":{
                              "name":"read","arguments":"{}"}}])"}) {
    LegacyToolRequest normalized;
    std::string param;
    Q4T_CHECK(
        !NormalizeLegacyTools(request(std::string(R"(,"tool_calls":)") + calls),
                              &normalized, &param));
    Q4T_CHECK(param == "messages[1].tool_calls");
  }
  return true;
}

Q4T_TEST(legacy_tools_history_roundtrip_and_modern_migration) {
  const auto request = Parse(R"({"messages":[{"role":"user","content":"q"},
    {"role":"assistant","function_call":{"name":"read","arguments":"{}"}},
    {"role":"function","name":"read","content":"真实记录"},
    {"role":"assistant","function_call":{"name":"read","arguments":"{}"}},
    {"role":"function","name":"read","content":null}],
    "tools":[{"type":"function","function":{"name":"read"}}],
    "enable_thinking":false})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(PlanChatRequest(request, Config(), &plan, &error));
  Q4T_CHECK(!plan.legacy_output);
  Q4T_CHECK(
      ValidateChatMessageProfile(*request.Find("messages"), &error.param));
  const auto* messages = plan.Request(request).GetArray("messages");
  Q4T_CHECK(messages && messages->array.size() == 5);
  Q4T_CHECK(messages->array[2].GetString("tool_call_id") == "q4t_legacy_1");
  Q4T_CHECK(messages->array[4].GetString("tool_call_id") == "q4t_legacy_3");
  std::string prompt;
  std::vector<VisionItem> items;
  Q4T_CHECK(PrepareChatPrompt(request, plan.constraints, &prompt, &items,
                              &error.param));
  Q4T_CHECK(prompt.find("真实记录") != prompt.npos);
  Q4T_CHECK(prompt.find("q4t_legacy_") == prompt.npos);
  return true;
}

Q4T_TEST(legacy_tools_replay_preserves_rejected_arguments_and_result) {
  auto request =
      Parse(R"({"messages":[{"role":"user","content":"read the record"},
    {"role":"assistant","function_call":{"name":"read","arguments":"{\"path\":"}},
    {"role":"function","name":"read","content":"Missing path"}]})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(PlanChatRequest(request, Config(), &plan, &error));
  std::string prompt;
  std::vector<VisionItem> items;
  Q4T_CHECK(PrepareChatPrompt(request, plan.constraints, &prompt, &items,
                              &error.param));
  const auto start = prompt.find(R"({"name":"read","arguments":"{\"path\":"})");
  Q4T_CHECK(start != prompt.npos &&
            prompt.find("Missing path", start) != prompt.npos);
  return true;
}

Q4T_TEST(legacy_tools_history_rejects_missing_or_wrong_result) {
  for (
      const auto& history :
      {R"([{"role":"function","name":"read","content":"x"}])",
       R"([{"role":"assistant","function_call":{"name":"read","arguments":"{}"}}])",
       R"([{"role":"assistant","function_call":{"name":"read","arguments":"{}"}},
               {"role":"function","name":"wrong","content":"x"}])",
       R"([{"role":"assistant","function_call":{"name":"read","arguments":"{}"}},
               {"role":"user","content":"interrupted"}])",
       R"([{"role":"user","content":"q","function_call":null}])"}) {
    LegacyToolRequest normalized;
    std::string error;
    Q4T_CHECK(!NormalizeLegacyTools(
        Parse(std::string("{\"messages\":") + history + '}'), &normalized,
        &error));
    Q4T_CHECK(error.starts_with("messages"));
  }
  return true;
}

Q4T_TEST(legacy_tools_errors_keep_the_field_supplied_by_the_client) {
  using Case = std::pair<std::string, std::string>;
  for (
      const auto& [body, expected] : std::vector<Case>{
          {R"({"messages":[{"role":"assistant","content":null,
             "function_call":null,"tool_calls":[{"id":"a","type":"function",
             "function":{"name":"read","arguments":7}}]},
             {"role":"tool","tool_call_id":"a","content":"ok"}]})",
           "messages[0].tool_calls[0].function.arguments"},
          {R"({"messages":[{"role":"assistant","function_call":null,
             "tool_calls":[{"id":"a","type":"function","function":{
             "name":"read","arguments":"{}"}}]}]})",
           "messages[0].tool_calls[0].id"},
          {R"({"messages":[{"role":"assistant","tool_calls_extra":1,
             "function_call":{"name":"read","arguments":"{}"}},
             {"role":"function","name":"read","content":"ok"}]})",
           "messages[0].tool_calls_extra"},
          {R"({"messages":[{"role":"user","content":"q"}],"tool_choice_extra":1,
             "functions":[{"name":"read"}],"function_call":"auto"})",
           "tool_choice_extra"},
          {R"({"messages":[{"role":"user","content":"q"},
             {"role":"assistant","function_call":{"name":"read",
             "arguments":"{}"}}]})",
           "messages[1].function_call"},
          {R"({"messages":[{"role":"function","name":"read","content":"x"}]})",
           "messages[0].role"},
          {R"({"messages":[{"role":"assistant","function_call":{
             "name":"read","arguments":"{}"}},{"role":"user","content":"x"}]})",
           "messages[1].role"},
          {R"({"messages":[{"role":"assistant","function_call":{
             "name":"read","arguments":"{}"}},{"role":"function","name":"other",
             "content":"x"}]})",
           "messages[1].name"},
          {R"({"messages":[{"role":"user","content":"q"}],"functions":[
             {"name":"read","parameters":"bad"}]})",
           "functions[0].parameters"},
          {R"({"messages":[{"role":"user","content":"q"}],"functions":[
             {"name":"read"}],"function_call":{"name":"other"}})",
           "function_call.name"}}) {
    const auto request = Parse(body);
    std::string field;
    Q4T_CHECK(!ValidateChatContract(request, "m", false, &field));
    Q4T_CHECK(field == expected);
    ChatRequestPlan plan;
    ChatPlanError error;
    Q4T_CHECK(!PlanChatRequest(request, Config(), &plan, &error));
    Q4T_CHECK(error.param == expected);
  }
  return true;
}

Q4T_TEST(legacy_tools_null_history_field_preserves_modern_calls_and_prompt) {
  const auto plain = Parse(R"({"messages":[{"role":"user","content":"q"},
    {"role":"assistant","tool_calls":[{"id":"a","type":"function",
    "function":{"name":"read","arguments":"{}"}}]},
    {"role":"tool","tool_call_id":"a","content":"真实记录"}]})");
  auto with_null = plain;
  for (auto& [name, messages] : with_null.object)
    if (name == "messages")
      messages.array[1].object.emplace_back("function_call", Json{});
  std::string prompts[2];
  size_t index = 0;
  for (const auto* input : {&plain, static_cast<const Json*>(&with_null)}) {
    ChatRequestPlan plan;
    ChatPlanError error;
    std::vector<VisionItem> items;
    Q4T_CHECK(PlanChatRequest(*input, Config(), &plan, &error));
    Q4T_CHECK(!plan.legacy_output);
    Q4T_CHECK(PrepareChatPrompt(*input, plan.constraints, &prompts[index++],
                                &items, &error.param));
  }
  Q4T_CHECK(prompts[0] == prompts[1]);
  Q4T_CHECK(prompts[1].find("真实记录") != std::string::npos);
  return true;
}

Q4T_TEST(legacy_tools_incremental_response_every_split) {
  const auto request = Request(R"(,"function_call":{"name":"read"})");
  const auto call = Call("中国\"\\path");
  for (size_t split = 0; split <= call.size(); ++split) {
    ChatResponseParser parser;
    detail::Utf8Stream utf8;
    std::vector<ResponseDelta> deltas;
    Q4T_CHECK(parser.Init(request, kPrefix, "legacy", true));
    Q4T_CHECK(parser.Append(utf8.Append(call.substr(0, split)), &deltas));
    Q4T_CHECK(parser.Append(utf8.Append(call.substr(split)), &deltas));
    Q4T_CHECK(parser.Append(utf8.Finish(), &deltas));
    Q4T_CHECK(parser.Finish(false, &deltas));
    Q4T_CHECK(std::string_view(parser.ToolFinishReason()) == "function_call");
    const auto message = Parse(parser.MessageJson());
    Q4T_CHECK(!message.Has("tool_calls"));
    const auto* expected = message.Find("function_call");
    Q4T_CHECK(expected && expected->GetString("name") == "read");
    std::string arguments, name;
    for (const auto& delta : deltas) {
      const auto value = Parse(delta.ToJson());
      Q4T_CHECK(!value.Has("tool_calls"));
      if (const auto* fn = value.Find("function_call")) {
        Q4T_CHECK(!fn->Has("id") && !fn->Has("index"));
        name += fn->GetString("name");
        arguments += fn->GetString("arguments");
      }
    }
    Q4T_CHECK(name == "read" && arguments == expected->GetString("arguments"));
    Q4T_CHECK(Parse(arguments).GetString("path") == "中国\"\\path");
  }
  return true;
}

Q4T_TEST(legacy_tools_truncation_and_second_call_are_not_success) {
  const auto request = Request(R"(,"function_call":{"name":"read"})");
  ChatResponseParser parser;
  std::vector<ResponseDelta> deltas;
  Q4T_CHECK(parser.Init(request, kPrefix, "legacy", true));
  Q4T_CHECK(
      parser.Append("<tool_call><function=read><parameter=path>abc", &deltas));
  Q4T_CHECK(!deltas.empty() && !parser.HasToolCalls());
  Q4T_CHECK(!parser.Finish(true, &deltas));
  ChatResponseParser multiple;
  Q4T_CHECK(multiple.Init(request, kPrefix, "legacy", true));
  Q4T_CHECK(!multiple.Append(Call() + Call(), &deltas));
  return true;
}

Q4T_TEST(legacy_tools_null_controls_and_new_output_remain_modern) {
  const auto request = Parse(R"({"messages":[{"role":"user","content":"q"}],
    "functions":null,"function_call":null,"enable_thinking":false})");
  ChatRequestPlan plan;
  ChatPlanError error;
  Q4T_CHECK(PlanChatRequest(request, Config(), &plan, &error));
  Q4T_CHECK(!plan.legacy_output && !plan.constraints.active);
  Q4T_CHECK(PlanChatRequest(Request(R"(,"tool_choice":null)"), Config(), &plan,
                            &error));
  Q4T_CHECK(plan.legacy_output);
  return true;
}

Q4T_TEST(legacy_tools_choice_wire_finish_and_usage) {
  ChatChoices choices(1, false);
  Q4T_CHECK(choices.Add(0, R"({"role":"assistant","content":null,
    "function_call":{"name":"read","arguments":"{}"}})",
                        "function_call", "null", 20, 8, 0, false, -1, 0, 0));
  std::string output;
  Q4T_CHECK(choices.Json("legacy", "m", 42, &output));
  const auto value = Parse(output);
  Q4T_CHECK(value.Find("choices")->array[0].GetString("finish_reason") ==
            "function_call");
  Q4T_CHECK(value.Find("usage")->GetInt("total_tokens") == 28);
  return true;
}
