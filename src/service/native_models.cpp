// Model profile compilation never opens a model directory. Only the relevant
// backend may load and verify optional weights on demand.
#include "native_state.h"

#include <algorithm>
#include <climits>
#include <exception>
#include <string_view>

#include "q4t/audio/aligner_config.h"
#include "q4t/audio/separator_config.h"
#include "q4t/audio/speaker_config.h"
#include "q4t/audio/tts_generation.h"
#include "q4t/audio/vad.h"
#include "q4t/model/embedding_config.h"
#include "q4t/server/aligner_assets.h"
#include "q4t/server/aligner_service.h"
#include "q4t/server/embedding_assets.h"
#include "q4t/server/model_catalog.h"
#include "q4t/server/separator_service.h"
#include "q4t/server/speaker_service.h"
#include "q4t/server/tts_assets.h"
#include "q4t/server/tts_service.h"

namespace q4t::service::native {
namespace {
using w::Object;
using w::String;
using w::Unsigned;

struct Backend {
  const char* key;
  const char* flag;
  const char* profile;
  const char* model;
  const char* revision;
  const char* weights;
  bool Tts() const { return std::string_view(flag).starts_with("tts"); }
};
constexpr Backend kModels[] = {
    {"native_embedding", "embedding", "q4t-native-embedding-v1",
     server::kNativeEmbeddingModel, server::kNativeEmbeddingRevision,
     server::kNativeEmbeddingWeightSha256},
    {"native_asr", "asr", server::kNativeAsrProfile, audio::AsrConfig::kModelId,
     server::kNativeAsrRevision, server::kNativeAsrWeightSha256},
    {"native_tts", "tts", server::kNativeTtsProfile, server::kNativeTtsModel,
     server::kNativeTtsRevision, server::kNativeTtsWeightSha256},
    {"native_tts_base", "tts-base", server::kNativeTtsProfile,
     server::kNativeTtsBaseModel, server::kNativeTtsBaseRevision,
     server::kNativeTtsBaseWeightSha256},
    {"native_tts_design", "tts-design", server::kNativeTtsProfile,
     server::kNativeTtsDesignModel, server::kNativeTtsDesignRevision,
     server::kNativeTtsDesignWeightSha256},
};
using Speaker = audio::SpeakerConfig;
using Separator = audio::SeparatorConfig;
constexpr Backend kAuxiliary[] = {
    {"alignment", "aligner", server::kNativeAlignerProfile,
     audio::AlignerConfig::kModelId, server::kNativeAlignerRevision,
     server::kNativeAlignerWeightSha256},
    {"vad", "vad", audio::kVadProfile, "silero-vad-16k", audio::kVadRevision,
     audio::kVadWeightSha256},
    {"speaker", "speaker", Speaker::kProfile, Speaker::kModelId,
     Speaker::kRevision, Speaker::kWeightSha256},
    {"separator", "separator", Separator::kProfile, Separator::kModelId,
     Separator::kRevision, Separator::kWeightSha256},
};

const Json* Field(const Json& obj, const std::string& name) {
  const auto* value = obj.Find(name);
  Check(value != nullptr, "missing model profile field");
  return value;
}

struct VadLimits {
  int max_chunks = 64;
  bool Valid() const { return max_chunks >= 1 && max_chunks <= 256; }
};

// A supplied limits object is always complete. Missing objects use the same
// defaults as serve. Persist resolved values so a later build cannot change
// them.
Json Limits(const Backend& backend, const Json* input) {
  Json resolved = Object({});
  auto bind = [&](const char* name, int& field) {
    if (input) {
      const auto value = Integer(*input, name);
      Check(value <= INT_MAX, "invalid model limit");
      field = static_cast<int>(value);
    }
    resolved.object.emplace_back(name, Unsigned(field));
  };
  const std::string_view key(backend.key);
  bool valid = false;
  if (key == "native_asr") {
    server::AsrServiceLimits limits;
    bind("max_audio_seconds", limits.max_audio_seconds);
    bind("max_context_tokens", limits.max_context_tokens);
    bind("max_output_tokens", limits.max_output_tokens);
    bind("workspace_mib", limits.workspace_mib);
    server::AsrResourcePlan plan;
    valid = server::PlanAsrServiceResources(limits, &plan).ok();
  } else if (key == "alignment") {
    server::AlignerServiceLimits limits;
    bind("max_audio_seconds", limits.max_audio_seconds);
    bind("max_context_tokens", limits.max_context_tokens);
    bind("max_words", limits.max_words);
    bind("workspace_mib", limits.workspace_mib);
    server::AlignerResourcePlan plan;
    valid = server::PlanAlignerServiceResources(limits, &plan).ok();
  } else if (key == "speaker") {
    server::SpeakerServiceLimits limits;
    bind("window_ms", limits.window_ms);
    bind("step_ms", limits.step_ms);
    bind("max_windows", limits.max_windows);
    bind("max_speakers", limits.max_speakers);
    bind("workspace_mib", limits.workspace_mib);
    server::SpeakerResourcePlan plan;
    valid = server::PlanSpeakerServiceResources(limits, &plan).ok();
  } else if (key == "separator") {
    server::SeparatorServiceLimits limits;
    bind("max_audio_seconds", limits.max_audio_seconds);
    bind("workspace_mib", limits.workspace_mib);
    server::SeparatorResourcePlan plan;
    valid = server::PlanSeparatorServiceResources(limits, &plan).ok();
  } else if (key == "vad") {
    VadLimits limits;
    bind("max_chunks", limits.max_chunks);
    valid = limits.Valid();
  } else if (backend.Tts()) {
    server::TtsServiceLimits limits;
    bind("max_text_tokens", limits.max_text_tokens);
    bind("max_prefill_tokens", limits.max_prefill_tokens);
    bind("max_frames", limits.max_frames);
    bind("workspace_mib", limits.workspace_mib);
    bind("max_output_mib", limits.max_output_mib);
    // Match the maximum synthesis and reference requests checked by
    // ChatServer before allocation. VoiceDesign always requires Base.
    const bool base = key == "native_tts_base";
    Check(limits.Valid(), "invalid speech synthesis limits");
    const size_t reference_frames =
        base ? std::min(audio::TtsPrompt::kMaxReferenceFrames,
                        size_t(limits.max_prefill_tokens - 8))
             : 0;
    server::TtsResourcePlan plan;
    valid = server::PlanTtsServiceResources(
                limits, limits.max_text_tokens, limits.max_prefill_tokens,
                limits.max_frames, &plan,
                base ? audio::TtsVariant::kBase17B
                     : audio::TtsVariant::kCustomVoice17B,
                reference_frames)
                .ok();
    if (valid && base) {
      server::TtsVoiceResourcePlan voice;
      valid =
          server::PlanTtsVoiceResources(
              60 * 24000, uint64_t(limits.workspace_mib) << 20, &voice, true)
              .ok();
    }
  }
  Check(valid && (!input || (input->IsObject() &&
                             input->object.size() == resolved.object.size())),
        "invalid auxiliary model limits");
  return resolved;
}

Json Resolve(const Backend& backend, const Json& input) {
  const auto path = Text(input, "directory");
  Check(model::ValidEmbeddingAssetDirectory(path),
        "invalid optional model directory");
  auto value = Object({{"profile", String(backend.profile)},
                       {"model", String(backend.model)},
                       {"revision", String(backend.revision)},
                       {"weight_sha256", String(backend.weights)}});
  if (backend.Tts())
    value.object.emplace_back("codec_weight_sha256",
                              String(server::kNativeTtsCodecWeightSha256));
  // Accept either an unambiguous short form or all managed identity fields.
  size_t consumed = 1;
  if (input.Has("profile")) {
    for (const auto& [key, expected] : value.object)
      Check(Text(input, key.c_str()) == expected.str,
            "optional model identity mismatch");
    consumed += value.object.size();
  }
  value.object.emplace_back("directory", String(path));
  const std::string_view key(backend.key);
  if (key != "native_embedding") {
    value.object.emplace_back("limits", Limits(backend, input.Find("limits")));
    consumed += input.Has("limits");
  }
  if (key == "native_asr") {
    for (const auto& child : kAuxiliary) {
      if (const auto* nested = input.Find(child.key)) {
        ++consumed;
        value.object.emplace_back(child.key, Resolve(child, *nested));
      }
    }
  }
  Check(consumed == input.object.size(), "unknown optional model field");
  return value;
}

void Append(const Backend& backend, const Json& profile, bool* tts_limits,
            std::vector<std::string>* args) {
  args->emplace_back(std::string("--") + backend.flag + "-model-dir");
  args->push_back(Text(profile, "directory"));
  if (backend.Tts() && *tts_limits) return;
  if (backend.Tts()) *tts_limits = true;
  const auto* limits = profile.Find("limits");
  if (!limits) return;
  const std::string prefix = backend.Tts() ? "tts" : backend.flag;
  for (const auto& [name, value] : limits->object) {
    auto flag = "--" + prefix + "-" + name;
    std::replace(flag.begin(), flag.end(), '_', '-');
    args->push_back(flag);
    args->push_back(value.str);
  }
}

void CheckHealth(const Json& observed, const std::string& key,
                 const std::string& model, bool enabled) {
  const auto& health = *Field(observed, key + "_health");
  const auto state = Text(health, "state");
  Check(!health.GetBool("core_readiness_dependency", true) &&
            Text(health, "model") == model &&
            (enabled ? (state == "configured" || state == "metadata_ready" ||
                        state == "loading" || state == "ready" ||
                        state == "degraded")
                     : state == "disabled"),
        "model configuration mismatch");
}

void CheckBackend(const Json& observed, const std::string& name,
                  const Backend& backend, const Json* expected) {
  CheckHealth(observed, name, backend.model, expected != nullptr);
  if (name == "native_embedding") {
    const auto& value = *Field(observed, name);
    Check(value.GetBool("enabled", !expected) == bool(expected),
          "embedding enablement mismatch");
    if (expected) {
      Check(value.GetBool("available"), "embedding unavailable");
      for (const auto* key : {"profile", "model", "revision", "weight_sha256"})
        Check(Text(value, key) == Text(*expected, key),
              "embedding identity mismatch");
    }
    return;
  }
  if (!expected) return;
  const auto& limits = *Field(*expected, "limits");
  if (name == "native_vad") {
    Check(Integer(observed, "native_vad_max_chunks") ==
              Integer(limits, "max_chunks"),
          "VAD limits mismatch");
    return;
  }
  const auto& actual =
      *Field(observed, backend.Tts() ? "native_tts_limits" : name + "_limits");
  Check(actual.IsObject() && actual.object.size() == limits.object.size(),
        "invalid observed limits");
  for (const auto& [key, value] : limits.object)
    Check(std::to_string(Integer(actual, key.c_str())) == value.str,
          "observed model limit mismatch");
}
}  // namespace

Json NormalizeModels(const Json& input) {
  Check(input.IsObject() && Integer(input, "version") == 1 &&
            input.object.size() > 1,
        "invalid model profile version");
  auto out = Object({{"version", Unsigned(1)}});
  size_t count = 1;
  auto name = std::string("qwen3.8-flash-next");
  Json aliases;
  aliases.type = Json::Type::kArray;
  std::vector<std::string> registry;
  if (const auto* names = input.Find("model_names")) {
    ++count;
    Check(w::HasKeys(*names, {"name", "aliases"}), "invalid model registry");
    name = Text(*names, "name");
    aliases = *Field(*names, "aliases");
    Check(aliases.IsArray(), "invalid model aliases");
    for (const auto& item : aliases.array) {
      Check(item.IsString() && !item.str.starts_with("--"),
            "invalid model alias");
      registry.push_back(item.str);
    }
  }
  // serve consumes the option and its value as two argv entries.
  Check(!name.starts_with("--") && server::ValidServedModels(name, registry),
        "invalid model names");
  out.object.emplace_back(
      "model_names", Object({{"name", String(name)}, {"aliases", aliases}}));
  std::string speech;
  for (const auto& backend : kModels) {
    if (const auto* selected = input.Find(backend.key)) {
      ++count;
      Check(!server::IsServedModel(backend.model, name, registry),
            "model name conflicts with Chat registry");
      auto config = Resolve(backend, *selected);
      if (backend.Tts()) {
        const auto limits = Encode(*Field(config, "limits"));
        Check(speech.empty() || speech == limits, "TTS limits must match");
        speech = limits;
      }
      out.object.emplace_back(backend.key, std::move(config));
    }
  }
  Check(count == input.object.size(), "unknown model profile field");
  const auto base = out.Has("native_tts_base");
  Check(base || !out.Has("native_tts_design"), "VoiceDesign requires Base");
  if (const auto* asr = out.Find("native_asr")) {
    Check(!asr->Has("speaker") ||
              (asr->Has("vad") && (asr->Has("alignment") || base)),
          "incomplete speaker profile");
    Check(!asr->Has("separator") ||
              (asr->Has("speaker") && asr->Has("alignment")),
          "incomplete separator profile");
  }
  return out;
}

Json ManagedModelProfile(const Json& settings) {
  auto input = Object({{"version", Unsigned(1)}});
  for (const auto& model : kModels)
    input.object.emplace_back(model.key, *Field(settings, model.key));
  if (const auto* names = settings.Find("model_names"))
    input.object.emplace_back("model_names", *names);
  return NormalizeModels(input);
}

Json PortableSettings(const Json& settings) {
  auto result = settings;
  for (auto& [name, value] : result.object)
    for (const auto& model : kModels)
      if (name == model.key) value = DescribeModels(value);
  return result;
}

Json DescribeModels(const Json& profile) {
  Json result = profile;
  std::erase_if(result.object,
                [](const auto& item) { return item.first == "directory"; });
  for (auto& item : result.object)
    if (item.second.IsObject()) item.second = DescribeModels(item.second);
  return result;
}

void AppendModels(const Json& profile, std::vector<std::string>* args,
                  bool include_names) {
  if (profile.IsNull()) return;
  if (include_names) {
    const auto& names = *Field(profile, "model_names");
    args->insert(args->end(), {"--served-model-name", Text(names, "name")});
    for (const auto& item : Field(names, "aliases")->array)
      args->insert(args->end(), {"--model-alias", item.str});
  }
  bool tts = false;
  for (const auto& backend : kModels)
    if (const auto* selected = profile.Find(backend.key))
      Append(backend, *selected, &tts, args);
  if (const auto* asr = profile.Find("native_asr"))
    for (const auto& aux : kAuxiliary)
      if (const auto* selected = asr->Find(aux.key))
        Append(aux, *selected, &tts, args);
}

bool MatchesModels(const Json& profile, const Json& observed) {
  try {
    const auto& names = *Field(profile, "model_names");
    if (Text(names, "name") != Text(observed, "model") ||
        Encode(*Field(names, "aliases")) !=
            Encode(*Field(observed, "model_aliases")))
      return false;
    for (const auto& backend : kModels)
      CheckBackend(observed, backend.key, backend, profile.Find(backend.key));
    const auto* asr = profile.Find("native_asr");
    for (const auto& aux : kAuxiliary)
      CheckBackend(observed, std::string("native_") + aux.key, aux,
                   asr ? asr->Find(aux.key) : nullptr);
    const bool base = profile.Has("native_tts_base");
    CheckHealth(observed, "native_voice",
                std::string(server::kNativeTtsBaseModel) + "-reference", base);
    if (base &&
        !Field(observed, "native_voice_health")->GetBool("reference_encoder"))
      return false;
    return true;
  } catch (const std::exception&) {
    return false;
  }
}
}  // namespace q4t::service::native
