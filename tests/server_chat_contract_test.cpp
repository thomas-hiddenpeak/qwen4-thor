#include "q4t/server/chat_contract.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/chat_response_parser.h"
#include "q4t/server/chat_template.h"
#include "q4t/test.h"

#include <cstdio>
#include <string>
#include <utility>

namespace {
bool Accept(const std::string& input, bool media = false) {
  q4t::io::Json req;
  if (!q4t::io::ParseJson(input, &req, true).ok()) return false;
  return q4t::server::ValidateChatContract(req, "qwen3.8-flash-next", media)
      .ok();
}
}  // namespace

Q4T_TEST(chat_contract_attribution_and_service_tier) {
  const std::string base = R"({"messages":[{"role":"user","content":"q"}])";
  for (const auto* tier :
       {"auto", "default", "flex", "scale", "priority", "fast"})
    Q4T_CHECK(Accept(base + ",\"service_tier\":\"" + tier + "\"}"));
  Q4T_CHECK(Accept(base + R"(,"service_tier":null,"safety_identifier":null})"));
  Q4T_CHECK(Accept(base + R"(,"safety_identifier":""})"));
  std::string unicode;
  for (int i = 0; i < 128; ++i) unicode += "用";
  Q4T_CHECK(Accept(base + ",\"safety_identifier\":\"" + unicode + "\"}"));
  for (const auto& [extra, expected] :
       {std::pair{",\"safety_identifier\":\"" + unicode + "用\"",
                  "safety_identifier"},
        std::pair{std::string(R"(,"safety_identifier":true)"),
                  "safety_identifier"},
        std::pair{std::string(R"(,"service_tier":"ultrafast")"),
                  "service_tier"},
        std::pair{std::string(R"(,"service_tier":"unknown")"), "service_tier"},
        std::pair{std::string(R"(,"service_tier":[])"), "service_tier"}}) {
    q4t::io::Json request;
    Q4T_CHECK(q4t::io::ParseJson(base + extra + '}', &request));
    std::string param;
    Q4T_CHECK(!q4t::server::ValidateChatContract(request, "m", false, &param));
    Q4T_CHECK(param == expected);
  }
  return true;
}

Q4T_TEST(safety_identifier_digest_is_scoped_and_not_prompt_data) {
  using namespace q4t::server;
  q4t::io::Json request, absent, null;
  Q4T_CHECK(q4t::io::ParseJson(
      R"({"messages":[{"role":"user","content":"same question"}],)"
      R"("safety_identifier":"reader\nprivate"})",
      &request));
  Q4T_CHECK(q4t::io::ParseJson(
      R"({"messages":[{"role":"user","content":"same question"}]})", &absent));
  Q4T_CHECK(q4t::io::ParseJson(R"({"safety_identifier":null})", &null));
  const auto digest = SafetyIdentifierDigest(request, "client:a");
  Q4T_CHECK(digest.size() == 64 &&
            digest == SafetyIdentifierDigest(request, "client:a"));
  Q4T_CHECK(digest != SafetyIdentifierDigest(request, "client:b"));
  Q4T_CHECK(SafetyIdentifierDigest(absent, "client:a").empty());
  Q4T_CHECK(SafetyIdentifierDigest(null, "client:a").empty());
  std::string first, second;
  Q4T_CHECK(RenderChatPrompt(request, {"same question"}, &first));
  Q4T_CHECK(RenderChatPrompt(absent, {"same question"}, &second));
  Q4T_CHECK(first == second && first.find("private") == first.npos);
  return true;
}

Q4T_TEST(chat_contract_standard_style_and_stream_options) {
  const std::string base =
      R"({"messages":[{"role":"user","content":"q"}])";
  for (const auto* effort : {"none", "minimal", "low", "medium", "high",
                              "xhigh", "max"}) {
    Q4T_CHECK(Accept(base + ",\"reasoning_effort\":\"" + effort + "\"}"));
    Q4T_CHECK(Accept(base + ",\"chat_template_kwargs\":{"
                                "\"reasoning_effort\":\"" + effort + "\"}}"));
  }
  for (const auto* extra :
       {R"(,"reasoning_effort":null,"verbosity":null)",
        R"(,"verbosity":"low")", R"(,"verbosity":"medium")",
        R"(,"verbosity":"high")", R"(,"stream_options":null)",
        R"(,"stream":true,"stream_options":{})",
        R"(,"stream":true,"stream_options":{"include_obfuscation":false})",
        R"(,"stream":true,"stream_options":{"include_obfuscation":true,
             "include_usage":true})"})
    Q4T_CHECK(Accept(base + extra + '}'));
  for (const auto& [extra, path] :
       {std::pair{R"(,"stream_options":{})", "stream_options"},
        {R"(,"stream":false,"stream_options":{"include_usage":false})",
         "stream_options"},
        {R"(,"stream":true,"stream_options":{"include_obfuscation":null})",
         "stream_options.include_obfuscation"},
        {R"(,"verbosity":"verbose")", "verbosity"},
        {R"(,"verbosity":false)", "verbosity"},
        {R"(,"reasoning_effort":"other")", "reasoning_effort"},
        {R"(,"reasoning_effort":true)", "reasoning_effort"}}) {
    q4t::io::Json request;
    Q4T_CHECK(q4t::io::ParseJson(base + extra + '}', &request));
    std::string param;
    Q4T_CHECK(!q4t::server::ValidateChatContract(request, "m", false, &param));
    Q4T_CHECK(param == path);
  }
  Q4T_CHECK(!Accept(R"({"prompt":"q","verbosity":"low"})"));
  return true;
}

Q4T_TEST(chat_contract_error_param_is_explicit) {
  const std::pair<const char*, const char*> cases[] = {
      {R"({"prompt":"x","temperature":3})", "temperature"},
      {R"({"prompt":"x","max_completion_tokens":0})", "max_completion_tokens"},
      {R"({"prompt":"x","model":"wrong"})", "model"},
      {R"({"prompt":"x","stream_options":{"include_usage":1}})",
       "stream_options.include_usage"},
      {R"({"messages":[{"role":"function","content":"x"}]})",
       "messages[0].role"},  // This function result has no preceding call.
      {R"({"prompt":"x","unknown":true})", "unknown"},
      {R"([])", "body"}};
  for (const auto& [wire, expected] : cases) {
    q4t::io::Json request;
    Q4T_CHECK(q4t::io::ParseJson(wire, &request, true));
    std::string param = "stale";
    Q4T_CHECK(!q4t::server::ValidateChatContract(request, "qwen3.8-flash-next",
                                                 false, &param));
    Q4T_CHECK(param == expected);
  }
  q4t::io::Json request;
  Q4T_CHECK(q4t::io::ParseJson(R"({"prompt":"x"})", &request, true));
  std::string param = "stale";
  Q4T_CHECK(q4t::server::ValidateChatContract(request, "qwen3.8-flash-next",
                                              false, &param));
  Q4T_CHECK(param.empty());
  return true;
}

Q4T_TEST(chat_contract_nested_error_locations) {
  const std::pair<const char*, const char*> cases[] = {
      {R"({"prompt":"q","bad.key":0})", R"(["bad.key"])"},
      {R"({"prompt":"q","stream":true,"stream_options":{"x.y[0]":0}})",
       R"(stream_options["x.y[0]"])"},
      {R"({"messages":[],"chat_template_kwargs":{"":true}})",
       R"(chat_template_kwargs[""])"},
      {R"({"messages":[],"chat_template_kwargs":{"enable_thinking":"yes"}})",
       "chat_template_kwargs.enable_thinking"},
      {R"({"messages":[{"role":"user","content":"a"},
                       {"role":"user","content":"b","x.y":0}]})",
       R"(messages[1]["x.y"])"},
      {R"({"messages":[{"role":"user","content":[{"text":"a"},
                       {"type":"text","text":"b","x[0]":0}]}]})",
       R"(messages[0].content[1]["x[0]"])"},
      {R"({"messages":[{"role":"user","content":[{"text":42}]}]})",
       "messages[0].content[0].text"},
      {R"({"messages":[{"role":"developer","content":[{"text":"q","x":0}]}]})",
       "messages[0].content[0].x"},
      {R"({"messages":[{"role":"assistant","content":[
          {"type":"refusal","refusal":"no","x":0}]}]})",
       "messages[0].content[0].x"},
      {R"({"messages":[{"role":"user","content":[
          {"type":"file","file":{},"unrelated":0}]}]})",
       "messages[0].content[0].unrelated"},
      {R"({"messages":[{"role":"user","content":[{"image_url":true}]}]})",
       "messages[0].content[0].image_url"},
      {R"({"messages":[{"role":"user","content":[{"image_url":{"url":0}}]}]})",
       "messages[0].content[0].image_url.url"},
      {R"({"messages":[{"role":"user","content":[
          {"image_url":{"url":"a","detail":"invalid"}}]}]})",
       "messages[0].content[0].image_url.detail"},
      {R"({"messages":[{"role":"user","content":[
          {"image_url":{"url":"a","x.y":0}}]}]})",
       R"(messages[0].content[0].image_url["x.y"])"},
      {R"({"messages":[{"role":"user","content":[
          {"video_frames":["a",{"url":"b","stray":0}]}]}]})",
       "messages[0].content[0].video_frames[1].stray"},
      {R"({"messages":[{"role":"user","content":[
          {"video_frames":["a",{}]}]}]})",
       "messages[0].content[0].video_frames[1].url"}};
  bool matched = true;
  for (const auto& [wire, expected] : cases) {
    q4t::io::Json request;
    Q4T_CHECK(q4t::io::ParseJson(wire, &request, true));
    std::string param = "stale";
    const auto status = q4t::server::ValidateChatContract(
        request, "m", true, &param, false, true);
    if (status || param != expected) {
      std::fprintf(stderr, "expected %s, got %s (%s)\n", expected,
                   param.c_str(), status.message().c_str());
      matched = false;
    }
  }
  Q4T_CHECK(matched);
  return true;
}

Q4T_TEST(chat_contract_tool_definition_error_locations) {
  const std::pair<const char*, const char*> cases[] = {
      {R"(false)", "tools"},
      {R"([null])", "tools[0]"},
      {R"([{"type":"other","function":{}}])", "tools[0].type"},
      {R"([{"type":"function"}])", "tools[0].function"},
      {R"([{"type":"function","function":{"name":"f","strict":1}}])",
       "tools[0].function.strict"},
      {R"([{"type":"function","function":{"name":"f","parameters":null}}])",
       "tools[0].function.parameters"},
      {R"([{"type":"function","function":{"name":"f"}},
            {"type":"function","function":{"name":"f"}}])",
       "tools[1].function.name"},
      {R"([{"type":"function","function":{"name":"f","a.b":true}}])",
       "tools[0].function[\"a.b\"]"}};
  for (const auto& [tools, expected] : cases) {
    q4t::io::Json request;
    Q4T_CHECK(q4t::io::ParseJson(
        std::string(
            R"({"messages":[{"role":"user","content":"hi"}],"tools":)") +
            tools + "}",
        &request, true));
    std::string param = "stale";
    Q4T_CHECK(!q4t::server::ValidateChatContract(request, "m", false, &param));
    Q4T_CHECK(param == expected);
  }
  return true;
}

Q4T_TEST(chat_contract_greedy_neutral_options) {
  Q4T_CHECK(Accept(R"({"prompt":"hello","temperature":0,"top_p":1,
    "n":1,"seed":20260920,"presence_penalty":0,"frequency_penalty":0,
    "repetition_penalty":1,"stop":[],"logprobs":false,
    "logit_bias":{},"response_format":{"type":"text"},"user":"test",
    "model":"qwen3.8-flash-next","stream":true,
    "stream":true,"stream_options":{"include_usage":true},"max_tokens":1})"));
  Q4T_CHECK(Accept(R"({"prompt":"hello","seed":null,"stop":null})"));
  Q4T_CHECK(Accept(R"({"prompt":"hello","max_tokens":2147483647})"));
  return true;
}

Q4T_TEST(chat_contract_sampling_fields_are_executable) {
  for (const char* field :
       {R"("temperature":0.5)", R"("top_p":0.9)", R"("n":2)",
        R"("frequency_penalty":1)", R"("presence_penalty":1)",
        R"("logprobs":true)", R"("logprobs":true,"top_logprobs":20)",
        R"("logit_bias":{"1":1})", R"("seed":9223372036854775807)"})
    Q4T_CHECK(Accept(std::string("{\"prompt\":\"hello\",") + field + "}"));
  for (const char* field :
       {R"("temperature":3)", R"("top_p":1.1)", R"("n":129)",
        R"("repetition_penalty":1.1)", R"("top_logprobs":1)", R"("top_k":1)",
        R"("response_format":{"type":"json_object"})",
        R"("tool_choice":"required")", R"("parallel_tool_calls":false)",
        R"("temprature":0)"})
    Q4T_CHECK(!Accept(std::string("{\"prompt\":\"hello\",") + field + "}"));
  return true;
}

Q4T_TEST(chat_contract_completion_token_budget) {
  for (const auto* fields :
       {R"("max_completion_tokens":1)", R"("max_completion_tokens":2147483647)",
        R"("max_completion_tokens":null,"max_tokens":10)",
        R"("max_completion_tokens":10,"max_tokens":null)",
        R"("max_completion_tokens":null,"max_tokens":null)"})
    Q4T_CHECK(Accept(std::string(R"({"prompt":"hello",)") + fields + "}"));
  for (const auto* fields :
       {R"("max_completion_tokens":0)", R"("max_completion_tokens":true)",
        R"("max_completion_tokens":1.5)", R"("max_completion_tokens":"10")",
        R"("max_completion_tokens":2147483648)",
        R"("max_completion_tokens":10,"max_tokens":10)",
        R"("max_completion_tokens":10,"max_tokens":20)"})
    Q4T_CHECK(!Accept(std::string(R"({"prompt":"hello",)") + fields + "}"));
  return true;
}

Q4T_TEST(chat_contract_no_silent_message_semantics) {
  for (const auto* message :
       {R"({"role":"user","content":"hello","name":17})",
        R"({"role":"assistant","content":"x","refusal":17})",
        R"({"role":"user","content":"x","reasoning_content":"lost"})",
        R"({"role":"user","content":"x","tool_calls":[]})",
        R"({"role":"user","content":"x","contnet":"lost"})",
        R"({"role":"user","content":[{"type":"file","text":"lost"}]})",
        R"({"role":"user","content":[{"type":"text","text":"x","extra":1}]})"})
    Q4T_CHECK(!Accept(std::string(R"({"messages":[)") + message + "]}"));
  Q4T_CHECK(Accept(R"({"messages":[{"role":"user","content":"hi"},
      {"role":"assistant","content":"hello","refusal":null}]})"));
  return true;
}

Q4T_TEST(chat_contract_rejects_wrong_types_and_ambiguous_input) {
  for (const char* bad :
       {R"({})", R"({"prompt":"x","messages":[]})", R"({"prompt":1})",
        R"({"messages":[]})", R"({"prompt":"x","stream":1})",
        R"({"prompt":"x","max_tokens":0})",
        R"({"prompt":"x","max_tokens":1.5})",
        R"({"prompt":"x","max_tokens":2147483648})",
        R"({"prompt":"x","max_tokens":true})",
        R"({"prompt":"x","temperature":false})",
        R"({"prompt":"x","seed":9223372036854775808})",
        R"({"prompt":"x","seed":1.5})", R"({"prompt":"x","model":"other"})",
        R"({"prompt":"x","stream_options":{"include_usage":1}})",
        R"({"prompt":"x","stream_options":{"extra":true}})"}) {
    Q4T_CHECK(!Accept(bad));
  }
  return true;
}

Q4T_TEST(chat_contract_template_options_are_explicit) {
  Q4T_CHECK(Accept(R"({"messages":[{"role":"user","content":"x"}],
    "tools":[],"chat_template_kwargs":{"enable_thinking":false,
    "preserve_thinking":true,"reasoning_effort":"low"}})"));
  Q4T_CHECK(!Accept(R"({"prompt":"x","enable_thinking":false})"));
  Q4T_CHECK(!Accept(R"({"messages":[{"role":"user","content":"x"}],
    "chat_template_kwargs":{"enable_thinking":false,
    "reasoning_effort":"invalid"}})"));
  Q4T_CHECK(!Accept(R"({"messages":[{"role":"user","content":"x"}],
    "chat_template_kwargs":{"unknown":true}})"));
  return true;
}

Q4T_TEST(chat_contract_media_rejected_before_decoding) {
  const std::string image = R"({"messages":[{"role":"user","content":[
    {"type":"image_url","image_url":{"url":"not even valid base64"}}]}]})";
  const std::string video = R"({"messages":[{"role":"user","content":[
    {"video_frames":["invalid","invalid"]}]}]})";
  Q4T_CHECK(!Accept(image));
  Q4T_CHECK(!Accept(video));
  // Explicit experimental mode only passes this policy gate, not decoding.
  Q4T_CHECK(Accept(image, true));
  Q4T_CHECK(Accept(video, true));
  Q4T_CHECK(Accept(R"({"messages":[{"role":"user","content":[
    {"type":"text","text":"hello"}]}]})"));
  return true;
}

Q4T_TEST(chat_contract_parsed_response_options) {
  Q4T_CHECK(Accept(R"({"messages":[{"role":"user","content":"x"}],
    "parse_response":true,"tool_choice":"auto","parallel_tool_calls":true})"));
  Q4T_CHECK(Accept(R"({"messages":[{"role":"user","content":"x"}],
    "parse_response":false})"));
  Q4T_CHECK(Accept(R"({"prompt":"x","parse_response":false})"));
  for (const char* bad :
       {R"({"prompt":"x","parse_response":true})",
        R"({"messages":[],"parse_response":"false"})",
        R"({"messages":[],"parse_response":false,"tool_choice":"auto"})",
        R"({"messages":[],"tool_choice":"none"})",
        R"({"messages":[],"tool_choice":"required"})",
        R"({"messages":[],"parallel_tool_calls":false})"})
    Q4T_CHECK(!Accept(bad));
  return true;
}

Q4T_TEST(chat_contract_tool_definitions_all_modes) {
  for (const auto* mode :
       {"", R"(,"parse_response":false)", R"(,"tool_choice":"auto")",
        R"(,"tool_choice":"none")"}) {
    for (const auto* tool :
         {R"({"type":"function","strict":true,"function":{"name":"f"}})",
          R"({"type":"function","function":{"name":"f","paramaters":{}}})",
          R"({"type":"function","function":{"name":"f","description":null}})",
          R"({"type":"function","function":{"name":"f","parameters":null}})",
          R"({"type":"function","function":{"name":"f","strict":1}})",
          R"({"type":"custom","function":{"name":"f"}})",
          R"({"function":{"name":"f"}})",
          R"({"type":"function","function":{"name":"bad\u0000name"}})",
          R"({"type":"function","function":{"name":"f"},"extra":false})"}) {
      const auto text = std::string(R"({"messages":[{"role":"user",)"
                                    R"("content":"q"}],"tools":[)") +
                        tool + ']' + mode + '}';
      Q4T_CHECK(!Accept(text));
      q4t::io::Json request;
      Q4T_CHECK(q4t::io::ParseJson(text, &request, true).ok());
      std::string prompt = "clear on failure";
      Q4T_CHECK(!q4t::server::RenderChatPrompt(request, {"q"}, &prompt).ok());
      Q4T_CHECK(prompt.empty());
      q4t::server::ChatResponseParser parser;
      Q4T_CHECK(!parser
                     .Init(request,
                           "<|im_start|>assistant\n<think>\n\n</think>\n\n",
                           "r", true)
                     .ok());
    }
  }
  // An advisory schema can retain ordinary JSON Schema keywords. Only the
  // constrained mode promises validation against the finite schema profile.
  Q4T_CHECK(Accept(R"({"messages":[{"role":"user","content":"q"}],
    "tools":[{"type":"function","function":{"name":"f","strict":null,
    "parameters":{"type":"object","properties":{"id":{"type":"number",
    "default":1.0}}}}}]})"));
  Q4T_CHECK(!Accept(R"({"messages":[{"role":"user","content":"q"}],
    "tools":[{"type":"function","function":{"name":"f"}},
    {"type":"function","function":{"name":"f"}}]})"));
  return true;
}

Q4T_TEST(chat_contract_nullable_defaults_are_field_specific) {
  Q4T_CHECK(Accept(R"({"prompt":"q","temperature":null,"top_p":null,
    "n":null,"frequency_penalty":null,"presence_penalty":null,"stream":null,
    "stream_options":null,"user":null})"));
  for (const auto* key :
       {"model", "repetition_penalty", "request_id", "cancel_token",
        "request_timeout_ms", "prefix_cache_write_tokens", "parse_response"})
    Q4T_CHECK(!Accept(std::string(R"({"prompt":"q",")") + key + "\":null}"));
  for (const auto* field : {R"("temperature":"0")", R"("top_p":false)",
                            R"("n":[])", R"("stream_options":[])"})
    Q4T_CHECK(!Accept(std::string(R"({"prompt":"q",)") + field + '}'));
  return true;
}

Q4T_TEST(chat_contract_exact_numeric_spelling) {
  for (const auto* fields :
       {R"("max_tokens":1.0000000000000001)",
        R"("max_completion_tokens":2147483647.00000001)",
        R"("request_timeout_ms":1.0000000000000001)",
        R"("prefix_cache_write_tokens":1024.00000000000001)",
        R"("seed":9007199254740991.1)", R"("seed":1.0000000000000001)",
        R"("n":1.0000000000000001)", R"("top_p":1.0000000000000001)",
        R"("temperature":1e-400)", R"("top_logprobs":1e-400)"})
    Q4T_CHECK(!Accept(std::string(R"({"prompt":"q",)") + fields + '}'));
  for (const auto* fields :
       {R"("max_tokens":1.0000000000000000)", R"("max_tokens":10e-1)",
        R"("max_completion_tokens":21474836470e-1)",
        R"("request_timeout_ms":1e3)", R"("seed":-9007199254740991)",
        R"("temperature":-0.0)", R"("n":1e0)"})
    Q4T_CHECK(Accept(std::string(R"({"prompt":"q",)") + fields + '}'));
  return true;
}

Q4T_TEST(chat_contract_cancellation_shape_and_credentials) {
  const std::string key(64, 'a');
  const std::string fields =
      R"("request_id":"task-1","cancel_token":")" + key + '"';
  q4t::io::Json req;
  Q4T_CHECK(q4t::io::ParseJson('{' + fields + '}', &req).ok());
  Q4T_CHECK(q4t::server::ValidateCancelContract(req).ok());
  Q4T_CHECK(Accept(R"({"prompt":"q",)" + fields + '}'));
  for (const auto& text : std::initializer_list<std::string>{
           "{}", '{' + fields + R"(,"dry_run":true})",
           '{' + fields + R"(,"reason":"ignore"})",
           R"({"cancel_token":")" + key + R"("})",
           R"({"request_id":null,"cancel_token":")" + key + R"("})",
           R"({"request_id":"chatcmpl-auto-1","cancel_token":")" + key +
               R"("})",
           R"({"request_id":"bad/id","cancel_token":")" + key + R"("})",
           R"({"request_id":"x","cancel_token":"A"})",
           R"({"request_id":"x","cancel_token":null})"}) {
    Q4T_CHECK(q4t::io::ParseJson(text, &req).ok());
    Q4T_CHECK(!q4t::server::ValidateCancelContract(req).ok());
  }
  Q4T_CHECK(!Accept(R"({"prompt":"q","request_id":"x"})"));
  Q4T_CHECK(!Accept(R"({"prompt":"q","cancel_token":")" + key + R"("})"));
  for (const auto* number : {"null", "true", "0", "10800001", "1.1"})
    Q4T_CHECK(!Accept(std::string(R"({"prompt":"q","request_timeout_ms":)") +
                      number + '}'));
  return true;
}
