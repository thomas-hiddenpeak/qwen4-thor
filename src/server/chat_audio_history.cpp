#include "q4t/server/chat_audio_history.h"

#include <algorithm>
#include <ctime>
#include <string_view>
#include <utility>

#include "object_protocol.h"
#include "q4t/server/chat_audio_output.h"
#include "q4t/server/http_response.h"

namespace q4t::server {
namespace {
using namespace object_detail;
bool ValidTranscript(std::string_view text) {
  return !text.empty() && text.size() <= (1U << 20) &&
         text.find('\0') == text.npos && detail::NormalizeUtf8(text) == text;
}
ObjectReply Invalid(const std::string& param, const std::string& message) {
  auto reply = Error(400, "invalid_request", message);
  reply.value = Object({{"param", String(param)}});
  return reply;
}

// The prompt renderer joins adjacent text parts without a separator. Compare
// the whole utterance while retaining the original parts and cache markers.
bool SameText(const Json& content, std::string_view text) {
  if (content.IsString()) return content.str == text;
  if (!content.IsArray()) return false;
  for (const auto& part : content.array) {
    const auto* segment = part.Find("text");
    if (part.GetString("type") != "text" || !segment || !segment->IsString() ||
        !text.starts_with(segment->str))
      return false;
    text.remove_prefix(segment->str.size());
  }
  return text.empty();
}

ObjectReply MergeTranscript(Json& message, const std::string& transcript,
                            const std::string& message_path) {
  auto& content = Field(message, "content");
  if (!content.IsNull() && !content.IsString() && !content.IsArray())
    return Invalid(message_path + ".content", "Invalid assistant content");
  const auto* refusal = message.Find("refusal");
  if (refusal && !refusal->IsString() && !refusal->IsNull())
    return Invalid(message_path + ".refusal", "Invalid assistant refusal");
  if ((refusal && refusal->IsString() && refusal->str == transcript) ||
      SameText(content, transcript))
    return {};

  if (content.IsArray() && content.array.size() == 1) {
    const auto& part = content.array.front();
    const auto* text = part.Find("refusal");
    if (part.GetString("type") == "refusal" && part.object.size() == 2 &&
        text && text->IsString()) {
      if (text->str == transcript) return {};
      // A refusal part must stand alone. Keep the refusal in its other
      // standard representation when the audio supplies separate text.
      auto combined = text->str;
      if (refusal && refusal->IsString() && !refusal->str.empty() &&
          refusal->str != combined) {
        if (!combined.empty()) combined += "\n\n";
        combined += refusal->str;
      }
      content = String(transcript);
      Set(&message, "refusal", String(std::move(combined)));
      return {};
    }
  }
  // The template already emits identical content and refusal once. Keep
  // that behavior in the rendered copy when appending a different utterance.
  if (refusal && refusal->IsString() && SameText(content, refusal->str))
    Field(message, "refusal") = {};
  if (content.IsNull()) {
    content = String(transcript);
  } else if (content.IsString()) {
    if (!content.str.empty()) content.str += '\n';
    content.str += transcript;
  } else {
    auto suffix = SameText(content, "") ? transcript : "\n" + transcript;
    content.array.push_back(Object(
        {{"type", String("text")}, {"text", String(std::move(suffix))}}));
  }
  return {};
}
}  // namespace

bool HasChatAudioHistory(const io::Json& request) {
  const auto* messages = request.GetArray("messages");
  if (!messages) return false;
  return std::any_of(messages->array.begin(), messages->array.end(),
                     [](const auto& message) {
                       const auto* audio = message.Find("audio");
                       return audio && !audio->IsNull();
                     });
}

ObjectReply PublishChatAudioHistory(ObjectStore& objects,
                                    const BinaryAccess& access,
                                    const std::string& id, int64_t created_at,
                                    std::string_view transcript,
                                    SpeechFormat format,
                                    const SpeechEncodingReceipt& receipt) {
  std::string checked;
  const auto reference = Object(
      {{"role", String("assistant")}, {"audio", Object({{"id", String(id)}})}});
  if (!ChatAudioHistoryId(reference, &checked, nullptr) ||
      !ValidTranscript(transcript) || created_at <= 0 ||
      created_at > 9007199254740991LL - kChatAudioLifetimeSeconds ||
      !receipt.bytes || !receipt.input_samples || !receipt.output_samples ||
      receipt.sha256.size() != 64 ||
      !std::all_of(receipt.sha256.begin(), receipt.sha256.end(), [](char c) {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
      }))
    return Error(500, "chat_audio_receipt_invalid",
                 "Complete synthesized audio receipt required");
  const auto expires_at = created_at + kChatAudioLifetimeSeconds;
  ObjectRequest write;
  write.operation = ObjectOperation::kPut;
  write.kind = ObjectKind::kAudio;
  write.scope = access.scope;
  write.id = id;
  write.created_at = created_at;
  write.ttl_seconds = kChatAudioLifetimeSeconds;
  write.expires_at = expires_at;
  write.mutate_before = expires_at;
  write.data =
      Object({{"format", String("q4t.chat_audio.v1")},
              {"id", String(id)},
              {"expires_at", Number(expires_at)},
              {"transcript", String(std::string(transcript))},
              {"encoding", String(std::string(ChatAudioFormatName(format)))},
              {"bytes", Number(receipt.bytes)},
              {"sha256", String(receipt.sha256)},
              {"input_samples", Number(receipt.input_samples)},
              {"output_samples", Number(receipt.output_samples)}});
  return objects.Execute(write, access.deadline, access.cancelled);
}

ObjectReply ResolveChatAudioHistory(ObjectStore* objects,
                                    const BinaryAccess& access,
                                    const io::Json& request, io::Json* out) {
  if (!out || !request.IsObject())
    return Error(500, "chat_audio_history_invalid", "Missing history owner");
  auto next = request;
  if (HasChatAudioHistory(request)) {
    if (!objects)
      return Error(503, "object_store_unavailable",
                   "Audio history storage is not configured");
    size_t total_bytes = 0;
    auto& messages = Field(next, "messages").array;
    for (size_t index = 0; index < messages.size(); ++index) {
      auto& message = messages[index];
      const auto path = "messages[" + std::to_string(index) + "]";
      const auto param = path + ".audio";
      std::string id;
      ChatPlanError error;
      const auto parsed = ChatAudioHistoryId(message, &id, &error);
      if (!parsed) return Invalid(param + ".id", parsed.message());
      if (id.empty()) continue;
      ObjectRequest read;
      read.kind = ObjectKind::kAudio;
      read.scope = access.scope;
      read.id = id;
      auto reply = objects->Execute(read, access.deadline, access.cancelled);
      if (!reply.ok()) {
        if (reply.http_status == 404)
          reply = Error(404, "audio_not_found",
                        "Audio reference is missing or expired");
        reply.value = Object({{"param", String(param + ".id")}});
        return reply;
      }
      const auto* data = reply.value.Find("data");
      if (!data || data->GetString("format") != "q4t.chat_audio.v1" ||
          data->GetString("id") != id ||
          data->GetInt("expires_at") != reply.value.GetInt("expires_at") ||
          !ValidTranscript(data->GetString("transcript")))
        return Error(503, "chat_audio_history_corrupt",
                     "Stored audio reference is invalid");
      if (data->GetInt("expires_at") <= std::time(nullptr))
        return Invalid(param + ".id", "Audio reference has expired");
      const auto transcript = data->GetString("transcript");
      if (transcript.size() > (1U << 20) - total_bytes)
        return Invalid(param, "Audio history exceeds text capacity");
      total_bytes += transcript.size();
      auto merged = MergeTranscript(message, transcript, path);
      if (!merged.ok()) return merged;
      std::erase_if(message.object,
                    [](const auto& field) { return field.first == "audio"; });
    }
  }
  *out = std::move(next);
  return {};
}
}  // namespace q4t::server
