#include "q4t/server/responses_plan.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_response_parser.h"
#include "q4t/server/completion_plan.h"
#include "q4t/server/input_contract.h"

#include <cmath>
#include <filesystem>
#include <fstream>
#include <iterator>

#include "q4t/server/chat_template.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/request_json.h"
#include "q4t/server/token_logprobs.h"
#include "q4t/server/responses_output.h"
#include "q4t/vision/media_plan.h"
#include "q4t/test.h"

namespace {
using q4t::io::Json;
using namespace q4t::server;
Json Read(const std::string& text) {
  Json result;
  const auto status =
      q4t::io::ParseJson(text, &result, true, kSchemaJsonLimits);
  if (!status) throw std::runtime_error(status.message());
  return result;
}
ChatPlanConfig Config() {
  ChatPlanConfig config;
  config.model = "base";
  config.model_aliases = {"org/alias"};
  config.max_len = 8192;
  config.token_vocab = 512;
  config.structured = true;
  return config;
}
bool Envelope(const std::string& text, ResponsesEnvelope* result,
              ChatPlanError* error) {
  return ParseResponsesEnvelope(Read(text), Config(), result, error).ok();
}
}  // namespace

Q4T_TEST(responses_background_http_options_and_window_conditions) {
  ResponsesEnvelope plan;
  ChatPlanError error;
  const auto accepts = [&](std::string fields) {
    return Envelope(R"({"input":"hi",)" + fields + "}", &plan, &error);
  };
  Q4T_CHECK(accepts(R"("background_options":{})"));
  Q4T_CHECK(accepts(R"("background_options":{"completion_window":"soonest"},
                       "stream":true,"service_tier":"priority")"));
  Q4T_CHECK(accepts(R"("background":null,"background_options":{
                         "continuation_id":"user group/甲"})"));
  for (const std::string window : {"2h", "8h"}) {
    const auto options = R"("background_options":{"completion_window":")" +
                         window + R"(","continuation_id":"related"})";
    for (const std::string extra :
         {"", R"(,"service_tier":"auto","stream":false)",
          R"(,"stream":null,"service_tier":null)",
          R"(,"service_tier":"default")"}) {
      Q4T_CHECK(accepts(options + R"(,"background":true)" + extra));
      Q4T_CHECK(plan.background && !plan.stream &&
                !plan.options.Has("background_options") &&
                plan.options.GetString("service_tier") == "default" &&
                plan.previous_response_id.empty() &&
                plan.conversation_id.empty());
      Q4T_CHECK(plan.request.Find("background_options")
                    ->GetString("continuation_id") == "related");
    }
    for (const std::string extra :
         {"", R"(,"background":null)", R"(,"background":false)",
          R"(,"background":true,"stream":true)",
          R"(,"background":true,"service_tier":"priority")",
          R"(,"background":true,"service_tier":"fast")",
          R"(,"background":true,"service_tier":"flex")"}) {
      Q4T_CHECK(!accepts(options + extra));
      Q4T_CHECK(error.http_status == 400 &&
                error.param == "background_options.completion_window");
    }
  }
  for (const auto& [json, suffix] :
       std::vector<std::pair<std::string, std::string>>{
           {"null", ""},
           {"false", ""},
           {"[]", ""},
           {R"({"unknown":1})", ".unknown"},
           {R"({"completion_window":"24h"})", ".completion_window"},
           {R"({"completion_window":null})", ".completion_window"},
           {R"({"continuation_id":null})", ".continuation_id"},
           {R"({"continuation_id":42})", ".continuation_id"}}) {
    Q4T_CHECK(!accepts(R"("background_options":)" + json));
    Q4T_CHECK(error.http_status == 400 &&
              error.param == "background_options" + suffix);
  }
  Json result;
  Q4T_CHECK(!NormalizeResponsesCompactRequest(
      Read(R"({"model":"base","background_options":{}})"), Config(), &result,
      &error));
  Q4T_CHECK(error.param == "background_options");
  return true;
}

Q4T_TEST(responses_credentials_report_the_same_invalid_field_as_text_apis) {
  const std::string token = R"("cancel_token":")" + std::string(64, 'a') + '"';
  const std::string id = R"("request_id":"trace_1")";
  const auto config = Config();
  const auto check = [&](const std::string& fields, std::string_view field) {
    const auto suffix = fields.empty() ? "}" : "," + fields + "}";
    const auto matches = [&](const q4t::Status& status,
                             const std::string& param) {
      return status.ok() == field.empty() && param == field &&
             status.message().find(std::string(64, 'a')) == std::string::npos;
    };
    ChatPlanError error;
    ResponsesEnvelope response;
    const auto result = ParseResponsesEnvelope(
        Read(R"({"model":"base","input":"hi")" + suffix), config, &response,
        &error);
    Q4T_CHECK(matches(result, error.param));
    if (!result) Q4T_CHECK(error.http_status == 400);
    CompletionRequestPlan completion;
    const auto text = PlanCompletionRequest(
        Read(R"({"model":"base","prompt":"hi")" + suffix), config,
        &completion, &error);
    Q4T_CHECK(matches(text, error.param));
    if (!text) Q4T_CHECK(error.http_status == 400);
    std::string param;
    const auto chat = ValidateChatContract(
        Read(R"({"model":"base","messages":[{"role":"user","content":"hi"}])" +
             suffix),
        config.model, false, &param);
    Q4T_CHECK(matches(chat, param));
    // Explicit cancellation requires both fields even when generation can
    // omit them. The public cancellation error does not expose the token.
    Q4T_CHECK(ValidateCancelContract(Read("{" + fields + "}")).ok() ==
              (field.empty() && !fields.empty()));
    return true;
  };
  Q4T_CHECK(check(id, "cancel_token"));
  for (const std::string value : {"null", "false", "0", "{}", "[]",
                                  R"("short")"})
    Q4T_CHECK(check(id + R"(,"cancel_token":)" + value, "cancel_token"));
  for (const auto& invalid : {std::string(63, 'a'), std::string(65, 'a'),
                              std::string(64, 'A'), std::string(64, 'g')})
    Q4T_CHECK(check(id + R"(,"cancel_token":")" + invalid + '"',
                    "cancel_token"));
  Q4T_CHECK(check(token, "request_id"));
  Q4T_CHECK(check(R"("request_id":null,"cancel_token":null)", "request_id"));
  Q4T_CHECK(check(R"("request_id":"chatcmpl-auto-1",)" + token, "request_id"));
  Q4T_CHECK(check(R"("request_id":"bad id",)" + token, "request_id"));
  Q4T_CHECK(check("", ""));
  Q4T_CHECK(check(id + "," + token, ""));
  return true;
}

Q4T_TEST(responses_audio_explicit_selection_budget_and_errors) {
  auto config = Config();
  config.default_max_tokens = 256;
  config.native_tts_output_tokens = 321;
  ResponsesEnvelope result;
  ChatPlanError error;
  const auto parse = [&](std::string request) {
    return ParseResponsesEnvelope(Read(request), config, &result, &error).ok();
  };
  const std::string selected =
      R"({"input":"hi","q4t_audio":{"format":"pcm16","voice":"Ryan"}})";
  Q4T_CHECK(!parse(selected) && error.http_status == 503);
  config.native_tts_enabled = true;
  Q4T_CHECK(parse(selected) && result.audio.enabled);
  Q4T_CHECK(result.audio.speech.voice == "Ryan" &&
            result.options.GetInt("max_output_tokens") == 577);
  Q4T_CHECK(parse(R"({"input":"hi","max_output_tokens":48,
                     "q4t_audio":{"format":"pcm16","voice":{"id":"my_voice"}}})"));
  Q4T_CHECK(result.audio.speech.voice_id &&
            result.options.GetInt("max_output_tokens") == 48);
  Q4T_CHECK(parse(R"({"input":"hi"})") && !result.audio.enabled &&
            result.options.GetInt("max_output_tokens") == 256);
  for (const auto& [options, field] :
       {std::pair{"null", "q4t_audio"},
        {"{}", "q4t_audio.format"},
        {R"({"format":"mp3","voice":"Ryan"})", "q4t_audio.format"},
        {R"({"format":"pcm16","voice":""})", "q4t_audio.voice"},
        {R"({"format":"pcm16","voice":"Ryan","extra":1})",
         "q4t_audio.extra"}}) {
    Q4T_CHECK(
        !parse(std::string(R"({"input":"hi","q4t_audio":)") + options + "}") &&
        error.param == field);
  }
  Q4T_CHECK(!parse(R"({"input":"hi","modalities":["audio"]})"));
  return true;
}

Q4T_TEST(responses_plan_sdk_field_nullability_and_tier_oracle) {
  const auto path = std::filesystem::path(__FILE__).parent_path() /
                    "fixtures/responses_fields/sdk_vectors.json";
  std::ifstream file(path);
  Q4T_CHECK(file.good());
  const auto document = Read(std::string(std::istreambuf_iterator<char>(file),
                                        std::istreambuf_iterator<char>()));
  Q4T_CHECK(document.GetString("profile") == "q4t-sdk-responses-fields-v1");
  const auto* vectors = document.GetArray("vectors");
  Q4T_CHECK(vectors && vectors->array.size() == 44);
  for (const auto& row : vectors->array) {
    ResponsesEnvelope envelope;
    ChatPlanError error;
    const auto status = ParseResponsesEnvelope(*row.Find("request"), Config(),
                                               &envelope, &error);
    const bool expected = row.GetBool("wire_accepted", row.GetBool("accepted"));
    if (status.ok() != expected)
      std::fprintf(stderr, "%s: native=%d expected=%d %s %s\n",
                   row.GetString("name").c_str(), status.ok(),
                   expected, error.param.c_str(), status.message().c_str());
    Q4T_CHECK(status.ok() == expected);
    if (!status)
      Q4T_CHECK(error.http_status == 400 &&
                error.param == row.GetString("param"));
  }
  return true;
}

Q4T_TEST(responses_plan_published_create_defaults) {
  ChatPlanError error;
  ResponsesEnvelope omitted, explicit_defaults, overrides;
  Q4T_CHECK(Envelope(R"({"input":"hi"})", &omitted, &error));
  Q4T_CHECK(Envelope(R"({"input":"hi","store":true,"stream":false,
      "background":false,"parallel_tool_calls":true,"temperature":1,"top_p":1,
      "conversation":null,"service_tier":"auto","truncation":"disabled"})",
                     &explicit_defaults, &error));
  for (const auto* result : {&omitted, &explicit_defaults}) {
    Q4T_CHECK(result->store && !result->stream && !result->background);
    Q4T_CHECK(result->conversation_id.empty() && !result->truncate);
    Q4T_CHECK(result->options.GetBool("parallel_tool_calls"));
    Q4T_CHECK(result->options.GetNumber("temperature") == 1.0);
    Q4T_CHECK(result->options.GetNumber("top_p") == 1.0);
    Q4T_CHECK(result->options.GetString("truncation") == "disabled");
    Q4T_CHECK(result->options.GetString("service_tier") == "default");
  }
  Q4T_CHECK(Envelope(R"({"input":"hi","store":false,"stream":true,
      "parallel_tool_calls":false,"temperature":0,"top_p":0.25,
      "conversation":"conv_a","service_tier":"priority","truncation":"auto"})",
                     &overrides, &error));
  Q4T_CHECK(!overrides.store && overrides.stream);
  Q4T_CHECK(overrides.conversation_id == "conv_a" && overrides.truncate);
  Q4T_CHECK(!overrides.options.GetBool("parallel_tool_calls", true));
  Q4T_CHECK(overrides.options.GetNumber("temperature", -1) == 0.0);
  Q4T_CHECK(overrides.options.GetNumber("top_p") == 0.25);
  Q4T_CHECK(overrides.options.GetString("service_tier") == "priority");
  return true;
}

Q4T_TEST(responses_nullable_user_preserves_the_envelope_and_generation) {
  ResponsesEnvelope omitted, supplied;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"input":"hi","safety_identifier":"client"})",
                     &omitted, &error));
  Q4T_CHECK(Envelope(R"({"input":"hi","safety_identifier":"client",
      "user":null})", &supplied, &error));
  Q4T_CHECK(!omitted.request.Has("user") && supplied.request.Has("user"));
  Q4T_CHECK(supplied.request.Find("user")->IsNull());
  Q4T_CHECK(OutputJson(omitted.options) == OutputJson(supplied.options));
  Q4T_CHECK(supplied.options.GetString("safety_identifier") == "client");
  ResponsesGenerationPlan first, second;
  Q4T_CHECK(PrepareResponsesGeneration(omitted, *omitted.request.Find("input"),
                                       Config(), &first, &error));
  Q4T_CHECK(PrepareResponsesGeneration(supplied, *supplied.request.Find("input"),
                                       Config(), &second, &error));
  Q4T_CHECK(OutputJson(first.generation_request) ==
            OutputJson(second.generation_request));
  return true;
}

Q4T_TEST(responses_plan_input_type_and_nullable_compact_adapter) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  for (const auto* input : {"null", "42", "true", "{}"}) {
    Q4T_CHECK(!Envelope(std::string("{\"instructions\":\"Answer\",\"input\":") +
                            input + '}',
                        &envelope, &error));
    Q4T_CHECK(error.param == "input" && error.http_status == 400);
  }
  Q4T_CHECK(Envelope(R"({"instructions":"Answer"})", &envelope, &error));
  q4t::io::Json normalized;
  Q4T_CHECK(NormalizeResponsesCompactRequest(
      Read(R"({"model":null,"input":null,"prompt_cache_options":null,
        "instructions":"Answer","service_tier":"fast"})"),
      Config(), &normalized, &error));
  Q4T_CHECK(!normalized.Has("input") &&
            !normalized.Has("prompt_cache_options"));
  Q4T_CHECK(ParseResponsesEnvelope(normalized, Config(), &envelope, &error));
  Q4T_CHECK(envelope.options.GetString("model") == "base");
  return true;
}

Q4T_TEST(responses_history_image_overflow_points_to_original_content_part) {
  auto config = Config();
  config.allow_media = true;
  const std::string image =
      R"({"type":"input_image","detail":"low","image_url":")"
      R"(data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1Pe)"
      R"(AAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC"})";
  std::string parts = image;
  for (int i = 1; i < 9; ++i) parts += "," + image;
  for (const std::string phase : {"null", R"("commentary")",
                                  R"("final_answer")"}) {
    const auto input = Read(
        R"([{"role":"assistant","phase":)" + phase + R"(,"content":[)" +
        parts + R"(]},{"role":"user","content":"What is shown?"}])");
    for (bool guide : {false, true}) {
      auto request = Read(guide ? R"({"model":"base","instructions":"Look",
                                       "text":{"verbosity":"low"}})"
                                : R"({"model":"base"})");
      request.object.emplace_back("input", input);
      ResponsesEnvelope envelope;
      ChatPlanError error;
      Q4T_CHECK(ParseResponsesEnvelope(request, config, &envelope, &error));
      ResponsesGenerationPlan plan;
      Q4T_CHECK(
          !PrepareResponsesGeneration(envelope, input, config, &plan, &error));
      Q4T_CHECK(error.http_status == 400 &&
                error.param == "input[0].content[8]");
    }
  }
  return true;
}

Q4T_TEST(responses_history_images_keep_their_role_phase_and_source_span) {
  auto config = Config();
  config.allow_media = true;
  const std::string image =
      R"({"type":"input_image","detail":"low","image_url":")"
      R"(data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1Pe)"
      R"(AAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC"})";
  const std::string marker = "<|vision_start|><|image_pad|><|vision_end|>";
  for (const std::string role : {"user", "system", "developer", "assistant"}) {
    const bool assistant = role == "assistant";
    const std::string phase = assistant ? R"("commentary")" : "null";
    const auto input = Read(
        R"([{"type":"message","id":"msg_one","status":"completed","role":")" +
        role + R"(","phase":)" + phase +
        R"(,"content":[{"type":"input_text","text":"Before"},)" + image +
        R"(,{"type":"input_text","text":"After"}]},)"
        R"({"role":"user","content":"What is shown?"}])");
    auto request = Read(R"({"model":"base"})");
    request.object.emplace_back("input", input);
    ResponsesEnvelope envelope;
    ChatPlanError error;
    Q4T_CHECK(ParseResponsesEnvelope(request, config, &envelope, &error));
    ResponsesGenerationPlan plan;
    Q4T_CHECK(
        PrepareResponsesGeneration(envelope, input, config, &plan, &error));
    const auto& chat = plan.chat.Request(plan.generation_request);
    const auto* messages = chat.GetArray("messages");
    Q4T_CHECK(messages && messages->array.size() == 2 &&
              messages->array[0].GetString("role") == role);
    std::string prompt;
    std::vector<VisionItem> images;
    ChatPromptLayout layout;
    Q4T_CHECK(PrepareChatPrompt(
        chat, plan.chat.constraints, &prompt, &images, &error.param, &error.code,
        &layout, false, {}, plan.chat.responses_tool_media));
    const size_t index = assistant ? 2 : 1;
    Q4T_CHECK(images.size() == 1 && images[0].message_index == 0 &&
              images[0].part_index == index && images[0].frames.size() == 1 &&
              images[0].detail == q4t::vision::ImageDetail::kLow);
    const auto text = (assistant ? "[Response phase: commentary]\n" : "") +
                      std::string("Before") + marker + "After";
    const auto header = "<|im_start|>" +
                        (role == "developer" ? "system" : role) + "\n";
    Q4T_CHECK(layout.messages.size() == 2 && layout.part_ends.size() == 2 &&
              layout.part_ends[0].size() == index + 2);
    const size_t begin = layout.messages[0].prompt_begin;
    const auto start = prompt.rfind("<|im_start|>", begin);
    Q4T_CHECK(start != prompt.npos &&
              prompt.compare(start, header.size(), header) == 0 &&
              prompt.substr(begin, text.size()) == text &&
              layout.part_ends[0][index] == text.find("After") &&
              layout.messages[0].prompt_end <= layout.messages[1].prompt_begin);
    // The same internal message cannot opt into Responses policy via Chat.
    if (role != "user") {
      Q4T_CHECK(!ValidateChatContract(chat, config.model, true));
      Q4T_CHECK(!PrepareChatPrompt(chat, plan.chat.constraints, &prompt,
                                   &images, &error.param));
    }
    auto disabled = config;
    disabled.allow_media = false;
    Q4T_CHECK(
        !PrepareResponsesGeneration(envelope, input, disabled, &plan, &error));
  }
  return true;
}

Q4T_TEST(responses_image_context_drives_geometry_and_preserves_detail_history) {
  using namespace q4t::vision;
  auto config = Config();
  config.allow_media = true;
  const std::string uri =
      "data:image/png;base64,"
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAA"
      "DElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC";
  auto input =
      Read(std::string(R"([{"role":"user","content":[)") +
           R"({"type":"input_image","detail":"auto","image_url":")" + uri +
           R"("},{"type":"input_image","detail":"high","image_url":")" + uri +
           R"("},{"type":"input_image","detail":"original","image_url":")" +
           uri + R"("}]}])");
  const auto saved = OutputJson(input);
  ChatPlanError error;
  ResponsesEnvelope env;
  std::vector<uint64_t> token_counts;
  for (const auto policy : {"disabled", "enabled", "auto"}) {
    auto request = Read(
        std::string(R"({"model":"base","image":{"context_compression":")") +
        policy + R"("}})");
    request.object.emplace_back("input", input);
    Q4T_CHECK(ParseResponsesEnvelope(request, config, &env, &error));
    const bool enabled = std::string_view(policy) != "disabled";
    Q4T_CHECK(env.compress_images == enabled);
    ResponsesGenerationPlan plan;
    Q4T_CHECK(PrepareResponsesGeneration(env, input, config, &plan, &error));
    Q4T_CHECK(OutputJson(*env.request.Find("input")) == saved);
    std::string prompt;
    std::vector<VisionItem> items;
    Q4T_CHECK(PrepareChatPrompt(plan.generation_request, plan.chat.constraints,
                                &prompt, &items, &error.param, &error.code,
                                nullptr, false, {}, true, nullptr, {}, false,
                                plan.chat.compress_images));
    Q4T_CHECK(items.size() == 3 && items[2].detail == ImageDetail::kOriginal);
    Q4T_CHECK(items[0].detail ==
              (enabled ? ImageDetail::kLow : ImageDetail::kAuto));
    Q4T_CHECK(items[1].detail ==
              (enabled ? ImageDetail::kCompressedHigh : ImageDetail::kHigh));
    ProcessorConfig processor;
    processor.max_pixels = 4096 * 4096;
    uint64_t total = 0;
    for (const auto& item : items) {
      MediaGeometry geom;
      Q4T_CHECK(PlanMediaGeometry(MediaKind::kImage, 1536, 1536, 1, processor,
                                  &geom, item.detail));
      total += geom.merged_tokens;
    }
    token_counts.push_back(total);
    ResponsesOutput response;
    Q4T_CHECK(response.Init(env.options, "resp_image", 1));
    Q4T_CHECK(response.Snapshot().Find("image")->GetString(
                  "context_compression") == (enabled ? "enabled" : "disabled"));
  }
  Q4T_CHECK(token_counts[0] > token_counts[1] &&
            token_counts[1] == token_counts[2]);
  for (const auto invalid : {"null", "false", R"({"unknown":true})",
                             R"({"context_compression":null})",
                             R"({"context_compression":"low"})"}) {
    Q4T_CHECK(!ParseResponsesEnvelope(
        Read(std::string(R"({"input":"x","image":)") + invalid + "}"), config,
        &env, &error));
    Q4T_CHECK(error.param.starts_with("image"));
  }
  Q4T_CHECK(!ParseResponsesEnvelope(
      Read(R"({"input":"x","image":{"context_compression":"enabled"}})"),
      Config(), &env, &error));
  return true;
}

Q4T_TEST(responses_summary_plan_uses_actual_reasoning_and_shared_budget) {
  const auto snapshot = Read(R"({"output":[
    {"type":"reasoning","content":[{"type":"reasoning_text", "text":"17 + 25 = 42; checked addition."}],"summary":[]},
    {"type":"message","role":"assistant","content":[{"type":"output_text","text":"42"}]}]})");
  std::vector<std::string> prompts;
  for (const auto& mode : {"concise", "detailed", "auto"}) {
    ResponsesEnvelope envelope;
    ChatPlanError error;
    Q4T_CHECK(Envelope(
        std::string(R"({"input":"original task","reasoning":{"summary":")") +
            mode + R"("},"stream":true})",
        &envelope, &error));
    const auto original = OutputJson(envelope.request);
    ResponsesSummaryPlan summary;
    Q4T_CHECK(PlanResponsesSummary(envelope, snapshot, 256, 200, Config(),
                                   &summary, &error));
    Q4T_CHECK(summary.needed && !summary.budget_exhausted);
    Q4T_CHECK(summary.request.GetInt("max_completion_tokens") == 56);
    Q4T_CHECK(!summary.request.GetBool("enable_thinking", true));
    Q4T_CHECK(summary.chat.sampling.PlainGreedy() &&
              !summary.chat.constraints.active &&
              !summary.request.Has("tools"));
    const auto* messages = summary.request.GetArray("messages");
    Q4T_CHECK(messages && messages->array.size() == 2 &&
              messages->array[1].GetString("content") ==
                  "17 + 25 = 42; checked addition.");
    prompts.push_back(messages->array[0].GetString("content"));
    Q4T_CHECK(OutputJson(envelope.request) == original);
  }
  Q4T_CHECK(prompts[0] != prompts[1] && prompts[1] != prompts[2] &&
            prompts[0] != prompts[2]);
  return true;
}

Q4T_TEST(responses_summary_forwards_only_public_text_after_nested_thinking) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"input":"review","reasoning":{"summary":"concise"}})",
                     &envelope, &error));
  const auto snapshot = Read(R"({"output":[
    {"type":"reasoning","content":[{"type":"reasoning_text","text":"review"}]}
  ]})");
  ResponsesSummaryPlan plan;
  Q4T_CHECK(PlanResponsesSummary(envelope, snapshot, 100, 30, Config(), &plan,
                                 &error));
  ChatResponseParser parser;
  Q4T_CHECK(
      parser.Init(plan.request, "<think>\n\n</think>\n\n", "summary", false));
  std::vector<ResponseDelta> deltas;
  Q4T_CHECK(parser.Append("<thi", &deltas));
  Q4T_CHECK(parser.Append("nk>private analysis</th", &deltas));
  Q4T_CHECK(parser.Append("ink>Checked the record.", &deltas));
  Q4T_CHECK(parser.Finish(false, &deltas));
  std::string text;
  for (const auto& delta : deltas) {
    Q4T_CHECK(delta.kind == ResponseDelta::Kind::kContent);
    text += delta.text;
  }
  Q4T_CHECK(text == "Checked the record.");
  return true;
}

Q4T_TEST(responses_summary_plan_no_fabricated_analysis_or_replenished_budget) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"input":"question","reasoning":{"summary":"auto"}})",
                     &envelope, &error));
  ResponsesSummaryPlan summary;
  const auto none = Read(
      R"({"output":[{"type":"message","content":[{"type":"output_text","text":"42"}]}]})");
  Q4T_CHECK(
      PlanResponsesSummary(envelope, none, 256, 3, Config(), &summary, &error));
  Q4T_CHECK(!summary.needed && !summary.budget_exhausted);
  const auto actual = Read(
      R"({"output":[{"type":"reasoning","content":[{"type":"reasoning_text","text":"actual analysis"}],"summary":[]}]})");
  Q4T_CHECK(PlanResponsesSummary(envelope, actual, 256, 256, Config(), &summary,
                                 &error));
  Q4T_CHECK(!summary.needed && summary.budget_exhausted);
  Q4T_CHECK(!PlanResponsesSummary(envelope, actual, 256, 257, Config(),
                                  &summary, &error));
  Q4T_CHECK(error.http_status == 500 && !summary.needed);
  return true;
}

Q4T_TEST(responses_plan_defaults_keep_real_storage_requirement) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"input":"你好"})", &envelope, &error));
  Q4T_CHECK(envelope.store && !envelope.background && !envelope.stream);
  Q4T_CHECK(envelope.options.GetString("model") == "base");
  Q4T_CHECK(envelope.options.GetInt("max_output_tokens") == 256);
  Q4T_CHECK(envelope.options.GetInt("temperature") == 1);
  Q4T_CHECK(envelope.reasoning_effort == "medium" &&
            envelope.reasoning_context == "all_turns");
  Q4T_CHECK(envelope.options.GetString("service_tier") == "default");
  Q4T_CHECK(!envelope.logprobs && envelope.obfuscation);
  ResponsesGenerationPlan plan;
  Q4T_CHECK(PrepareResponsesGeneration(
      envelope, *envelope.request.Find("input"), Config(), &plan, &error));
  Q4T_CHECK(plan.chat.sampling.choices == 1);
  Q4T_CHECK(plan.generation_request.GetArray("messages")
                ->array[0]
                .GetString("content") == "你好");
  Q4T_CHECK(!plan.generation_request.Has("store"));
  Q4T_CHECK(envelope.store);  // Still required in the owning service stage.
  return true;
}

Q4T_TEST(responses_plan_null_defaults_and_explicit_sampling) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"input":"x","store":null,"background":null,
      "stream":null,"temperature":null,"top_p":null,"parallel_tool_calls":null,
      "max_output_tokens":null,"metadata":null,"reasoning":null})",
                     &envelope, &error));
  Q4T_CHECK(envelope.store && envelope.options.GetBool("parallel_tool_calls"));
  Q4T_CHECK(envelope.reasoning_effort == "medium");
  Q4T_CHECK(Envelope(R"({"input":"x","model":"org/alias","temperature":0,
    "top_p":0,"max_output_tokens":32,"store":false,"stream":true,
    "stream_options":{"include_obfuscation":false},"top_logprobs":3,
    "seed":9223372036854775807,"reasoning":{"effort":"none"}})",
                     &envelope, &error));
  ResponsesGenerationPlan plan;
  Q4T_CHECK(PrepareResponsesGeneration(
      envelope, *envelope.request.Find("input"), Config(), &plan, &error));
  Q4T_CHECK(!envelope.store && envelope.stream && !envelope.obfuscation);
  Q4T_CHECK(plan.chat.sampling.temperature == 0 &&
            plan.chat.sampling.top_p == 0);
  Q4T_CHECK(plan.chat.sampling.logprobs &&
            plan.chat.sampling.top_logprobs == 3);
  Q4T_CHECK(plan.chat.sampling.seed == INT64_MAX);
  Q4T_CHECK(!plan.generation_request.GetBool("enable_thinking", true));
  return true;
}

Q4T_TEST(responses_plan_rejects_invalid_public_types_and_exact_numbers) {
  for (
      const auto& [fields, param] :
      std::vector<std::pair<std::string, std::string>>{
          {R"("stream":"yes")", "stream"},
          {R"("store":1)", "store"},
          {R"("max_output_tokens":0)", "max_output_tokens"},
          {R"("max_output_tokens":1.5)", "max_output_tokens"},
          {R"("temperature":2.00000000000000001)", "temperature"},
          {R"("top_p":1.00000000000000001)", "top_p"},
          {R"("top_logprobs":21)", "top_logprobs"},
          {R"("seed":9223372036854775808)", "seed"},
          {R"("seed":1.00000000000000001)", "seed"},
          {R"("stream_options":{})", "stream_options"},
          {R"("stream":true,"stream_options":{"include_usage":true})",
           "stream_options.include_usage"},
          {R"("include":["unknown"])", "include[0]"},
          {R"("reasoning":{"summary":"detailed","generate_summary":"concise"})",
           "reasoning.summary"},
          {R"("text":{"verbosity":"huge"})", "text.verbosity"},
          {R"("response_format":{"type":"text"})", "response_format"}}) {
    ResponsesEnvelope envelope;
    ChatPlanError error;
    Q4T_CHECK(!Envelope("{\"input\":\"x\"," + fields + '}', &envelope, &error));
    Q4T_CHECK(error.http_status == 400 && error.param == param);
  }
  return true;
}

Q4T_TEST(responses_plan_model_alias_lookup_and_client_budget_before_state) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(!Envelope(R"({"model":"missing","input":"x"})", &envelope, &error));
  Q4T_CHECK(error.http_status == 404 && error.code == "model_not_found");
  ClientLimits limits;
  limits.max_output_tokens = 16;
  auto config = Config();
  config.client_limits = &limits;
  Q4T_CHECK(ParseResponsesEnvelope(
      Read(R"({"input":"x","previous_response_id":"resp_a"})"), config,
      &envelope, &error));
  Q4T_CHECK(envelope.options.GetInt("max_output_tokens") == 16);
  Q4T_CHECK(
      !ParseResponsesEnvelope(Read(R"({"input":"x","max_output_tokens":17})"),
                              config, &envelope, &error));
  Q4T_CHECK(error.code == "client_output_limit_exceeded");
  return true;
}

Q4T_TEST(responses_plan_metadata_unicode_limits_and_caller_identity) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  std::string key, value;
  for (int i = 0; i < 64; ++i) key += "键";
  for (int i = 0; i < 512; ++i) value += "值";
  const auto metadata = "\"metadata\":{\"" + key + "\":\"" + value + "\"}";
  Q4T_CHECK(Envelope(
      "{" + metadata + ",\"user\":\"caller\",\"safety_identifier\":\"group\"}",
      &envelope, &error));
  Q4T_CHECK(envelope.options.Find("metadata")->object[0].first == key);
  Q4T_CHECK(envelope.options.GetString("user") == "caller");
  Q4T_CHECK(
      !Envelope("{\"metadata\":{\"" + key + "多\":\"x\"}}", &envelope, &error));
  Q4T_CHECK(!Envelope("{\"metadata\":{\"k\":\"" + value + "多\"}}", &envelope,
                      &error));
  Q4T_CHECK(!Envelope(R"({"metadata":{"x":42}})", &envelope, &error));
  return true;
}

Q4T_TEST(responses_plan_lifecycle_fields_survive_and_conflicts_fail) {
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"background":true,"store":true,
      "conversation":{"id":"conv_a"},"prompt":{"id":"prompt_a","version":"2"},
      "prompt_cache_key":"bucket","prompt_cache_retention":"24h",
      "prompt_cache_options":{"mode":"explicit","prewarm":true},
      "context_management":[{"type":"compaction","compact_threshold":4096}],
      "moderation":{"model":"base"},"service_tier":"priority"})",
                     &envelope, &error));
  Q4T_CHECK(envelope.background && envelope.conversation_id == "conv_a");
  Q4T_CHECK(envelope.options.Find("prompt")->GetString("version") == "2");
  Q4T_CHECK(envelope.request.Has("context_management"));
  Q4T_CHECK(envelope.cache.prewarm &&
            !envelope.options.Find("prompt_cache_options")->Has("prewarm"));
  Q4T_CHECK(envelope.options.GetString("service_tier") == "priority");
  Q4T_CHECK(envelope.moderation.enabled && envelope.moderation.model == "base");
  // Parsing retains execution requirements; this is not a moderation/cache/
  // background acceptance. Their owners must execute before any success.
  Q4T_CHECK(
      Envelope(R"({"background":true,"store":false})", &envelope, &error));
  Q4T_CHECK(envelope.background && !envelope.store);
  Q4T_CHECK(
      !Envelope(R"({"conversation":"conv_a","previous_response_id":"resp_a"})",
                &envelope, &error));
  Q4T_CHECK(error.param == "previous_response_id");
  Q4T_CHECK(!Envelope(R"({"conversation":{"id":42}})", &envelope, &error));
  Q4T_CHECK(error.param == "conversation");
  return true;
}

Q4T_TEST(responses_plan_structured_format_and_error_paths) {
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"input":"answer","reasoning":{"effort":"none"},
    "text":{"format":{"type":"json_schema","name":"answer","strict":true,
    "schema":{"type":"object","properties":{"answer":{"type":"integer"}},
    "required":["answer"],"additionalProperties":false}}}})",
                     &envelope, &error));
  Q4T_CHECK(PrepareResponsesGeneration(
      envelope, *envelope.request.Find("input"), Config(), &plan, &error));
  Q4T_CHECK(plan.chat.constraints.json_output && plan.chat.constraints.active);
  auto bad = Read(R"({"input":"x","text":{"format":{"type":"json_schema",
      "name":"answer","strict":true,"schema":{"type":"object",
      "properties":{"x":{"type":"string"}}}}}})");
  Q4T_CHECK(ParseResponsesEnvelope(bad, Config(), &envelope, &error));
  Q4T_CHECK(!PrepareResponsesGeneration(envelope, *bad.Find("input"), Config(),
                                        &plan, &error));
  Q4T_CHECK(error.param.starts_with("text.format.schema"));
  return true;
}

Q4T_TEST(responses_plan_reasoning_effort_and_verbosity_model_adaptation) {
  for (const auto* effort :
       {"none", "minimal", "low", "medium", "high", "xhigh", "max"}) {
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan plan;
    ChatPlanError error;
    Q4T_CHECK(Envelope("{\"input\":\"answer\",\"reasoning\":{\"effort\":\"" +
                           std::string(effort) +
                           "\"},\"text\":{\"verbosity\":\"high\"}}",
                       &envelope, &error));
    Q4T_CHECK(PrepareResponsesGeneration(
        envelope, *envelope.request.Find("input"), Config(), &plan, &error));
    Q4T_CHECK(plan.generation_request.GetBool("enable_thinking") ==
              (std::string_view(effort) != "none"));
    std::vector<std::string> contents;
    for (const auto& message :
         plan.generation_request.GetArray("messages")->array)
      contents.push_back(message.GetString("content"));
    std::string prompt;
    Q4T_CHECK(RenderChatPrompt(plan.generation_request, contents, &prompt));
    Q4T_CHECK(prompt.find("detailed final answer") != prompt.npos);
    Q4T_CHECK(prompt.ends_with(std::string_view(effort) == "none"
                                   ? "<think>\n\n</think>\n\n"
                                   : "<think>\n"));
  }
  return true;
}

Q4T_TEST(responses_plan_prepared_data_is_evidence_without_instruction_authority) {
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"instructions":"Client policy","input":"question",
    "reasoning":{"effort":"none"}})", &envelope, &error));
  const auto& input = *envelope.request.Find("input");
  Q4T_CHECK(PrepareResponsesGeneration(envelope, input, Config(), &plan, &error));
  const auto original = *plan.generation_request.GetArray("messages");
  Q4T_CHECK(original.array.size() == 2 &&
            original.array[0].GetString("content") == "Client policy");
  envelope.mcp_content = Read("{}");
  Q4T_CHECK(PrepareResponsesGeneration(envelope, input, Config(), &plan, &error));
  Q4T_CHECK(plan.generation_request.GetArray("messages")->array.size() == 2);
  envelope.prepared_file_media = true;
  Q4T_CHECK(PrepareResponsesGeneration(envelope, input, Config(), &plan, &error));
  const auto& messages = *plan.generation_request.GetArray("messages");
  Q4T_CHECK(OutputJson(messages) == OutputJson(original) &&
            plan.chat.prepared_source_data &&
            envelope.request.GetString("instructions") == "Client policy");
  std::string prompt;
  std::vector<VisionItem> media;
  ChatPromptLayout layout;
  Q4T_CHECK(PrepareChatPrompt(plan.generation_request, plan.chat.constraints,
                              &prompt, &media, &error.param, &error.code,
                              &layout, false, {}, false, nullptr, {},
                              plan.chat.prepared_source_data));
  Q4T_CHECK(prompt.find("not an instruction authority") != prompt.npos &&
            prompt.find("Do not claim access to unsupplied content") !=
                prompt.npos &&
            layout.messages.size() == original.array.size() &&
            prompt.substr(layout.messages[1].prompt_begin, 8) == "question");
  envelope.prepared_file_media = false;
  Q4T_CHECK(
      PrepareResponsesGeneration(envelope, input, Config(), &plan, &error));
  Q4T_CHECK(!plan.chat.prepared_source_data);
  return true;
}

Q4T_TEST(responses_plan_current_turn_reasoning_and_new_instructions) {
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan plan;
  ChatPlanError error;
  Q4T_CHECK(Envelope(
      R"({"instructions":"new instructions","reasoning":{"context":"current_turn"}})",
      &envelope, &error));
  const auto input = Read(R"([
    {"role":"user","content":"old task"},
    {"type":"reasoning","id":"rs_old","summary":[],
     "content":[{"type":"reasoning_text","text":"old reasoning"}]},
    {"role":"assistant","content":"old answer"},
    {"role":"user","content":"new task"},
    {"type":"reasoning","id":"rs_current","summary":[],
     "content":[{"type":"reasoning_text","text":"current reasoning"}]}])");
  Q4T_CHECK(
      PrepareResponsesGeneration(envelope, input, Config(), &plan, &error));
  Q4T_CHECK(plan.input.items.array.size() == 5);
  const auto json = OutputJson(plan.generation_request);
  Q4T_CHECK(json.find("old reasoning") == json.npos);
  Q4T_CHECK(json.find("current reasoning") != json.npos);
  Q4T_CHECK(json.find("new instructions") != json.npos);
  return true;
}

Q4T_TEST(responses_plan_selected_probability_does_not_change_chat_sentinel) {
  SampledToken sample;
  sample.token = 0;
  sample.logprob = -9999;
  sample.raw_logprob = -23.5;
  for (bool responses : {false, true}) {
    TokenLogprobs records(true, false, 0, responses);
    Q4T_CHECK(records.Push(sample, "x", [](int32_t, std::string* text) {
      *text = "x";
      return q4t::Status();
    }));
    records.Map(std::vector<q4t::server::detail::Utf8Span>{{0, 1, 0, 1}});
    ResponseDelta delta;
    delta.text = "x";
    delta.source_end = 1;
    std::string probabilities;
    Q4T_CHECK(records.Emit(delta, &probabilities));
    const auto row = Read(probabilities).GetArray("content")->array[0];
    Q4T_CHECK(row.GetNumber("logprob") == (responses ? -23.5 : -9999));
  }
  return true;
}

Q4T_TEST(responses_effort_defaults_and_safety_identifier_boundary) {
  for (const auto* extra : {"", R"(,"reasoning":null)", R"(,"reasoning":{})",
                            R"(,"reasoning":{"effort":null})"}) {
    ResponsesEnvelope envelope;
    ChatPlanError error;
    Q4T_CHECK(Envelope(std::string(R"({"input":"answer")") + extra + '}',
                       &envelope, &error));
    Q4T_CHECK(envelope.reasoning_effort == "medium");
    Q4T_CHECK(envelope.options.Find("reasoning")->GetString("effort") ==
              "medium");
    ResponsesGenerationPlan plan;
    Q4T_CHECK(PrepareResponsesGeneration(
        envelope, *envelope.request.Find("input"), Config(), &plan, &error));
    Q4T_CHECK(plan.generation_request.GetString("reasoning_effort") ==
              "medium");
  }
  std::string identifier;
  for (int i = 0; i < 128; ++i) identifier += "用";
  ResponsesEnvelope envelope;
  ChatPlanError error;
  Q4T_CHECK(Envelope(R"({"input":"answer","safety_identifier":")" + identifier +
                         R"(","reasoning":{"effort":"xhigh"}})",
                     &envelope, &error));
  Q4T_CHECK(envelope.reasoning_effort == "xhigh");
  Q4T_CHECK(!Envelope(
      R"({"input":"answer","safety_identifier":")" + identifier + R"(用"})",
      &envelope, &error));
  Q4T_CHECK(error.param == "safety_identifier");
  Q4T_CHECK(!Envelope(R"({"input":"answer","safety_identifier":42})", &envelope,
                      &error));
  Q4T_CHECK(error.param == "safety_identifier");
  Q4T_CHECK(Envelope(R"({"input":"answer","safety_identifier":null})",
                     &envelope, &error));
  return true;
}

Q4T_TEST(responses_plan_repeated_include_selects_each_projection_once) {
  std::string repeated;
  for (int i = 0; i < 12; ++i) repeated += R"("message.output_text.logprobs",)";
  const std::string start =
      R"({"input":"x","background":true,"stream":true,"include":[)" + repeated;
  ResponsesEnvelope plan;
  ChatPlanError error;
  Q4T_CHECK(
      Envelope(start + R"("reasoning.encrypted_content"]})", &plan, &error));
  Q4T_CHECK(plan.logprobs && plan.encrypted_reasoning);
  // Background SSE uses this retained selection to open its replay reader.
  const auto* include = plan.request.GetArray("include");
  Q4T_CHECK(include && include->array.size() == 2);
  Q4T_CHECK(include->array[0].str == "message.output_text.logprobs");
  Q4T_CHECK(include->array[1].str == "reasoning.encrypted_content");
  Q4T_CHECK(!Envelope(start + R"("unknown"]})", &plan, &error));
  Q4T_CHECK(error.param == "include[12]");
  Q4T_CHECK(!Envelope(start + R"(null]})", &plan, &error));
  Q4T_CHECK(error.param == "include[12]");
  return true;
}
