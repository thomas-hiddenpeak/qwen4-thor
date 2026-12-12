#include "chat_server_internal.h"

#include <algorithm>
#include <ctime>

#include "object_protocol.h"
#include "q4t/server/chat_audio_history.h"
#include "q4t/server/chat_audio_output.h"
#include "q4t/server/chat_choices.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/request_diagnostics.h"
#include "q4t/server/native_chat_generation.h"

namespace q4t::server {
ObjectReply ChatServer::PrepareOutputSpeech(
    int fd, std::string_view transcript, uint64_t remaining,
    const BinaryAccess& access, RequestDiagnostics& diagnostic,
    ClientRateLease& rate, SpeechPurpose purpose, SpeechRequest* request,
    audio::TtsPrompt* prompt, size_t* frames) {
  using object_detail::Error;
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Allowed())
    return Error(503, "chat_audio_state_unavailable",
                 "Authenticated audio state unavailable");
  request->input = transcript;
  request->model = request->voice_id ? kNativeTtsBaseModel : kNativeTtsModel;
  ChatPlanError error;
  if (!ValidateChatSpeechRequest(*request, request, &error))
    return Error(502, "chat_audio_text_invalid",
                 "Generated utterance exceeds speech input contract");
  auto planned =
      PlanNativeSpeech(*request, access, diagnostic, prompt, purpose);
  if (!planned.ok()) return planned;
  if (remaining < 2 * audio::TtsConfig::kCodeGroups + 1)
    return Error(502, "tts_output_limit",
                 "Completion budget exhausted before audio synthesis");
  *frames = std::min<uint64_t>(tts_limits_.max_frames,
                               (remaining - 1) / audio::TtsConfig::kCodeGroups);
  const auto reserved =
      rate.ExtendPrompt(clients_, http->Client(), prompt->InputTokens());
  if (reserved != ClientRateResult::kAllowed)
    return Error(reserved == ClientRateResult::kTpm      ? 429
                 : reserved == ClientRateResult::kFrozen ? 503
                                                         : 400,
                 reserved == ClientRateResult::kTpm ? "client_tpm_exhausted"
                 : reserved == ClientRateResult::kFrozen
                     ? "service_draining"
                     : "client_prompt_limit_exceeded",
                 "Chat audio prompt admission failed");
  return {};
}

ObjectReply ChatServer::SynthesizeResponseAudio(
    int fd, ResponsesExecution& responses, uint64_t remaining,
    const BinaryAccess& access, const std::shared_ptr<RequestControl>& control,
    RequestDiagnostics& diagnostic, ClientRateLease& rate,
    const std::function<bool(const std::string&)>& emit, ActualUsage* usage) {
  using object_detail::Error;
  const auto transcript = responses.Output().SpeechTranscript();
  if (transcript.empty()) return {};  // Tool-only turns have no spoken answer.
  auto request = responses.Envelope().audio.speech;
  audio::TtsPrompt prompt;
  size_t frames = 0;
  auto result =
      PrepareOutputSpeech(fd, transcript, remaining, access, diagnostic, rate,
                          SpeechPurpose::kSpeech, &request, &prompt, &frames);
  if (!result.ok()) return result;
  auto& counter = detail::HttpResponseContext::Current(fd)->Usage();
  const auto before = counter.Total();
  SpeechEncodingReceipt receipt;
  std::string wire;
  const auto publish = [&](Status status) -> ObjectReply {
    if (!status)
      return Error(503, "response_audio_output_failed", status.message());
    if (access.cancelled() || (!wire.empty() && !emit(wire)))
      return Error(409, control->Reason(), "Response audio cancelled");
    return {};
  };
  result = RunNativeTts(
      fd, request, prompt, frames, control, diagnostic, rate, counter,
      [&](std::string_view pcm) {
        return publish(responses.AppendAudio(pcm, &wire));
      },
      &receipt);
  const auto after = counter.Total();
  if (!before || !after || after->input < before->input ||
      after->output < before->output)
    return Error(502, "tts_usage_invalid", "Native speech usage unavailable");
  *usage = {after->input - before->input, after->output - before->output};
  if (!result.ok() || result.commit_unknown) return result;
  return publish(responses.CompleteAudio(transcript, receipt, &wire));
}

ObjectReply ChatServer::SynthesizeChatAudio(
    int fd, const ChatAudioOptions& options, uint64_t output_limit,
    std::span<const uint64_t> choice_tokens,
    const std::shared_ptr<RequestControl>& control,
    RequestDiagnostics& diagnostic, ClientRateLease& rate,
    const std::function<bool(int, const std::string&, bool)>& delta,
    io::Json* completion, const NativeChatSpeech* native) {
  using namespace object_detail;
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!completion || !http || (!objects_ && !native) ||
      !http->Client().Allowed() || !options.enabled ||
      !completion->GetArray("choices") ||
      completion->GetArray("choices")->array.size() != choice_tokens.size() ||
      (native && (!native->append || !native->complete || !native->usage ||
                  options.speech.format != SpeechFormat::kPcm ||
                  !options.text || choice_tokens.size() != 1)))
    return Error(503, "chat_audio_state_unavailable",
                 "Authenticated audio state unavailable");
  auto next = *completion;
  const auto cancelled = [&] {
    if (stop_requested_.load())
      control->Cancel(RequestControl::State::kShutdown);
    return detail::RequestCancelled(control.get(), fd);
  };
  const BinaryAccess access{http->Client().Scoped()
                                ? "client:" + std::string(http->Client().Id())
                                : "local:anonymous",
                            control->deadline(), cancelled};
  const auto interrupted = [&] {
    return Error(409, control->Reason(), "Chat audio output cancelled");
  };
  auto& choices = Field(next, "choices").array;
  for (size_t index = 0; index < choices.size(); ++index) {
    auto& choice = choices[index];
    auto& message = Field(choice, "message");
    std::string transcript = message.GetString("content");
    if (transcript.empty()) transcript = message.GetString("refusal");
    // A tool-only turn or a blocked choice has no utterance to synthesize.
    if (transcript.empty() ||
        choice.GetString("finish_reason") == "content_filter")
      continue;
    SpeechRequest request = options.speech;
    const auto remaining = output_limit > choice_tokens[index]
                               ? output_limit - choice_tokens[index]
                               : 0;
    audio::TtsPrompt prompt;
    size_t frames = 0;
    auto planned = PrepareOutputSpeech(
        fd, transcript, remaining, access, diagnostic, rate,
        native && native->live_session ? SpeechPurpose::kLive
                                       : SpeechPurpose::kSpeech,
        &request, &prompt, &frames);
    if (!planned.ok()) return planned;
    const auto previous = http->Usage().Total();
    if (!previous)
      return Error(500, "tts_usage_invalid", "Prior Chat usage unavailable");
    if (native) {
      // RunNativeTts unwinds its actual accounting before this observer,
      // including cancellation, partial output and exceptions. Delivery EOF
      // is independent and must never decide whether compute work happened.
      ScopeExit observed([&] {
        ObserveChatSpeechUsage(previous, http->Usage().Total(), native->usage);
      });
      SpeechEncodingReceipt receipt;
      auto reply =
          RunNativeTts(fd, request, prompt, frames, control, diagnostic, rate,
                       http->Usage(), native->append, &receipt);
      if (!reply.ok() || reply.commit_unknown) return reply;
      const auto actual = http->Usage().Total();
      if (!actual || actual->input < previous->input ||
          actual->output < previous->output)
        return Error(502, "tts_usage_invalid", "Native speech usage invalid");
      const ActualUsage synthesis{actual->input - previous->input,
                                  actual->output - previous->output};
      const auto status = AddChatAudioUsage(
          synthesis,
          receipt.input_samples / audio::TtsConfig::kSamplesPerFrame *
              audio::TtsConfig::kCodeGroups,
          &Field(next, "usage"));
      if (!status) return Error(502, "tts_usage_invalid", status.message());
      reply = native->complete(transcript, receipt, synthesis);
      if (!reply.ok() || reply.commit_unknown || reply.http_status < 200 ||
          reply.http_status >= 300) {
        if (reply.code.empty()) {
          reply.code = "native_speech_receipt_unconfirmed";
          reply.message = "Native speech completion was not confirmed";
          reply.http_status = 503;
        }
        return reply;
      }
      // Realtime owns waveform/history; retain the actual text/tool message
      // without duplicate Chat base64, audio IDs, or persistent audio objects.
      continue;
    }
    const auto audio_id = NewObjectId(ObjectKind::kAudio);
    std::string event;
    if (!ChatAudioIdDelta(audio_id, &event))
      return Error(503, "request_identity_unavailable", "Audio id unavailable");
    if (delta && !delta(index, event, false)) return interrupted();
    if (!ChatAudioTranscriptDelta(transcript, &event))
      return Error(502, "chat_audio_text_invalid", "Invalid audio transcript");
    if (delta && !delta(index, event, false)) return interrupted();
    std::string bytes;
    ChatAudioDataStream audio_stream;
    std::vector<std::string> events;
    const auto sink = [&](std::string_view part) -> ObjectReply {
      if (cancelled()) return interrupted();
      if (part.size() > ChatChoices::kResponseLimit * 3 / 4 - bytes.size())
        return Error(413, "chat_audio_output_capacity",
                     "Audio exceeds response budget");
      bytes += part;
      if (delta) {
        if (!audio_stream.Append(part, &events))
          return Error(502, "chat_audio_data_invalid",
                       "Invalid encoded audio chunk");
        for (const auto& item : events)
          if (!delta(index, item, false)) return interrupted();
      }
      return {};
    };
    SpeechEncodingReceipt receipt;
    auto reply = RunNativeTts(fd, request, prompt, frames, control, diagnostic,
                              rate, http->Usage(), sink, &receipt);
    if (!reply.ok()) return reply;
    if (delta) {
      if (!audio_stream.Finish(&events))
        return Error(502, "chat_audio_data_invalid",
                     "Invalid audio stream end");
      for (const auto& item : events)
        if (!delta(index, item, false)) return interrupted();
    }
    const auto actual = http->Usage().Total();
    if (!actual || actual->input < previous->input ||
        actual->output < previous->output || receipt.bytes != bytes.size() ||
        receipt.sha256 != Digest(bytes))
      return Error(502, "tts_usage_invalid", "Chat audio receipt mismatch");
    const auto created = std::time(nullptr);
    const auto expires = created + kChatAudioLifetimeSeconds;
    Json encoded;
    auto status =
        AttachChatAudio(message, options, audio_id, expires, bytes, transcript,
                        ChatChoices::kResponseLimit, &encoded);
    if (status) {
      message = std::move(encoded);
      status = AddChatAudioUsage(
          {actual->input - previous->input, actual->output - previous->output},
          receipt.input_samples / audio::TtsConfig::kSamplesPerFrame *
              audio::TtsConfig::kCodeGroups,
          &Field(next, "usage"));
    }
    if (!status || OutputJson(next).size() > ChatChoices::kResponseLimit)
      return Error(413, "chat_audio_output_capacity",
                   "Audio response exceeds capacity");
    {
      RequestDiagnostics::Scope wait(diagnostic,
                                     RequestDiagnostics::Wait::kStorage);
      reply = PublishChatAudioHistory(*objects_, access, audio_id, created,
                                      transcript, request.format, receipt);
    }
    if (!reply.ok()) return reply;
    if (cancelled()) return interrupted();
    if (!ChatAudioExpiryDelta(expires, &event))
      return Error(500, "chat_audio_expiry_invalid",
                   "Invalid audio completion");
    if (delta && !delta(index, event, true)) return interrupted();
  }
  *completion = std::move(next);
  return {};
}
}  // namespace q4t::server
