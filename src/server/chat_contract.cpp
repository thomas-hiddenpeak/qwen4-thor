#include "q4t/server/chat_contract.h"
#include "q4t/server/chat_audio_inputs.h"
#include "q4t/server/generation_style.h"
#include "q4t/server/sampling.h"
#include "q4t/server/prediction.h"
#include "q4t/server/prompt_cache_policy.h"
#include "q4t/server/legacy_tools.h"
#include "q4t/vision/media_plan.h"

#include <cmath>
#include <initializer_list>
#include <string_view>

#include "q4t/server/chat_tool_history.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/file_input.h"
#include "q4t/server/chat_template.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/media_admission.h"
#include "q4t/server/moderation.h"
#include "q4t/server/output_constraints.h"
#include "q4t/server/reasoning_options.h"
#include "q4t/server/text_stop.h"
#include "q4t/server/web_search.h"

namespace q4t::server {
namespace {

bool Known(std::string_view name,
           std::initializer_list<std::string_view> keys) {
  for (const auto key : keys)
    if (key == name) return true;
  return false;
}

bool Number(const io::Json& value, double expected) {
  return IsInputInteger(value) && value.number == expected;
}

Status TemplateOption(const std::string& key, const io::Json& value) {
  if (key == "reasoning_effort") {
    if (!value.IsNull() &&
        (!value.IsString() || !IsReasoningEffort(value.str)))
      return Status::Fail("invalid reasoning_effort");
  } else if (!value.IsBool()) {
    return Status::Fail(key + " must be boolean");
  }
  return Status();
}

Status TemplateOptions(const io::Json& options, std::string* error_param) {
  constexpr std::string_view path = "chat_template_kwargs";
  auto status = InputFields(options, {"enable_thinking", "preserve_thinking",
                                      "reasoning_effort", "add_vision_id"},
                            error_param, path);
  if (!status) return status;
  for (const auto& [key, value] : options.object) {
    status = TemplateOption(key, value);
    if (!status) {
      *error_param = InputParamPath(path, key);
      return status;
    }
  }
  return Status();
}

}  // namespace

Status ValidateChatContract(const io::Json& req, const std::string& model_name,
                            bool allow_media, std::string* error_param,
                            bool allow_empty_messages,
                            bool preparing_file_inputs,
                            std::span<const std::string> async_call_ids,
                            bool responses_tool_media,
                            bool preparing_audio_inputs) {
  if (HasLegacyTools(req)) {
    LegacyToolRequest normalized;
    auto status = NormalizeLegacyTools(req, &normalized, error_param);
    if (!status) return status;
    status = ValidateChatContract(normalized.request, model_name, allow_media,
                                  error_param, allow_empty_messages,
                                  preparing_file_inputs, async_call_ids,
                                  responses_tool_media, preparing_audio_inputs);
    if (!status) LegacyToolErrorParam(req, error_param);
    return status;
  }
  std::string local_param;
  if (!error_param) error_param = &local_param;
  error_param->clear();
  const auto invalid = [&](std::string_view param, std::string message) {
    *error_param = param;
    return Status::Fail(std::move(message));
  };
  auto status =
      InputFields(req, {"model",
                        "functions",
                        "function_call",
                        "prompt",
                        "messages",
                        "moderation",
                        "modalities",
                        "audio",
                        "web_search_options",
                        "max_tokens",
                        "max_completion_tokens",
                        "stream",
                        "stream_options",
                        "request_id",
                        "cancel_token",
                        "request_timeout_ms",
                        "tools",
                        "chat_template_kwargs",
                        "enable_thinking",
                        "preserve_thinking",
                        "reasoning_effort",
                        "verbosity",
                        "reasoning_field",
                        "include_reasoning",
                        "thinking_token_budget",
                        "add_vision_id",
                        "temperature",
                        "top_p",
                        "n",
                        "frequency_penalty",
                        "presence_penalty",
                        "repetition_penalty",
                        "seed",
                        "stop",
                        "logprobs",
                        "top_logprobs",
                        "logit_bias",
                        "prediction",
                        "store",
                        "metadata",
                        "response_format",
                        "user",
                        "safety_identifier",
                        "service_tier",
                        "session_id",
                        "prefix_cache_scope",
                        "prefix_cache_write_tokens",
                        "prompt_cache_key",
                        "prompt_cache_retention",
                        "prompt_cache_options",
                        "parse_response",
                        "tool_choice",
                        "parallel_tool_calls"},
                       error_param, req.IsObject() ? "" : "body");
  if (!status) return status;
  if (const auto* web = req.Find("web_search_options");
      web && !web->IsNull()) {
    WebSearchOptions options;
    ChatPlanError error;
    status = ParseWebSearchOptions(*web, true, &options, &error,
                                   "web_search_options");
    if (!status) {
      *error_param = error.param;
      return status;
    }
  }
  status = ValidateModerationOptions(req, error_param);
  if (!status) return status;
  ChatStorageOptions storage;
  status = ParseChatStorageOptions(req, &storage, error_param);
  if (!status) return status;
  PromptCacheOptions cache;
  status =
      ParsePromptCacheOptions(req, &cache, error_param, PromptCacheApi::kChat);
  if (!status) return status;
  if (cache.requested && !req.GetString("prefix_cache_scope").empty())
    return invalid("prefix_cache_scope",
                   "Choose standard cache controls or a native prefix scope");
  status = ValidateRequestCredentials(req);
  if (!status) {
    const auto* id = req.Find("request_id");
    *error_param = !id || !id->IsString() || !ValidRequestId(id->str)
                       ? "request_id"
                       : "cancel_token";
    return status;
  }
  if (const auto* value = req.Find("request_timeout_ms");
      value && (!IsInputInteger(*value) || value->number < 1 ||
                value->number > 10800000))
    return invalid("request_timeout_ms",
                   "request_timeout_ms must be an integer in [1,10800000]");
  for (const auto* field : {"session_id", "prefix_cache_scope"}) {
    const auto* value = req.Find(field);
    if (!value) continue;
    if (!value->IsString() || value->str.size() != 64)
      return invalid(field,
                     std::string(field) + " must be a 64-hex capability");
    for (const char c : value->str)
      if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')))
        return invalid(field, std::string(field) + " must be lowercase hex");
  }
  if (const auto* value = req.Find("prefix_cache_write_tokens")) {
    const double n = value->AsDouble(-1);
    if (!IsInputInteger(*value) || (n != 0 && (n < 1024 || n > 131072)))
      return invalid(
          "prefix_cache_write_tokens",
          "prefix_cache_write_tokens must be 0 or an integer in [1024,131072]");
    if (n > 0 && !req.Has("prefix_cache_scope"))
      return invalid("prefix_cache_scope",
                     "prefix_cache_write_tokens requires prefix_cache_scope");
  }
  if (const auto* value = req.Find("stream");
      value && !value->IsNull() && !value->IsBool())
    return invalid("stream", "stream must be boolean or null");
  const auto* legacy_limit = req.Find("max_tokens");
  const auto* limit = req.Find("max_completion_tokens");
  if (legacy_limit && !legacy_limit->IsNull() && limit && !limit->IsNull())
    return invalid("max_completion_tokens",
                   "provide only one of max_tokens or "
                   "max_completion_tokens");
  for (const char* key : {"max_tokens", "max_completion_tokens"}) {
    const auto* value = req.Find(key);
    if (!value || value->IsNull()) continue;
    const double n = value->AsDouble(-1);
    if (!IsInputInteger(*value) || n < 1 || n > 2147483647.0)
      return invalid(key, std::string(key) +
                              " must be an integer in [1,2147483647] or null");
  }
  const auto* prompt = req.Find("prompt");
  const auto* messages = req.Find("messages");
  if ((prompt != nullptr) == (messages != nullptr))
    return invalid("messages", "provide exactly one of prompt or messages");
  if (const auto* parsed = req.Find("parse_response");
      parsed && (!parsed->IsBool() || (parsed->boolean && !messages)))
    return invalid("parse_response", "parse_response=true requires messages");
  OutputConstraints constraints;
  ReasoningOptions reasoning;
  status = ParseReasoningOptions(req, &reasoning, error_param);
  if (!status) return status;
  status = PlanOutputConstraints(req, &constraints, error_param);
  if (!status) return status;
  std::vector<std::string> stops;
  status = ParseTextStop(req, &stops, error_param);
  if (!status) return status;
  if (prompt && (!prompt->IsString() || prompt->str.empty()))
    return invalid("prompt", "prompt must be a nonempty string");
  if (const auto* model = req.Find("model");
      model && (!model->IsString() || model->str != model_name))
    return invalid("model", "model must match the served model");
  if (const auto* user = req.Find("user");
      user && !user->IsNull() && !user->IsString())
    return invalid("user", "user must be a string or null (metadata only)");
  status = ValidateSafetyIdentifier(req, error_param);
  if (!status) return status;
  if (const auto* tier = req.Find("service_tier");
      tier && !tier->IsNull() &&
      (!tier->IsString() || !ValidServiceTier(tier->str)))
    return invalid("service_tier", "invalid service tier preference");
  SamplingOptions sampling;
  status = ParseSamplingOptions(req, &sampling, error_param);
  if (!status) return status;
  PredictionOptions prediction;
  status = ParsePredictionOptions(req, sampling, &prediction, error_param);
  if (!status) return status;
  if (const auto* penalty = req.Find("repetition_penalty");
      penalty && !Number(*penalty, 1))
    return invalid("repetition_penalty",
                   "use standard presence_penalty/frequency_penalty");
  if (const auto* options = req.Find("stream_options");
      options && !options->IsNull()) {
    status = InputFields(*options, {"include_usage", "include_obfuscation"},
                         error_param, "stream_options");
    if (!status) return status;
    for (const auto* key : {"include_usage", "include_obfuscation"})
      if (const auto* value = options->Find(key); value && !value->IsBool())
        return invalid(std::string("stream_options.") + key,
                       "stream option must be boolean");
    if (!req.GetBool("stream", false))
      return invalid("stream_options", "stream_options requires stream=true");
  }
  if (const auto* value = req.Find("verbosity")) {
    if (!messages)
      return invalid("verbosity", "verbosity requires messages");
    if (!value->IsNull() &&
        (!value->IsString() || !IsVerbosity(value->str)))
      return invalid("verbosity", "invalid verbosity");
  }
  for (const char* key : {"enable_thinking", "preserve_thinking",
                          "reasoning_effort", "add_vision_id"}) {
    if (const auto* value = req.Find(key)) {
      if (!messages) return invalid(key, "template options require messages");
      status = TemplateOption(key, *value);
      if (!status) return invalid(key, status.message());
    }
  }
  if (const auto* options = req.Find("chat_template_kwargs")) {
    if (!messages)
      return invalid("chat_template_kwargs",
                     "template options require messages");
    status = TemplateOptions(*options, error_param);
    if (!status) return status;
  }
  if (const auto* tools = req.Find("tools")) {
    if (!messages || (!tools->IsNull() && !tools->IsArray()))
      return invalid("tools", "tools requires messages and an array or null");
  }
  if (!messages) return Status();
  if (!messages->IsArray() ||
      (!allow_empty_messages && messages->array.empty()))
    return invalid("messages", "messages must be a nonempty array");
  status =
      ValidateChatMessageProfile(*messages, error_param, allow_empty_messages);
  if (!status) return status;
  size_t media_items = 0;
  size_t audio_items = 0;
  for (size_t index = 0; index < messages->array.size(); ++index) {
    const auto& message = messages->array[index];
    const auto path = "messages[" + std::to_string(index) + "]";
    status = InputFields(message, {"role", "content", "reasoning_content",
                                   "reasoning", "tool_calls", "tool_call_id",
                                   "name", "refusal", "audio", "annotations",
                                   "function_call"},
                         error_param, path);
    if (!status) return status;
    if (const auto* value = message.Find("function_call");
        value && !value->IsNull())
      return invalid(path + ".function_call",
                     "message field not supported: function_call");
    if (message.Has("tool_calls") && message.GetString("role") != "assistant")
      return invalid(path + ".tool_calls",
                     "tool_calls requires an assistant message");
    const auto* content = message.Find("content");
    if (!content || content->IsNull() || content->IsString()) continue;
    if (!content->IsArray())
      return invalid(path + ".content", "invalid message content");
    for (size_t part_index = 0; part_index < content->array.size();
         ++part_index) {
      const auto& part = content->array[part_index];
      const auto part_param =
          path + ".content[" + std::to_string(part_index) + "]";
      if (!part.IsObject())
        return invalid(part_param, "content part must be an object");
      const std::string type = part.GetString("type");
      if (type == "input_audio" || part.Has("input_audio")) {
        FileInputSource source;
        const auto parsed = ParseChatAudioSource(
            part, message.GetString("role"), part_param, &source);
        if (!parsed.ok())
          return invalid(parsed.value.GetString("param"), parsed.message);
        if (++audio_items > 8)
          return invalid(part_param, "Audio part capacity exceeded");
        if (!preparing_audio_inputs)
          return invalid(part_param, "Audio input requires preparation");
        continue;
      }
      if (preparing_file_inputs && type == "file") {
        status = InputFields(part, {"type", "file", "prompt_cache_breakpoint"},
                             error_param, part_param);
        if (!status) return status;
        if (!allow_media)
          return invalid(part_param,
                         "PDF input requires media processing enabled");
        if (message.GetString("role") != "user")
          return invalid(part_param, "file input requires user role");
        FileInputSource source;
        const auto parsed = ParseFileInputSource(part, FileInputProfile::kChat,
                                                 part_param, &source);
        if (!parsed.ok())
          return invalid(parsed.value.GetString("param"), parsed.message);
        continue;
      }
      if (type == "refusal") {
        // Role, single-part shape and payload were checked by the shared
        // message profile, including direct/preflight renderer callers.
        continue;
      }
      if ((part.Has("text") || type == "text") && !part.Has("image_url") &&
          !part.Has("video_frames")) {
        status = InputFields(part, {"type", "text", "prompt_cache_breakpoint"},
                             error_param, part_param);
        if (!status) return status;
        if (const auto* kind = part.Find("type");
            kind && (!kind->IsString() || kind->str != "text"))
          return invalid(part_param + ".type",
                         "text content requires type=text");
        if (const auto* text = part.Find("text"); !text || !text->IsString())
          return invalid(part_param + ".text", "text must be a string");
        continue;
      }
      if (part.Has("image_url") || part.Has("video_frames") ||
          type == "image_url" || type == "video_frames" ||
          type == "video_url") {
        if (!allow_media)
          return invalid(part_param,
                         "media disabled; experimental --allow-media required");
        if (message.GetString("role") != "user" &&
            !(responses_tool_media && message.GetString("role") == "tool"))
          return invalid(part_param, "media requires user role");
        const bool image = part.Has("image_url");
        const bool video = part.Has("video_frames");
        if (image == video || type == "video_url")
          return invalid(part_param,
                         "exactly one supported media part is required");
        status = image
                     ? InputFields(part, {"type", "image_url",
                                          "prompt_cache_breakpoint"},
                                   error_param, part_param)
                     : InputFields(part, {"type", "video_frames",
                                          "video_timestamps", "detail",
                                          "prompt_cache_breakpoint"},
                                   error_param, part_param);
        if (!status) return status;
        if (const auto* kind = part.Find("type");
            kind && (!kind->IsString() ||
                     kind->str != (image ? "image_url" : "video_frames")))
          return invalid(part_param + ".type",
                         "media part type does not match its payload");
        if (++media_items > vision::kMediaPlanItems)
          return invalid(part_param, "media item limit exceeded");
        const auto url = [&](const io::Json& value,
                             const std::string& url_path) -> Status {
          if (value.IsString())
            return value.str.empty() ? invalid(url_path, "media URL is empty")
                                     : Status();
          auto checked =
              InputFields(value, {"url", "detail"}, error_param, url_path);
          if (!checked) return checked;
          const auto* link = value.Find("url");
          if (!link || !link->IsString() || link->str.empty())
            return invalid(url_path + ".url",
                           "media URL must be a nonempty string");
          if (const auto* detail = value.Find("detail"); detail) {
            if (!detail->IsString() ||
                !Known(detail->str, {"auto", "low", "high", "original"}) ||
                (!image && detail->str != "auto")) {
              return invalid(url_path + ".detail",
                             "invalid image detail or video frame detail");
            }
          }
          return Status();
        };
        if (image) {
          status = url(*part.Find("image_url"), part_param + ".image_url");
          if (!status) return status;
          if (preparing_file_inputs) {
            FileInputSource source;
            const auto parsed = ParseImageInputSource(
                part, FileInputProfile::kChat, part_param, &source);
            if (!parsed.ok())
              return invalid(parsed.value.GetString("param"), parsed.message);
          }
        } else {
          status = VideoInputDetail(part);
          if (!status) return invalid(part_param + ".detail", status.message());
          const auto frames_path = part_param + ".video_frames";
          const auto* frames = part.Find("video_frames");
          if (!frames->IsArray() || frames->array.size() < 2 ||
              frames->array.size() > vision::kMediaPlanFrames)
            return invalid(frames_path, "video requires 2..32 frames");
          std::string time_field;
          status =
              VideoFrameTimes(part, frames->array.size(), nullptr, &time_field);
          if (!status)
            return invalid(part_param + "." + time_field, status.message());
          for (size_t frame = 0; frame < frames->array.size(); ++frame) {
            status = url(frames->array[frame],
                         frames_path + "[" + std::to_string(frame) + "]");
            if (!status) return status;
          }
        }
      } else {
        return invalid(part_param, "unrecognized message content part");
      }
    }
  }
  *error_param = "messages";
  status = PlanToolResultOrder(*messages, nullptr, async_call_ids);
  if (status) error_param->clear();
  return status;
}

}  // namespace q4t::server
