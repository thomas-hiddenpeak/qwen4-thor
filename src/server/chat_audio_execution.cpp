#include "chat_server_internal.h"

#include "object_protocol.h"
#include "q4t/server/chat_audio_inputs.h"
#include "q4t/server/file_audio.h"
#include "q4t/server/model_preparation.h"
#include "q4t/server/responses_mcp_media.h"
#include "q4t/server/request_diagnostics.h"

namespace q4t::server {
ObjectReply ChatServer::PrepareAsrClip(
    const ChatAudioInput& input, const BinaryAccess& access,
    const std::shared_ptr<RequestControl>& control,
    RequestDiagnostics& diagnostic, uint64_t used_samples,
    uint64_t output_limit, audio::AsrFeatures* features, AsrPrompt* prompt,
    uint64_t* samples) {
  using object_detail::Error;
  const auto max_samples = uint64_t(asr_limits_.max_audio_seconds) * 16000;
  if (used_samples >= max_samples)
    return Error(413, "chat_audio_duration_capacity",
                 "Audio clips exceed the shared duration budget");
  if (!output_limit)
    return Error(502, "asr_output_limit", "Audio output budget exhausted");
  ObjectReply reply;
  {
    RequestDiagnostics::Scope waiting(diagnostic,
                                      RequestDiagnostics::Wait::kStorage);
    reply = EnsureNativeAsr(false, access, &diagnostic);
  }
  if (!reply.ok()) return reply;
  FileAudioLimits audio_limits;
  audio_limits.max_output_samples = max_samples - used_samples;
  audio_limits.max_duration_ns = audio_limits.max_output_samples * 62500;
  FileAudioPcm pcm;
  diagnostic.Stage("audio_decode");
  {
    RequestDiagnostics::Scope waiting(diagnostic,
                                      RequestDiagnostics::Wait::kMedia);
    reply =
        DecodeAudioContainer(input.source.bytes, audio_limits, access, &pcm);
  }
  if (!reply.ok()) return reply;
  *samples = pcm.samples.size();
  const auto status =
      audio::ComputeAsrFeatures(pcm.samples, audio::AsrConfig::kSampleRate,
                                {audio_limits.max_output_samples,
                                 size_t(asr_limits_.max_audio_seconds) * 100},
                                features, access.cancelled);
  if (!status || access.cancelled())
    return Error(
        access.cancelled() ? 409 : 400,
        access.cancelled() ? control->Reason() : "audio_features_invalid",
        "Audio feature preparation failed");
  auto limits = asr_limits_;
  limits.max_output_tokens =
      std::min<uint64_t>(limits.max_output_tokens, output_limit);
  AsrRequest request;
  request.model = audio::AsrConfig::kModelId;
  ChatPlanError error;
  const auto prepared = BuildAsrPrompt(
      request, audio::AsrEncodedFrames(features->frames), limits,
      [&](std::string_view text, bool special, std::vector<uint32_t>* ids) {
        auto lock =
            diagnostic.Lock(asr_tok_mu_, RequestDiagnostics::Wait::kTokenizer,
                            access.cancelled);
        if (!lock.owns_lock()) return Status::Fail("Audio tokenizer cancelled");
        return asr_tok_->Encode(text, ids,
                                {.cancelled = access.cancelled,
                                 .recognize_special_tokens = special});
      },
      prompt, &error);
  return prepared ? ObjectReply{}
                  : Error(error.http_status, error.code, prepared.message());
}

ObjectReply ChatServer::TranscribeMcpClip(
    int fd, const ChatAudioInput& input,
    const std::shared_ptr<RequestControl>& control,
    RequestDiagnostics& diagnostic, ModelPreparation& preparation,
    const McpAudioBudget& budget, McpAudioTranscript* output) {
  using object_detail::Error;
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!control || !http || !http->Client().Allowed() || !output)
    return Error(500, "mcp_preparation_invalid", "Missing native audio owner");
  const auto cancelled = [&] {
    if (stop_requested_.load())
      control->Cancel(RequestControl::State::kShutdown);
    return detail::RequestCancelled(control.get(), fd);
  };
  const BinaryAccess access{http->Client().Scoped()
                                ? "client:" + std::string(http->Client().Id())
                                : "local:anonymous",
                            control->deadline(), cancelled};
  audio::AsrFeatures features;
  AsrPrompt prompt;
  uint64_t samples = 0;
  const auto limit = static_cast<uint64_t>(asr_limits_.max_output_tokens);
  if (budget.used_output >= limit)
    return Error(502, "asr_output_limit", "MCP transcription budget exhausted");
  auto reply = PrepareAsrClip(
      input, access, control, diagnostic, budget.used_samples,
      std::min(budget.remaining_output, limit - budget.used_output), &features,
      &prompt, &samples);
  if (!reply.ok()) return reply;
  const auto billed = preparation.RateBase();
  reply = preparation.ReservePrompt(prompt.tokens.size());
  if (!reply.ok()) return reply;
  ActualUsageCounter clip;
  clip.Enable();
  AsrRequest request;
  request.model = audio::AsrConfig::kModelId;
  AsrTranscript transcript(false, "");
  bool settled = false;
  ScopeExit settlement([&] {
    const auto actual = clip.Total();
    http->Usage().Merge(actual);
    settled = actual && preparation.FinishMeasuredStep(*actual);
  });
  reply = RunNativeAsr(fd, request, features, prompt, control, diagnostic,
                       preparation.Rate(), clip, &transcript, {}, {}, nullptr,
                       &billed);
  settlement.Run();
  if (!reply.ok()) return reply;
  const auto actual = clip.Total();
  if (!settled || !actual || actual->input != prompt.tokens.size() ||
      !actual->output || actual->output > prompt.output_tokens)
    return Error(500, "mcp_audio_usage_invalid",
                 "Native transcription usage unavailable");
  *output = {transcript.Text(), samples, actual->input, actual->output};
  return {};
}

ObjectReply ChatServer::PrepareNativeChatAudio(
    int fd, const io::Json& source_request, const io::Json& request,
    const std::shared_ptr<RequestControl>& control,
    RequestDiagnostics& diagnostic, ClientRateLease& rate,
    uint64_t public_output, uint64_t auxiliary_output, io::Json* output,
    ActualUsage* actual, uint64_t* audio_tokens) {
  using namespace object_detail;
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Allowed() || !output || !actual ||
      !audio_tokens || !control)
    return Error(500, "chat_audio_owner_invalid",
                 "Audio preparation owner unavailable");
  const auto before = http->Usage().Total();
  if (!before || before->input || before->output)
    return Error(500, "chat_audio_usage_invalid",
                 "Audio preparation must precede main model execution");
  const auto cancelled = [&] {
    if (stop_requested_.load())
      control->Cancel(RequestControl::State::kShutdown);
    return detail::RequestCancelled(control.get(), fd);
  };
  const BinaryAccess access{http->Client().Scoped()
                                ? "client:" + std::string(http->Client().Id())
                                : "local:anonymous",
                            control->deadline(), cancelled};
  ChatAudioInputs inputs;
  auto reply = inputs.Prepare(source_request, access);
  if (!reply.ok()) return reply;
  if (!inputs.Active())
    return Error(500, "chat_audio_owner_invalid", "No audio input to prepare");
  const uint64_t output_budget = asr_limits_.max_output_tokens;
  uint64_t samples = 0, encoded_audio = 0;
  bool reserved = false;
  for (size_t i = 0; i < inputs.Inputs().size(); ++i) {
    const auto& item = inputs.Inputs()[i];
    const auto at = [&](ObjectReply failure) {
      if (!failure.ok())
        failure.value = Object({{"param", String(item.param)}});
      return failure;
    };
    const auto prior = http->Usage().Total();
    if (!prior || prior->output >= output_budget)
      return at(Error(502, "asr_output_limit",
                      "Audio transcription shared output budget exhausted"));
    audio::AsrFeatures features;
    AsrPrompt prompt;
    uint64_t clip_samples = 0;
    reply = PrepareAsrClip(item, access, control, diagnostic, samples,
                           output_budget - prior->output, &features, &prompt,
                           &clip_samples);
    if (!reply.ok()) return at(std::move(reply));
    samples += clip_samples;
    AsrRequest transcription;
    transcription.model = audio::AsrConfig::kModelId;
    if (const auto* client = http->Client().Limits();
        client &&
        (prompt.tokens.size() > client->max_prompt_tokens ||
         prior->input > client->max_prompt_tokens - prompt.tokens.size()))
      return at(Error(400, "client_prompt_limit_exceeded",
                      "Audio preparation exceeds cumulative client input"));
    const auto reservation =
        reserved
            ? rate.ExtendPrompt(clients_, http->Client(), prompt.tokens.size())
            : rate.Reserve(clients_, http->Client(), prompt.tokens.size(),
                           public_output, ClientClock::now(), auxiliary_output,
                           output_budget);
    if (reservation != ClientRateResult::kAllowed) {
      const bool rpm = reservation == ClientRateResult::kRpm;
      const bool tpm = reservation == ClientRateResult::kTpm;
      const bool frozen = reservation == ClientRateResult::kFrozen;
      return at(Error(rpm || tpm ? 429
                      : frozen   ? 503
                                 : 500,
                      rpm      ? "client_rpm_exhausted"
                      : tpm    ? "client_tpm_exhausted"
                      : frozen ? "service_draining"
                               : "client_rate_invalid",
                      "Audio preparation quota unavailable"));
    }
    reserved = true;
    AsrTranscript transcript(false, "");
    reply = RunNativeAsr(fd, transcription, features, prompt, control,
                         diagnostic, rate, http->Usage(), &transcript);
    if (!reply.ok()) return at(std::move(reply));
    reply = inputs.Complete(i, transcript.Text());
    if (!reply.ok()) return at(std::move(reply));
    encoded_audio += prompt.audio_tokens;
  }
  const auto observed = http->Usage().Total();
  if (!observed || encoded_audio > observed->input)
    return Error(500, "chat_audio_usage_invalid", "Audio usage unavailable");
  reply = inputs.RenderExpanded(request, access, output);
  if (!reply.ok()) return reply;
  *actual = *observed;
  *audio_tokens = encoded_audio;
  return {};
}
}  // namespace q4t::server
