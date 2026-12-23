#include "chat_server_internal.h"

#include <algorithm>

#include "chat_model_step.h"
#include "object_protocol.h"
#include "q4t/server/request_diagnostics.h"

namespace q4t::server {
ObjectReply ChatServer::PreparePromptVoice(
    int fd, const VoiceCreateRequest& request, const BinaryAccess& access,
    const std::shared_ptr<RequestControl>& control,
    RequestDiagnostics& diagnostic, ClientRateLease& rate,
    VoiceDesignEvidence* evidence) {
  using namespace object_detail;
  if (tts_design_model_dir_.empty() || tts_base_model_dir_.empty())
    return Error(503, "voice_design_not_configured",
                 "Native voice design and reference encoder are required");
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !evidence)
    return Error(500, "voice_design_state_invalid",
                 "Voice design owner unavailable");

  // One request owns the primary script, trained VoiceDesign synthesis and
  // Base encoding. Script and acoustic tokens share the client's output limit.
  constexpr uint64_t groups = audio::TtsConfig::kCodeGroups;
  const uint64_t service_frames = std::min<size_t>(
      tts_limits_.max_frames, audio::TtsPrompt::kMaxReferenceFrames);
  const uint64_t script_limit = request.script_hint.empty() ? 96 : 0;
  uint64_t budget = service_frames * groups + 1 + script_limit;
  const auto* limits = http->Client().Limits();
  if (limits) budget = std::min<uint64_t>(budget, limits->max_output_tokens);
  if (budget < 2 * groups + 1 + (script_limit ? 1 : 0))
    return Error(400, "client_token_limit_exceeded",
                 "Voice creation exceeds client output capacity");
  const uint64_t script_tokens =
      std::min(script_limit, budget - 2 * groups - 1);
  const size_t frames =
      std::min<uint64_t>(service_frames, (budget - script_tokens - 1) / groups);
  const uint64_t audio_tokens = frames * groups + 1;
  VoiceDesignEvidence next;
  next.script = request.script_hint;
  if (next.script.empty()) {
    const auto config = PlanningConfig(fd);
    const auto messages =
        Array({Object({{"role", String("system")},
                       {"content",
                        String("Write one short original sentence that a voice "
                               "with the following description could say. Use "
                               "the language suggested in the description. "
                               "Return just the words to be spoken.")}}),
               Object({{"role", String("user")},
                       {"content", String(request.prompt)}})});
    const auto body = Object({{"model", String(config.model)},
                              {"messages", messages},
                              {"reasoning_effort", String("none")},
                              {"temperature", Number(0)},
                              {"max_tokens", Number(script_tokens)}});
    ModelPreparation accounting(clients_, http->Client(), rate, audio_tokens, 0,
                                script_tokens);
    InternalModelStep step{body,
                           config,
                           accounting,
                           [&] {
                             if (access.cancelled())
                               return Error(409, control->Reason(),
                                            "Voice creation cancelled");
                             return ObjectReply{};
                           },
                           {},
                           false,
                           {},
                           {},
                           0,
                           0};
    auto reply = RunInternalModelStep(fd, &step, control);
    if (!reply.ok()) return reply;
    if (step.finish_reason != "stop" || step.content.empty() ||
        step.content.size() > 8000)
      return Error(502, "voice_design_script_incomplete",
                   "Model did not finish a spoken script");
    next.script = std::move(step.content);
  }
  SpeechRequest speech;
  speech.model = kNativeTtsDesignModel;
  speech.input = next.script;
  speech.instructions = request.prompt;
  speech.format = SpeechFormat::kPcm;
  audio::TtsPrompt prompt;
  auto planned = PlanNativeSpeech(speech, access, diagnostic, &prompt,
                                  SpeechPurpose::kVoiceDesign);
  if (!planned.ok()) return planned;
  if (limits && (rate.AdmittedPromptTokens() > limits->max_prompt_tokens ||
                 prompt.InputTokens() >
                     limits->max_prompt_tokens - rate.AdmittedPromptTokens()))
    return Error(400, "client_prompt_limit_exceeded",
                 "Voice creation exceeds client input capacity");
  const auto reserved =
      script_tokens
          ? rate.ExtendPrompt(clients_, http->Client(), prompt.InputTokens())
          : rate.Reserve(clients_, http->Client(), prompt.InputTokens(),
                         audio_tokens);
  if (reserved != ClientRateResult::kAllowed) {
    const bool rpm = reserved == ClientRateResult::kRpm;
    const bool tpm = reserved == ClientRateResult::kTpm;
    return Error(rpm || tpm ? 429 : 503,
                 rpm   ? "client_rpm_exhausted"
                 : tpm ? "client_tpm_exhausted"
                 : reserved == ClientRateResult::kFrozen
                     ? "service_draining"
                     : "client_rate_invalid",
                 "Voice creation quota unavailable");
  }
  const size_t max_bytes = frames * audio::TtsConfig::kSamplesPerFrame * 2;
  SpeechEncodingReceipt encoded;
  auto reply = RunNativeTts(
      fd, speech, prompt, frames, control, diagnostic, rate, http->Usage(),
      [&](std::string_view bytes) -> ObjectReply {
        if (bytes.size() > max_bytes - next.pcm.size())
          return Error(502, "voice_design_output_invalid",
                       "Reference PCM exceeded its budget");
        next.pcm.append(bytes);
        return {};
      },
      &encoded, SpeechPurpose::kVoiceDesign);
  if (!reply.ok()) return reply;
  if (!encoded.output_samples ||
      encoded.input_samples != encoded.output_samples ||
      next.pcm.size() != 2 * encoded.output_samples ||
      next.pcm.size() != encoded.bytes)
    return Error(502, "voice_design_output_invalid",
                 "Reference PCM length differs from its receipt");
  std::vector<float> samples(encoded.output_samples);
  for (size_t i = 0; i < samples.size(); ++i) {
    const uint16_t little = uint8_t(next.pcm[2 * i]) |
                            (uint16_t(uint8_t(next.pcm[2 * i + 1])) << 8);
    samples[i] = float(static_cast<int16_t>(little)) / 32768.0f;
  }
  reply = RunNativeVoiceCondition(fd, samples, control, diagnostic,
                                  &next.condition, &next.reference_codes);
  if (!reply.ok()) return reply;
  *evidence = std::move(next);
  return {};
}
}  // namespace q4t::server
