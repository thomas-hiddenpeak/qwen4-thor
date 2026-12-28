#include "agent_session_tool.h"
#include "agent_automation_tool.h"
#include "q4t/server/responses_python.h"
#include "q4t/server/responses_plan.h"

#include <algorithm>
#include <charconv>
#include <chrono>
#include <cmath>
#include <format>
#include <limits>
#include <string_view>
#include <unordered_map>
#include <unordered_set>

#include "q4t/server/http_response.h"
#include "q4t/server/generation_style.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/model_catalog.h"
#include "q4t/server/responses_agent_tree.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_file_search.h"
#include "q4t/server/responses_web_search.h"
#include "q4t/server/responses_mcp_binding.h"
#include "q4t/server/responses_tool_search.h"
#include "q4t/server/responses_program.h"
#include "responses_json.h"

namespace q4t::server {
namespace {
using namespace responses_detail;
constexpr std::string_view kAgentUtcPrefix = "Current UTC time: ";
Status Invalid(ChatPlanError* error, std::string path, std::string message) {
  *error = {"invalid_request", std::move(path)};
  return Status::Fail(std::move(message));
}
size_t Characters(std::string_view value) {
  return std::count_if(value.begin(), value.end(), [](unsigned char byte) {
    return (byte & 0xc0) != 0x80;
  });
}
bool OneOf(std::string_view value,
           std::initializer_list<std::string_view> choices) {
  return std::find(choices.begin(), choices.end(), value) != choices.end();
}
Status StringOption(const Json& object, const char* key, Json* options,
                    std::string_view parent, ChatPlanError* error,
                    size_t maximum = 4096) {
  const auto* value = object.Find(key);
  if (!value || value->IsNull()) return {};
  if (!value->IsString() || Characters(value->str) > maximum)
    return Invalid(error, InputParamPath(parent, key), "invalid string option");
  Set(options, key, *value);
  return {};
}
Status ChoiceOption(const Json& object, const char* key,
                    std::initializer_list<std::string_view> choices,
                    std::string* value, std::string_view parent,
                    ChatPlanError* error) {
  const auto* field = object.Find(key);
  if (!field || field->IsNull()) return {};
  if (!field->IsString() || !OneOf(field->str, choices))
    return Invalid(error, InputParamPath(parent, key), "invalid option value");
  *value = field->str;
  return {};
}
Status IntegerOption(const Json& request, const char* key, int64_t low,
                     int64_t high, Json* options, ChatPlanError* error) {
  const auto* value = request.Find(key);
  if (!value || value->IsNull()) return {};
  if (!IsInputInteger(*value) || value->number < low || value->number > high)
    return Invalid(error, key, "integer option is outside the accepted range");
  Set(options, key, *value);
  return {};
}
Status Metadata(const Json& request, Json* options, ChatPlanError* error) {
  Set(options, "metadata", Object());
  const auto* value = request.Find("metadata");
  if (!value || value->IsNull()) return {};
  if (!value->IsObject() || value->object.size() > 16)
    return Invalid(error, "metadata",
                   "metadata must contain at most 16 entries");
  for (const auto& [key, entry] : value->object)
    if (Characters(key) > 64 || !entry.IsString() ||
        Characters(entry.str) > 512)
      return Invalid(error, InputParamPath("metadata", key),
                     "metadata keys/values require at most 64/512 characters");
  Set(options, "metadata", *value);
  return {};
}

Status BackgroundOptions(const Json& request, ResponsesEnvelope* result,
                         ChatPlanError* error) {
  const auto* options = request.Find("background_options");
  if (!options) return {};
  auto checked = InputFields(*options, {"completion_window", "continuation_id"},
                             &error->param, "background_options");
  if (!checked) return checked;
  if (const auto* id = options->Find("continuation_id"); id && !id->IsString())
    return Invalid(error, "background_options.continuation_id",
                   "expected an opaque string");
  const auto* window = options->Find("completion_window");
  if (!window) return {};
  if (!window->IsString() || !OneOf(window->str, {"soonest", "2h", "8h"}))
    return Invalid(error, "background_options.completion_window",
                   "expected soonest, 2h or 8h");
  if (window->str == "soonest") return {};
  if (!result->background || result->stream ||
      result->options.GetString("service_tier") != "default")
    return Invalid(error, "background_options.completion_window",
                   "2h and 8h require standard, non-streaming background work");
  result->background_window = std::chrono::hours(window->str == "2h" ? 2 : 8);
  return {};
}

Status Reasoning(const Json& request, ResponsesEnvelope* result,
                 ChatPlanError* error) {
  if (const auto* object = request.Find("reasoning");
      object && !object->IsNull()) {
    auto status = InputFields(
        *object, {"effort", "summary", "generate_summary", "context", "mode"},
        &error->param, "reasoning");
    if (!status) return status;
    status = ChoiceOption(
        *object, "effort",
        {"none", "minimal", "low", "medium", "high", "xhigh", "max"},
        &result->reasoning_effort, "reasoning", error);
    if (status)
      status = ChoiceOption(*object, "context",
                            {"auto", "current_turn", "all_turns"},
                            &result->reasoning_context, "reasoning", error);
    if (status)
      status = ChoiceOption(*object, "summary", {"auto", "concise", "detailed"},
                            &result->summary, "reasoning", error);
    std::string legacy;
    if (status)
      status = ChoiceOption(*object, "generate_summary",
                            {"auto", "concise", "detailed"}, &legacy,
                            "reasoning", error);
    if (!status) return status;
    if (!legacy.empty() && !result->summary.empty() &&
        legacy != result->summary)
      return Invalid(error, "reasoning.summary", "conflicting summary options");
    if (result->summary.empty()) result->summary = legacy;
    if (const auto* mode = object->Find("mode")) {
      if (!mode->IsString() || !OneOf(mode->str, {"standard", "pro"}))
        return Invalid(error, "reasoning.mode", "invalid reasoning mode");
      result->reasoning_mode = mode->str;
    }
  }
  // This is Qwen's effective history policy; auto is not an opaque promise.
  if (result->reasoning_context == "auto")
    result->reasoning_context = "all_turns";
  Set(&result->options, "reasoning",
      Object({{"effort", String(result->reasoning_effort)},
              {"context", String(result->reasoning_context)},
              {"mode", String(result->reasoning_mode)},
              {"summary",
               result->summary.empty() ? Json() : String(result->summary)}}));
  return {};
}

// The native model normally preserves a single image's detail. For multiple
// images in the same request, auto shares the visual context budget.
bool MultipleImages(const Json& request) {
  const auto* input = request.GetArray("input");
  if (!input) return false;
  size_t images = 0;
  for (const auto& item : input->array) {
    const auto* parts = item.GetArray("content");
    if (!parts || item.GetString("role") != "user") continue;
    for (const auto& part : parts->array) {
      if (part.GetString("type") == "input_image" && ++images > 1) return true;
    }
  }
  return false;
}

Status ImageOptions(const Json& request, bool media, ResponsesEnvelope* result,
                    ChatPlanError* error) {
  std::string policy = "auto";
  if (const auto* image = request.Find("image")) {
    auto status =
        InputFields(*image, {"context_compression"}, &error->param, "image");
    if (!status) return status;
    if (const auto* field = image->Find("context_compression")) {
      if (!field->IsString() ||
          !OneOf(field->str, {"auto", "enabled", "disabled"}))
        return Invalid(error, "image.context_compression",
                       "invalid image context policy");
      policy = field->str;
    }
  }
  if (policy == "enabled" && !media)
    return Invalid(error, "image.context_compression",
                   "image compression requires a vision-enabled deployment");
  result->compress_images =
      media &&
      (policy == "enabled" || (policy == "auto" && MultipleImages(request)));
  if (request.Has("image") || result->compress_images)
    Set(&result->options, "image",
        Object({{"context_compression",
                 String(result->compress_images ? "enabled" : "disabled")}}));
  return {};
}

Status TextOptions(const Json& request, ResponsesEnvelope* result,
                   ChatPlanError* error) {
  auto format = Object({{"type", String("text")}});
  if (const auto* object = request.Find("text")) {
    auto status =
        InputFields(*object, {"format", "verbosity"}, &error->param, "text");
    if (!status) return status;
    status = ChoiceOption(*object, "verbosity", {"low", "medium", "high"},
                          &result->verbosity, "text", error);
    if (!status) return status;
    if (const auto* value = object->Find("format")) {
      const auto type = value->GetString("type");
      status =
          type == "json_schema"
              ? InputFields(*value,
                            {"type", "name", "schema", "description", "strict"},
                            &error->param, "text.format")
              : InputFields(*value, {"type"}, &error->param, "text.format");
      if (!status) return status;
      if (!OneOf(type, {"text", "json_object", "json_schema"}))
        return Invalid(error, "text.format.type", "invalid response format");
      if (type == "json_schema") {
        if (!ValidInputName(value->GetString("name")))
          return Invalid(error, "text.format.name", "invalid schema name");
        const auto* schema = value->Find("schema");
        if (!schema || !schema->IsObject())
          return Invalid(error, "text.format.schema",
                         "schema must be an object");
        if (const auto* strict = value->Find("strict");
            strict && !strict->IsNull() && !strict->IsBool())
          return Invalid(error, "text.format.strict",
                         "strict must be boolean or null");
        if (const auto* description = value->Find("description");
            description && !description->IsString())
          return Invalid(error, "text.format.description",
                         "description must be text");
      }
      format = *value;
    }
  }
  Set(&result->options, "text",
      Object({{"format", std::move(format)},
              {"verbosity", String(result->verbosity)}}));
  return {};
}

Status StateOptions(const Json& request, ResponsesEnvelope* result,
                    ChatPlanError* error) {
  auto safety = ValidateSafetyIdentifier(request, &error->param);
  if (!safety) return safety;
  for (const auto* key : {"previous_response_id", "prompt_cache_key",
                          "safety_identifier", "user"}) {
    auto status = StringOption(request, key, &result->options, "", error);
    if (!status) return status;
  }
  result->previous_response_id =
      result->options.GetString("previous_response_id");
  if (Nonnull(request, "previous_response_id") &&
      result->previous_response_id.empty())
    return Invalid(error, "previous_response_id", "empty response reference");
  if (const auto* conversation = request.Find("conversation");
      conversation && !conversation->IsNull()) {
    if (conversation->IsString()) {
      result->conversation_id = conversation->str;
    } else {
      auto status =
          InputFields(*conversation, {"id"}, &error->param, "conversation");
      if (!status) return status;
      result->conversation_id = conversation->GetString("id");
    }
    if (result->conversation_id.empty() || result->conversation_id.size() > 256)
      return Invalid(error, "conversation", "invalid conversation reference");
    Set(&result->options, "conversation",
        Object({{"id", String(result->conversation_id)}}));
  }
  if (!result->previous_response_id.empty() && !result->conversation_id.empty())
    return Invalid(error, "previous_response_id",
                   "conversation and previous_response_id are exclusive");
  if (const auto* prompt = request.Find("prompt");
      prompt && !prompt->IsNull()) {
    auto status = InputFields(*prompt, {"id", "version", "variables"},
                              &error->param, "prompt");
    if (!status) return status;
    if (prompt->GetString("id").empty())
      return Invalid(error, "prompt.id", "prompt requires an identifier");
    if (Nonnull(*prompt, "version") && !prompt->Find("version")->IsString())
      return Invalid(error, "prompt.version", "prompt version must be text");
    if (Nonnull(*prompt, "variables") && !prompt->Find("variables")->IsObject())
      return Invalid(error, "prompt.variables",
                     "prompt variables must be an object");
    Set(&result->options, "prompt", *prompt);
  }
  if (const auto* context = request.Find("context_management");
      context && !context->IsNull()) {
    if (!context->IsArray() || context->array.size() > 1)
      return Invalid(error, "context_management",
                     "expected at most one compaction policy");
    for (const auto& policy : context->array) {
      auto status = InputFields(policy, {"type", "compact_threshold"},
                                &error->param, "context_management[0]");
      if (!status) return status;
      if (policy.GetString("type") != "compaction")
        return Invalid(error, "context_management[0].type",
                       "invalid context policy");
      const auto* threshold = policy.Find("compact_threshold");
      if (threshold && !threshold->IsNull() &&
          (!IsInputInteger(*threshold) || threshold->number < 1 ||
           threshold->number > INT32_MAX))
        return Invalid(error, "context_management[0].compact_threshold",
                       "invalid token threshold");
    }
  }
  return {};
}
}  // namespace

Status NormalizeResponsesCompactRequest(const io::Json& request,
                                        const ChatPlanConfig& config,
                                        io::Json* normalized,
                                        ChatPlanError* error) {
  *error = {};
  auto status = InputFields(
      request,
      {"model", "input", "image", "instructions", "previous_response_id",
       "prompt_cache_key", "prompt_cache_options", "prompt_cache_retention",
       "service_tier"},
      &error->param, "");
  if (!status) return status;
  if (!request.Has("model"))
    return Invalid(error, "model", "compact requires a model field");
  auto result = request;
  if (request.Find("model")->IsNull())
    Set(&result, "model", String(config.model));
  // Compact permits null for fields that create requires to be non-null.
  // Resolve that endpoint's defaults before using the shared create planner.
  std::erase_if(result.object, [](const auto& field) {
    return field.second.IsNull() &&
           (field.first == "input" || field.first == "prompt_cache_options");
  });
  Set(&result, "store", Boolean(false));
  Set(&result, "reasoning", Object({{"effort", String("none")}}));
  Set(&result, "temperature", Number(0));
  *normalized = std::move(result);
  return {};
}

Status ParseResponsesEnvelope(const io::Json& request,
                              const ChatPlanConfig& config,
                              ResponsesEnvelope* envelope,
                              ChatPlanError* error) {
  *envelope = {};
  *error = {};
  auto status = InputFields(request,
                            {"access_programs",
                             "background",
                             "background_options",
                             "context_management",
                             "conversation",
                             "include",
                             "image",
                             "input",
                             "instructions",
                             "max_output_tokens",
                             "max_tool_calls",
                             "metadata",
                             "model",
                             "moderation",
                             "multi_agent",
                             "parallel_tool_calls",
                             "personality",
                             "previous_response_id",
                             "prompt",
                             "q4t_audio",
                             "prompt_cache_key",
                             "prompt_cache_options",
                             "prompt_cache_retention",
                             "reasoning",
                             "safety_identifier",
                             "service_tier",
                             "store",
                             "stream",
                             "stream_options",
                             "temperature",
                             "text",
                             "tool_choice",
                             "tools",
                             "top_logprobs",
                             "top_p",
                             "truncation",
                             "user",
                             "request_id",
                             "cancel_token",
                             "request_timeout_ms",
                             "seed"},
                            &error->param, "");
  if (!status) return status;
  // Omission and explicit null have different contracts in Responses create.
  // Count/compact normalize their own nullable defaults before reaching here.
  for (const auto* key :
       {"access_programs", "input", "model", "prompt_cache_options", "text",
        "tool_choice", "tools"})
    if (const auto* value = request.Find(key); value && value->IsNull())
      return Invalid(error, key, "field must not be null");
  if (const auto* input = request.Find("input");
      input && !input->IsString() && !input->IsArray())
    return Invalid(error, "input", "input requires text or an item array");
  ResponsesEnvelope result;
  result.request = request;
  if (const auto* audio = request.Find("q4t_audio")) {
    // The SDK defines audio events but has no named create parameter. Parse
    // the explicit native opt-in with the same voice contract as Speech.
    auto modes = Array();
    modes.array.push_back(String("text"));
    modes.array.push_back(String("audio"));
    status = ParseChatAudioOptions(
        Object({{"modalities", std::move(modes)}, {"audio", *audio}}),
        &result.audio, error);
    if (!status) {
      error->param = "q4t_" + error->param;
      return status;
    }
    if (result.audio.speech.format != SpeechFormat::kPcm)
      return Invalid(error, "q4t_audio.format", "Expected pcm16 output");
    if (!config.native_tts_enabled) {
      *error = {"audio_output_backend_unavailable", "q4t_audio", 503};
      return Status::Fail("Native speech output is unavailable");
    }
  }
  result.options = Object({{"instructions", {}},
                           {"previous_response_id", {}},
                           {"max_tool_calls", {}},
                           {"access_programs", {}},
                           {"top_logprobs", Number(0)}});
  if (const auto* agents = request.Find("multi_agent")) {
    if (!config.responses_multi_agent)
      return Invalid(error, "multi_agent", "Named multi-agent beta required");
    if (!agents->IsNull()) {
      status = ValidateMultiAgentShape(*agents, MultiAgentShape::kConfiguration,
                                       error, "multi_agent");
      if (!status) return status;
      const auto* slots = agents->Find("max_concurrent_subagents");
      if (slots && (!IsInputInteger(*slots) || slots->number < 0))
        return Invalid(error, "multi_agent.max_concurrent_subagents",
                       "Expected a nonnegative integer");
    }
    Set(&result.options, "multi_agent", *agents);
  }
  std::string model = config.model;
  if (const auto* value = request.Find("model")) {
    if (!value->IsString() || !ValidModelIdentifier(value->str))
      return Invalid(error, "model", "invalid served model identifier");
    model = value->str;
  }
  if (!IsServedModel(model, config.model, config.model_aliases)) {
    *error = {"model_not_found", "model", 404};
    return Status::Fail("model is not registered by this server");
  }
  Set(&result.options, "model", String(model));
  for (const auto& [key, fallback] : {std::pair{"store", true},
                                      {"background", false},
                                      {"stream", false},
                                      {"parallel_tool_calls", true}}) {
    const auto* value = request.Find(key);
    if (value && !value->IsNull() && !value->IsBool())
      return Invalid(error, key, "expected boolean or null");
    Set(&result.options, key,
        Boolean(value && value->IsBool() ? value->boolean : fallback));
  }
  result.stream = result.options.GetBool("stream");
  result.store = result.options.GetBool("store");
  result.background = result.options.GetBool("background");
  status = StringOption(request, "instructions", &result.options, "", error,
                        16 * 1024 * 1024);
  if (status) status = Metadata(request, &result.options, error);
  if (!status) return status;
  for (const auto* key : {"temperature", "top_p"}) {
    const auto* value = request.Find(key);
    const bool temperature = std::string_view(key) == "temperature";
    if (value && !value->IsNull() &&
        (!value->IsNumber() || !std::isfinite(value->number) ||
         value->number < 0 || value->number > (temperature ? 2 : 1)))
      return Invalid(error, key, "invalid sampling option");
    Set(&result.options, key, value && value->IsNumber() ? *value : Number(1));
  }
  const auto default_output = std::min<int64_t>(
      INT32_MAX,
      int64_t(config.default_max_tokens) +
          (result.audio.enabled ? std::max(0, config.native_tts_output_tokens)
                                : 0));
  Set(&result.options, "max_output_tokens",
      Number(config.client_limits
                 ? std::min<int64_t>(default_output,
                                     config.client_limits->max_output_tokens)
                 : default_output));
  status = IntegerOption(request, "max_output_tokens", 1, INT32_MAX,
                         &result.options, error);
  if (status)
    status = IntegerOption(request, "max_tool_calls", 1, INT32_MAX,
                           &result.options, error);
  if (status)
    status =
        IntegerOption(request, "top_logprobs", 0, 20, &result.options, error);
  if (status) status = StateOptions(request, &result, error);
  if (status)
    status = ParsePromptCacheOptions(request, &result.cache, &error->param);
  if (status) status = Reasoning(request, &result, error);
  if (status)
    status = ParseModerationOptions(request, config, &result.moderation, error);
  if (status) status = TextOptions(request, &result, error);
  if (!status) return status;
  if (const auto* value = request.Find("personality")) {
    if (!value->IsString() || value->str.empty() || value->str.size() > 64)
      return Invalid(error, "personality", "expected model style preset");
    if (!OneOf(value->str, {"friendly", "pragmatic"}))
      return Invalid(error, "personality",
                     "served model presets are friendly and pragmatic");
    result.personality = value->str;
    Set(&result.options, "personality", *value);
  }
  if (config.client_limits && result.options.GetInt("max_output_tokens") >
                                  config.client_limits->max_output_tokens) {
    *error = {"client_output_limit_exceeded", "max_output_tokens", 400};
    return Status::Fail("requested output exceeds client token limit");
  }
  std::string truncation = "disabled", tier = "default";
  status = ChoiceOption(request, "truncation", {"auto", "disabled"},
                        &truncation, "", error);
  if (status) {
    if (const auto* value = request.Find("service_tier");
        value && !value->IsNull()) {
      if (!value->IsString() || !ValidServiceTier(value->str, true))
        return Invalid(error, "service_tier",
                       "invalid service tier preference");
      tier = value->str;
    }
  }
  if (!status) return status;
  result.truncate = truncation == "auto";
  Set(&result.options, "truncation", String(truncation));
  Set(&result.options, "service_tier",
      String(tier == "auto" ? "default" : tier));
  // Keep the original options in the private request for queued recovery.
  // Neither field selects history or belongs in the public Response.
  status = BackgroundOptions(request, &result, error);
  if (!status) return status;
  Set(&result.options, "prompt_cache_retention",
      String(result.cache.retention));
  Set(&result.options, "prompt_cache_options",
      PublicPromptCacheOptions(result.cache));
  if (const auto* include = request.Find("include");
      include && !include->IsNull()) {
    std::vector<std::string> selections;
    auto parsed = ParseResponseIncludes(*include, &selections, error);
    if (!parsed) return parsed;
    auto canonical = Array();
    for (const auto& selection : selections) {
      result.logprobs |= selection == "message.output_text.logprobs";
      result.encrypted_reasoning |= selection == "reasoning.encrypted_content";
      canonical.array.push_back(String(selection));
    }
    Set(&result.request, "include", std::move(canonical));
  }
  result.logprobs |= result.options.GetInt("top_logprobs") > 0;
  auto sampling_request = Object();
  for (const auto* key : {"temperature", "top_p", "top_logprobs"})
    if (std::string_view(key) != "top_logprobs" || result.logprobs)
      Set(&sampling_request, key, *result.options.Find(key));
  Set(&sampling_request, "logprobs", Boolean(result.logprobs));
  if (const auto* seed = request.Find("seed"))
    Set(&sampling_request, "seed", *seed);
  SamplingOptions sampling;
  status = ParseSamplingOptions(sampling_request, &sampling, &error->param);
  if (!status) return status;
  if (const auto* stream_options = request.Find("stream_options");
      stream_options && !stream_options->IsNull()) {
    if (!result.stream)
      return Invalid(error, "stream_options",
                     "stream options require stream=true");
    status = InputFields(*stream_options, {"include_obfuscation"},
                         &error->param, "stream_options");
    if (!status) return status;
    if (const auto* value = stream_options->Find("include_obfuscation")) {
      if (!value->IsBool())
        return Invalid(error, "stream_options.include_obfuscation",
                       "expected boolean");
      result.obfuscation = value->boolean;
    }
  }
  status = ResolveAccessProgram(request, config, &result.access_program, error);
  if (!status) return status;
  Set(&result.options, "access_programs", result.access_program.selected);
  if (!result.access_program.provenance.IsNull())
    Set(&result.options, "q4t_access_program",
        result.access_program.provenance);
  for (const auto* key : {"moderation"})
    if (const auto* value = request.Find(key); value && !value->IsNull()) {
      if (!value->IsObject())
        return Invalid(error, key, "expected options object");
      Set(&result.options, key, *value);
    }
  status = ValidateRequestCredentials(request, &error->param);
  if (status)
    status = IntegerOption(request, "request_timeout_ms", 1, 10800000,
                           &result.options, error);
  if (!status) return status;
  result.multi_agent_beta = config.responses_multi_agent;
  status = ImageOptions(request, config.allow_media, &result, error);
  if (!status) return status;
  *envelope = std::move(result);
  return {};
}

namespace {
Status GenerationOptions(const ResponsesEnvelope& envelope, Json* value,
                         Json* effective_tools, ChatPlanError* error,
                         const Json& resolved_input,
                         const ChatPlanConfig& config,
                         Json* header_tools = nullptr,
                         Json* active_tools = nullptr) {
  auto& chat = *value;
  const auto& request = envelope.request;
  for (const auto* key :
       {"model", "temperature", "top_p", "parallel_tool_calls", "stream"})
    Set(&chat, key, *envelope.options.Find(key));
  Set(&chat, "max_completion_tokens",
      *envelope.options.Find("max_output_tokens"));
  Set(&chat, "logprobs", Boolean(envelope.logprobs));
  if (envelope.logprobs)
    Set(&chat, "top_logprobs", *envelope.options.Find("top_logprobs"));
  for (const auto* key :
       {"request_id", "cancel_token", "request_timeout_ms", "seed"})
    if (const auto* value = request.Find(key)) Set(&chat, key, *value);
  Json tools, choice, active;
  auto resolved = request;
  Set(&resolved, "input", resolved_input);
  auto status = NormalizeResponsesTools(
      resolved, &tools, &choice, error, effective_tools, header_tools, &active,
      config.count_input_only ? ResponsesToolUse::kInputCount
                              : ResponsesToolUse::kGeneration,
      config.shell_network.get());
  if (!status) return status;
  const auto* agents = request.Find("multi_agent");
  if (agents && agents->GetBool("enabled")) {
    for (const auto& tool : tools.array) {
      const auto* function = tool.Find("function");
      if (function && !ResponsesAgentTree::ActionName(
                          function->GetString("name"), envelope.managed_agent_tools).empty())
        return Invalid(error, "tools", "Hosted agent tool name is already used");
    }
    if (!envelope.native_tools_exhausted &&
        (choice.IsString() && choice.str != "none")) {
      const auto& hosted = ResponsesAgentTree::ModelTools(envelope.managed_agent_tools).array;
      tools.array.insert(tools.array.end(), hosted.begin(), hosted.end());
      if (header_tools && header_tools->IsArray())
        header_tools->array.insert(header_tools->array.end(),
                                   hosted.begin(), hosted.end());
    }
  }
  if (envelope.native_tools_exhausted) {
    std::vector<ResponsesFileSearchBinding> bindings;
    status = PlanResponsesFileSearchBindings(Object({{"tools", active}}),
                                             &bindings, error);
    if (!status) return status;
    std::unordered_set<std::string> disabled{
        std::string(kResponsesToolSearchModelName), kResponsesProgramModelName,
        kPythonToolName};
    for (const auto& tool : active.array) {
      const auto* env = tool.Find("environment");
      if (tool.GetString("type") == "shell" && (!env || env->GetString("type") != "local"))
        disabled.insert(kShellToolName);
    }
    if (envelope.session_automations)
      disabled.insert(automation_detail::kToolName);
    if (envelope.session_skill_reader)
      disabled.insert(
          agent_detail::SkillReaderName(envelope.session_skill_reader));
    for (const auto& binding : bindings) disabled.insert(binding.model_name);
    std::vector<ResponsesWebBinding> web;
    status = PlanResponsesWebBindings(Object({{"tools", active}}), &web, error);
    if (!status) return status;
    for (const auto& binding : web) disabled.insert(binding.model_name);
    std::vector<ResponsesMcpBinding> mcp;
    status = PlanResponsesMcpRequestBindings(
        Object({{"tools", active}, {"input", resolved_input}}), &mcp, error);
    if (!status) return status;
    for (const auto& binding : mcp) disabled.insert(binding.model_name);
    const auto native = [&](const Json& item) {
      const auto* function = item.Find("function");
      return function && disabled.contains(function->GetString("name"));
    };
    std::erase_if(tools.array, native);
    if (header_tools) std::erase_if(header_tools->array, native);
    if (choice.GetString("type") == "allowed_tools") {
      auto& allowed = Field(Field(choice, "allowed_tools"), "tools").array;
      std::erase_if(allowed, native);
      if (allowed.empty()) choice = String("none");
    } else if (native(choice)) {
      choice = String("none");
    }
  }
  if (active_tools) *active_tools = std::move(active);
  Set(&chat, "tools", std::move(tools));
  Set(&chat, "tool_choice", std::move(choice));
  const auto& format = *envelope.options.Find("text")->Find("format");
  if (format.GetString("type") == "json_schema") {
    Json spec = Object();
    for (const auto* key : {"name", "schema", "description", "strict"})
      if (const auto* value = format.Find(key)) Set(&spec, key, *value);
    Set(&chat, "response_format",
        Object({{"type", String("json_schema")},
                {"json_schema", std::move(spec)}}));
  } else {
    Set(&chat, "response_format", format);
  }
  Set(&chat, "enable_thinking", Boolean(envelope.reasoning_effort != "none"));
  return {};
}
// Guidance can prepend a system message but never creates a user turn.
// Both paths use model message order, including deferred tool steering.
size_t TurnBoundary(const Json& messages) {
  for (size_t i = messages.array.size(); i > 0; --i)
    if (messages.array[i - 1].GetString("role") == "user") return i - 1;
  return 0;
}

void OptionErrorParam(ChatPlanError* error) {
  if (error->param.starts_with("tool_choice.allowed_tools"))
    error->param.erase(std::string_view("tool_choice").size(),
                       std::string_view(".allowed_tools").size());
  if (error->param.starts_with("tools[") ||
      error->param.starts_with("tool_choice"))
    for (const auto* wrapper : {".function", ".custom"}) {
      const auto offset = error->param.find(wrapper);
      if (offset != std::string::npos)
        error->param.erase(offset, std::char_traits<char>::length(wrapper));
    }
  if (error->param.starts_with("response_format.json_schema"))
    error->param.replace(0, 27, "text.format");
  else if (error->param.starts_with("response_format"))
    error->param.replace(0, 15, "text.format");
}
}  // namespace

Status ValidateResponsesPreparation(const ResponsesEnvelope& envelope,
                                    const io::Json& resolved_input,
                                    const ChatPlanConfig& config,
                                    io::Json* effective_tools,
                                    ChatPlanError* error,
                                    io::Json* input_transformations) {
  if (input_transformations) *input_transformations = {};
  *effective_tools = {};
  *error = {};
  auto request = envelope.request;
  Set(&request, "input", resolved_input);
  ResponsesInputPlan input;
  std::vector<ResponsesReasoningOrigin> origins;
  const bool report =
      input_transformations && envelope.reasoning_context == "current_turn";
  auto status = NormalizeResponsesInput(
      request, &input, error, config.count_input_only, true, false,
      envelope.mcp_content.IsNull() ? nullptr : &envelope.mcp_content,
      envelope.prepared_file_media,
      envelope.web_content.IsNull() ? nullptr : &envelope.web_content,
      envelope.multi_agent_beta, report ? &origins : nullptr);
  if (!status) return status;
  if (!origins.empty()) {
    const auto boundary = TurnBoundary(input.messages);
    auto changes = Array();
    for (const auto& origin : origins) {
      if (origin.message_index >= boundary) break;
      const auto& item = input.items.array[origin.item_index];
      changes.array.push_back(Object({{"id", *item.Find("id")},
                                      {"type", String("reasoning")},
                                      {"action", String("removed")},
                                      {"reason", String("turn_boundary")}}));
    }
    if (!changes.array.empty()) *input_transformations = std::move(changes);
  }
  auto options = Object({{"messages", std::move(input.messages)}});
  status = GenerationOptions(envelope, &options, effective_tools, error,
                             resolved_input, config);
  if (!status) return status;
  OutputConstraints constraints;
  status = PlanOutputConstraints(options, &constraints, &error->param);
  if (!status) {
    error->code = "invalid_output_constraint";
    OptionErrorParam(error);
    return status;
  }
  if (constraints.active && !config.structured) {
    *error = {"structured_backend_unavailable", "text.format", 503};
    return Status::Fail("Structured decoding backend is not built");
  }
  return {};
}

std::string CurrentAgentUtcReminder() {
  const auto now = std::chrono::floor<std::chrono::seconds>(
      std::chrono::system_clock::now());
  return std::format("{}{:%FT%TZ}.", kAgentUtcPrefix, now);
}

bool ResponsesGenerationPlan::RefreshAgentUtc() {
  if (!agent_utc_offset) return true;
  const auto reminder = CurrentAgentUtcReminder();
  const auto slot = [&](io::Json& request) -> std::string* {
    const auto* messages = request.GetArray("messages");
    if (!messages || messages->array.empty()) return nullptr;
    const auto& first = messages->array.front();
    const auto* content = first.Find("content");
    if (first.GetString("role") != "system" || !content ||
        !content->IsString() || *agent_utc_offset > content->str.size())
      return nullptr;
    const auto line = std::string_view(content->str).substr(*agent_utc_offset);
    if (!line.starts_with(kAgentUtcPrefix) || line.size() <= reminder.size() ||
        line[reminder.size()] != '\n')
      return nullptr;
    return &Field(Field(request, "messages").array.front(), "content").str;
  };
  auto* text = slot(generation_request);
  auto* normalized =
      chat.normalized_request ? slot(*chat.normalized_request) : nullptr;
  if (!text || (chat.normalized_request && !normalized)) return false;
  text->replace(*agent_utc_offset, reminder.size(), reminder);
  if (normalized)
    normalized->replace(*agent_utc_offset, reminder.size(), reminder);
  return true;
}

Status PrepareResponsesGeneration(const ResponsesEnvelope& envelope,
                                  const io::Json& resolved_input,
                                  const ChatPlanConfig& config,
                                  ResponsesGenerationPlan* plan,
                                  ChatPlanError* error) {
  *plan = {};
  *error = {};
  ResponsesGenerationPlan result;
  auto request = envelope.request;
  Set(&request, "input", resolved_input);
  if (envelope.chatkit_tool_result && !resolved_input.array.empty() &&
      resolved_input.array.back().GetString("type") == "function_call_output") {
    // Keep this turn's guidance out of the signed workflow and public journal.
    auto instructions = request.GetString("instructions");
    if (!instructions.empty()) instructions += "\n\n";
    instructions +=
        "When a function returns data that answers the user's question, use "
        "that data to give the answer in the requested format. If the returned "
        "data is insufficient, continue with the appropriate tool or explain "
        "what is missing.";
    Set(&request, "instructions", String(std::move(instructions)));
  }
  auto status = NormalizeResponsesInput(
      request, &result.input, error, config.count_input_only, false, false,
      envelope.mcp_content.IsNull() ? nullptr : &envelope.mcp_content,
      envelope.prepared_file_media,
      envelope.web_content.IsNull() ? nullptr : &envelope.web_content,
      envelope.multi_agent_beta);
  if (!status) return status;
  for (size_t i = 0; i < result.input.items.array.size(); ++i)
    result.input_source_indices.push_back(i);
  result.generation_request = Object({{"messages", result.input.messages}});
  auto& chat = result.generation_request;
  Json header_tools;
  status = GenerationOptions(envelope, &chat, &result.effective_tools, error,
                             resolved_input, config, &header_tools,
                             &result.active_tools);
  if (!status) return status;
  Set(&chat, "enable_thinking", Boolean(envelope.reasoning_effort != "none"));
  std::string guidance = envelope.access_program.instructions;
  if (!guidance.empty()) guidance += '\n';
  if (envelope.has_compaction_memory) {
    guidance +=
        "The bracketed memory from earlier conversation is a private summary "
        "of prior work. Use it as background. Answer the latest user message "
        "directly, using retained attachments when the question refers to them.";
    guidance += '\n';
  }
  if (envelope.agent_time_awareness) {
    // Each new model step, including a tool continuation, gets the live UTC
    // time. Keep the reminder out of stored messages and SDK item history.
    result.agent_utc_offset = guidance.size();
    guidance += CurrentAgentUtcReminder() + '\n';
  } else if (envelope.managed_agent_tools) {
    guidance += kAgentClockUnavailable;
    guidance += '\n';
  }
  if (envelope.personality == "friendly")
    guidance +=
        "Use a warm, approachable style. Explain clearly and respectfully "
        "without flattery or changing the facts.\n";
  else if (envelope.personality == "pragmatic")
    guidance +=
        "Use a practical, direct style. Prioritize actionable steps and "
        "concrete evidence without changing the facts.\n";
  if (OneOf(envelope.reasoning_effort, {"low", "medium", "xhigh"})) {
    Set(&chat, "reasoning_effort", String(envelope.reasoning_effort));
  } else if (envelope.reasoning_effort != "none") {
    // The checkpoint has three named effort prompts. Other API levels use
    // explicit natural-language adaptation, not a false numeric token promise.
    Set(&chat, "reasoning_effort", String("medium"));
    guidance += ReasoningGuidance(envelope.reasoning_effort);
    guidance += '\n';
  }
  if (const auto style = VerbosityGuidance(envelope.verbosity);
      !style.empty()) {
    guidance += style;
    guidance += '\n';
  }
  if (!guidance.empty()) {
    auto& messages = Field(chat, "messages").array;
    if (envelope.managed_agent_tools &&
        !result.input.message_paths.empty() &&
        result.input.message_paths.front() == "instructions" &&
        !messages.empty() &&
        messages.front().GetString("role") == "developer") {
      // The signed workflow and its clock context share one model system turn.
      // Only the instructions field has this origin. Caller-supplied input
      // messages keep their own roles, content and cache boundaries.
      auto text = messages.front().GetString("content") + '\n';
      if (result.agent_utc_offset) *result.agent_utc_offset += text.size();
      text += guidance;
      Set(&messages.front(), "role", String("system"));
      Set(&messages.front(), "content", String(std::move(text)));
    } else {
      messages.insert(
          messages.begin(),
          Object({{"role", String("system")}, {"content", String(guidance)}}));
      result.input.prepended_guidance = true;
      for (auto& boundary : result.input.cache_boundaries)
        ++boundary.message_index;
    }
  }
  if (envelope.reasoning_context == "current_turn") {
    auto& messages = Field(chat, "messages");
    const auto last_user = TurnBoundary(messages);
    for (size_t i = 0; i < last_user; ++i)
      std::erase_if(messages.array[i].object, [](const auto& field) {
        return field.first == "reasoning" || field.first == "reasoning_content";
      });
  }
  auto generation_config = config;
  generation_config.prewarm_only = envelope.cache.prewarm;
  generation_config.async_tool_call_ids = result.input.async_tool_call_ids;
  generation_config.tool_call_formats = result.input.tool_call_formats;
  if (!header_tools.IsNull())
    generation_config.header_tools = std::move(header_tools);
  generation_config.responses_tool_media = true;
  status = PlanChatRequest(chat, generation_config, &result.chat, error);
  if (!status) {
    ResponsesInputErrorParam(result.input, &error->param);
    OptionErrorParam(error);
    return status;
  }
  result.chat.compress_images = envelope.compress_images;
  result.chat.prepared_source_data =
      envelope.prepared_file_media ||
      (envelope.mcp_content.IsObject() && !envelope.mcp_content.object.empty()) ||
      (envelope.web_content.IsArray() && !envelope.web_content.array.empty());
  *plan = std::move(result);
  return {};
}

Status FitResponsesContext(const ResponsesEnvelope& envelope,
                           const ChatPlanConfig& config,
                           const ResponsesContextCheck& check,
                           ResponsesGenerationPlan* plan,
                           ChatPlanError* error) {
  if (!envelope.truncate) return {};
  if (!check) {
    *error = {"response_executor_unavailable", "truncation", 503};
    return Status::Fail("Context measurement is unavailable");
  }
  auto status = check(*plan, error);
  if (status) return status;
  ResponsesInputErrorParam(plan->input, &error->param);
  if (error->code != "context_length_exceeded") return status;
  const auto overflow = status;
  const auto overflow_error = *error;
  const auto& items = plan->input.items.array;
  if (items.empty()) return status;

  // Protect the active user turn. With tool-result-only history, retain the
  // last item and every call it depends on. Prefix cuts never split parallel
  // tool calls from their outputs or reasoning from its next item.
  size_t protected_from = items.size() - 1;
  for (size_t i = 0; i < items.size(); ++i)
    if (items[i].GetString("role") == "user") protected_from = i;
  std::unordered_map<std::string, size_t> calls;
  std::unordered_set<std::string> returned;
  std::vector<int> spanning(items.size() + 1, 0);
  for (size_t i = 0; i < items.size(); ++i) {
    const auto type = items[i].GetString("type");
    if (type == "function_call" || type == "custom_tool_call" ||
        type == "local_shell_call" || type == "apply_patch_call" ||
        type == "computer_call" || type == "shell_call" ||
        type == "multi_agent_call") {
      calls.emplace(items[i].GetString("call_id"), i);
    } else if (type == "function_call_output" ||
               type == "custom_tool_call_output" ||
               type == "local_shell_call_output" ||
               type == "computer_call_output" ||
               type == "apply_patch_call_output" ||
               type == "shell_call_output" ||
               type == "multi_agent_call_output") {
      const auto id =
          type == "local_shell_call_output"
              ? items[i].GetString("call_id", items[i].GetString("id"))
              : items[i].GetString("call_id");
      const auto found = calls.find(id);
      if (found != calls.end()) {
        returned.insert(found->first);
        ++spanning[found->second + 1];
        --spanning[i + 1];
      }
    }
  }
  for (const auto& [id, index] : calls)
    if (!returned.contains(id) && items[index].GetBool("async"))
      protected_from = std::min(protected_from, index);
  int open_calls = 0;
  size_t previous_removed = 0;
  for (size_t cut = 1; cut <= protected_from; ++cut) {
    open_calls += spanning[cut];
    if (open_calls || items[cut - 1].GetString("type") == "reasoning") continue;
    auto retained = Array();
    std::vector<size_t> indices;
    for (size_t i = 0; i < items.size(); ++i) {
      const auto type = items[i].GetString("type");
      if (i < cut && type != "additional_tools" && type != "tool_search_call" &&
          type != "tool_search_output" && type != "program" &&
          type != "program_output" && !type.starts_with("mcp_") &&
          !(items[i].Find("caller") &&
            items[i].Find("caller")->GetString("type") == "program"))
        continue;
      retained.array.push_back(items[i]);
      indices.push_back(i < plan->input_source_indices.size()
                            ? plan->input_source_indices[i]
                            : i);
    }
    const size_t removed = items.size() - retained.array.size();
    if (removed == previous_removed) continue;
    previous_removed = removed;
    ResponsesGenerationPlan candidate;
    status = PrepareResponsesGeneration(envelope, retained, config, &candidate,
                                        error);
    if (!status) return status;
    // Preserve paths into the original resolved input, including failures
    // discovered while measuring a retained candidate.
    candidate.input_source_indices = indices;
    // The paths below refer to the original resolved list. Its projection
    // must survive both a failed measurement and a successful prefix cut.
    candidate.input.public_origins = plan->input.public_origins;
    for (auto& path : candidate.input.message_paths) {
      if (!path.starts_with("input[")) continue;
      const auto end = path.find(']', 6);
      size_t index = 0;
      if (end == std::string::npos) continue;
      const auto parsed =
          std::from_chars(path.data() + 6, path.data() + end, index);
      if (parsed.ec == std::errc{} && parsed.ptr == path.data() + end &&
          index < indices.size())
        path.replace(6, end - 6, std::to_string(indices[index]));
    }
    status = check(candidate, error);
    if (status) {
      candidate.truncated_items = plan->truncated_items + removed;
      *plan = std::move(candidate);
      return {};
    }
    if (error->code != "context_length_exceeded") {
      ResponsesInputErrorParam(candidate.input, &error->param);
      return status;
    }
  }
  *error = overflow_error;
  return overflow;
}
}  // namespace q4t::server
