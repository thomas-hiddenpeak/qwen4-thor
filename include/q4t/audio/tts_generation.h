// Native TTS conditioning and generation control; no CUDA dependencies.
#pragma once

#include <array>
#include <random>
#include <span>
#include <string_view>

#include "q4t/audio/tts_config.h"

namespace q4t::audio {

using TtsCodes = std::array<int32_t, TtsConfig::kCodeGroups>;

struct TtsPromptRow {
  static constexpr int32_t kSpeakerCondition = -2;
  // Frame i is kReferenceFrame - i; existing two-int row layout is retained.
  static constexpr int32_t kReferenceFrame = -3;
  int32_t text_index = 0;
  int32_t codec_id = -1;  // -1 means pure projected text.
};

struct TtsPrompt {
  static constexpr size_t kMaxReferenceFrames = 750;
  std::vector<int32_t> text_ids;
  std::vector<TtsPromptRow> prefill;
  std::vector<int32_t> trailing_text;
  // Base-only trained 2048-vector. Empty for built-in voices.
  std::vector<float> speaker_embedding;
  // All groups from the actual reference encoder; empty for x-vector only.
  std::vector<TtsCodes> reference_codes;
  int32_t pad_index = 0;
  // Actual projected text plus every learned reference code embedding. This
  // is usage/admission, not the number of prefill rows or workspace text IDs.
  // Every complete reference frame consumes all 16 groups. ValidateTtsPrompt
  // separately enforces the finite text/reference/context budgets.
  size_t InputTokens() const {
    return text_ids.size() + reference_codes.size() * TtsConfig::kCodeGroups;
  }
};
struct TtsBuiltinVoice {
  std::string_view name;
  int speaker_id;
};
inline constexpr TtsBuiltinVoice kTtsBuiltinVoices[] = {
    {"serena", 3066}, {"vivian", 3065}, {"uncle_fu", 3010},
    {"ryan", 3061},   {"aiden", 2861},  {"ono_anna", 2873},
    {"sohee", 2864},  {"eric", 2875},   {"dylan", 2878}};
int TtsBuiltinVoiceId(std::string_view voice);

// Inputs are literal BPE content from the TTS tokenizer (special recognition
// disabled). Structural role/turn markers are inserted here, not by callers.
// This retains spoken control-like text without permitting template injection.
// VoiceDesign takes an empty voice and uses the instruction for conditioning.
Status PlanTtsPrompt(TtsVariant variant, std::span<const int32_t> text,
                     std::span<const int32_t> instruction,
                     std::string_view voice, std::string_view language,
                     bool non_streaming, size_t max_context, TtsPrompt* out);
// Base x-vector conditioning uses the supplied registered voice, never a
// substitute built-in speaker. Copies the finite vector into request ownership.
Status PlanTtsBasePrompt(std::span<const int32_t> text,
                         std::span<const int32_t> instruction,
                         std::span<const float> speaker_embedding,
                         std::string_view language, bool non_streaming,
                         size_t max_context, TtsPrompt* out);
// Reference transcript precedes target text; frame rows sum all16 learned
// embeddings and retain official streaming/nonstreaming alignment. Reference
// content is copied; caller cannot change an admitted request after planning.
Status PlanTtsBaseIclPrompt(std::span<const int32_t> text,
                            std::span<const int32_t> reference_text,
                            std::span<const TtsCodes> reference_codes,
                            std::span<const int32_t> instruction,
                            std::span<const float> speaker_embedding,
                            std::string_view language, bool non_streaming,
                            size_t max_context, TtsPrompt* out);
Status ValidateTtsPrompt(const TtsPrompt& prompt);
Status ValidateTtsPrompt(const TtsPrompt& prompt, TtsVariant variant);

struct TtsSampling {
  bool sample = true;
  float temperature = 0.9f;
  int top_k = 50;
  float top_p = 1.0f;
  float repetition_penalty = 1.05f;
};

// FP32 head logits retain their precision through penalties/temperature.
// The BF16 overload expands legacy operands exactly. RNG is per request; IDs
// uncommitted until an entire 16-code frame has been generated successfully.
class TtsCodeSampler {
 public:
  Status Init(const TtsSampling& options, uint64_t seed);
  Status Init(const TtsSampling& talker, const TtsSampling& predictor,
              uint64_t seed);
  Status Select(std::span<const uint16_t> logits, bool group_zero,
                bool allow_eos, std::span<const int32_t> history,
                int32_t* token);
  Status Select(std::span<const float> logits, bool group_zero, bool allow_eos,
                std::span<const int32_t> history, int32_t* token);

 private:
  TtsSampling talker_, predictor_;
  std::mt19937 random_;
  bool initialized_ = false;
};

class TtsGenerationState {
 public:
  Status Init(size_t max_frames);
  Status Accept(size_t group, int32_t token);
  size_t next_group() const { return next_group_; }
  size_t frames() const { return frames_.size(); }
  bool allow_eos() const { return frames_.size() >= 2; }
  bool ended() const { return eos_; }
  bool at_limit() const { return initialized_ && frames() == max_frames_; }
  const TtsCodes& pending() const { return pending_; }
  std::span<const TtsCodes> completed() const { return frames_; }
  std::span<const int32_t> first_code_history() const { return first_codes_; }

 private:
  std::vector<TtsCodes> frames_;
  std::vector<int32_t> first_codes_;
  TtsCodes pending_{};
  size_t max_frames_ = 0, next_group_ = 0;
  bool initialized_ = false, eos_ = false;
};

}  // namespace q4t::audio
