#include "q4t/audio/tts_generation.h"

#include <algorithm>
#include <bit>
#include <cmath>
#include <limits>
#include <string>

namespace q4t::audio {
namespace {

std::string Lower(std::string_view value) {
  std::string result(value);
  for (char& c : result)
    if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
  return result;
}

bool Content(std::span<const int32_t> ids) {
  return std::all_of(ids.begin(), ids.end(),
                     [](auto id) { return id >= 0 && id < 151643; });
}

bool ValidSampling(const TtsSampling& options) {
  return std::isfinite(options.temperature) && options.temperature > 0 &&
         std::isfinite(options.top_p) && options.top_p > 0 &&
         options.top_p <= 1 && options.top_k >= 0 && options.top_k <= 3072 &&
         std::isfinite(options.repetition_penalty) &&
         options.repetition_penalty > 0;
}

// The reference CPU categorical sampler uses one exponential variate per logit.
// Consume the two MT19937 words in a defined order on every platform.
float DrawExponential(std::mt19937& random) {
  const uint64_t high = random();
  const uint64_t bits = (high << 32) | random();
  constexpr uint64_t kMask = (uint64_t{1} << 53) - 1;
  const double uniform = static_cast<double>(bits & kMask) * 0x1p-53;
  return static_cast<float>(-std::log1p(-uniform));
}

}  // namespace

int TtsBuiltinVoiceId(std::string_view voice) {
  const auto speaker = Lower(voice);
  for (const auto& [name, id] : kTtsBuiltinVoices)
    if (name == speaker) return id;
  return -1;
}

namespace {
bool SpeakerEmbedding(std::span<const float> values) {
  return values.size() == 2048 &&
         std::all_of(values.begin(), values.end(),
                     [](float x) { return std::isfinite(x); }) &&
         std::any_of(values.begin(), values.end(),
                     [](float x) { return x != 0; });
}

Status PlanPrompt(TtsVariant variant, std::span<const int32_t> text,
                  std::span<const int32_t> instruction, std::string_view voice,
                  std::span<const float> embedding, std::string_view language,
                  bool non_streaming, size_t max_context, TtsPrompt* out) {
  if (!out || text.empty() || text.size() > 32700 ||
      instruction.size() > 32700 || !Content(text) || !Content(instruction) ||
      max_context > 32768 || !IsTtsVariant(variant))
    return Status::Fail("TTS literal content or context invalid");
  if (variant == TtsVariant::kCustomVoice06B && !instruction.empty())
    return Status::Fail("TTS instructions require the qualified 1.7B model");
  constexpr std::pair<std::string_view, int> languages[] = {
      {"auto", -1},
      {"chinese", 2055},
      {"english", 2050},
      {"german", 2053},
      {"italian", 2070},
      {"portuguese", 2071},
      {"spanish", 2054},
      {"japanese", 2058},
      {"korean", 2064},
      {"french", 2061},
      {"russian", 2069},
      {"beijing_dialect", 2074},
      {"sichuan_dialect", 2062}};
  const auto speaker = Lower(voice), lang = Lower(language);
  const bool base = variant == TtsVariant::kBase17B;
  const bool design = variant == TtsVariant::kVoiceDesign17B;
  if ((base && (!voice.empty() || !SpeakerEmbedding(embedding))) ||
      (design && !voice.empty()) || (!base && !embedding.empty()))
    return Status::Fail("TTS speaker condition differs from model");
  const int speaker_id =
      base ? TtsPromptRow::kSpeakerCondition : TtsBuiltinVoiceId(voice);
  int language_id = -2;
  for (const auto& [name, id] : languages)
    if (name == lang) language_id = id;
  if ((!base && !design && speaker_id < 0) || language_id == -2 ||
      ((base || design) &&
       (lang == "sichuan_dialect" || lang == "beijing_dialect")))
    return Status::Fail("TTS voice or language is not in the pinned model");
  if (lang == "auto" || lang == "chinese") {
    if (speaker == "eric") language_id = 2062;
    if (speaker == "dylan") language_id = 2074;
  }
  TtsPrompt p;
  p.speaker_embedding.assign(embedding.begin(), embedding.end());
  const auto pure_text = [&](int32_t id) {
    p.prefill.push_back({static_cast<int32_t>(p.text_ids.size()), -1});
    p.text_ids.push_back(id);
  };
  if (!instruction.empty()) {
    for (const auto id : {151644, 872, 198}) pure_text(id);
    for (const auto id : instruction) pure_text(id);
    for (const auto id : {151645, 198}) pure_text(id);
  }
  for (const auto id : {151644, 77091, 198}) pure_text(id);
  p.pad_index = static_cast<int32_t>(p.text_ids.size());
  p.text_ids.insert(p.text_ids.end(), {151671, 151672, 151673});
  const int32_t bos = p.pad_index + 1, eos = p.pad_index + 2;
  const int32_t text_start = static_cast<int32_t>(p.text_ids.size());
  p.text_ids.insert(p.text_ids.end(), text.begin(), text.end());
  std::vector<int32_t> prefix;
  if (language_id == -1)
    prefix = {2155, 2156, 2157};
  else
    prefix = {2154, 2156, language_id, 2157};
  // VoiceDesign has no trained speaker table or reference embedding. Its
  // official codec prefill goes directly from the language prefix to BOS.
  if (!design) prefix.push_back(speaker_id);
  for (const auto id : prefix) p.prefill.push_back({p.pad_index, id});
  p.prefill.push_back({bos, 2148});
  if (non_streaming) {
    for (size_t i = 0; i < text.size(); ++i)
      p.prefill.push_back({text_start + static_cast<int32_t>(i), 2148});
    p.prefill.push_back({eos, 2148});
    p.prefill.push_back({p.pad_index, 2149});
    p.trailing_text.push_back(p.pad_index);
  } else {
    p.prefill.push_back({text_start, 2149});
    for (size_t i = 1; i < text.size(); ++i)
      p.trailing_text.push_back(text_start + static_cast<int32_t>(i));
    p.trailing_text.push_back(eos);
  }
  if (p.prefill.size() > max_context || p.text_ids.size() > 32768)
    return Status::Fail("TTS prompt exceeds the configured context budget");
  *out = std::move(p);
  return {};
}

}  // namespace

Status PlanTtsPrompt(TtsVariant variant, std::span<const int32_t> text,
                     std::span<const int32_t> instruction,
                     std::string_view voice, std::string_view language,
                     bool non_streaming, size_t max_context, TtsPrompt* out) {
  if (variant == TtsVariant::kBase17B)
    return Status::Fail("Base requires an explicit trained speaker condition");
  return PlanPrompt(variant, text, instruction, voice, {}, language,
                    non_streaming, max_context, out);
}

Status PlanTtsBasePrompt(std::span<const int32_t> text,
                         std::span<const int32_t> instruction,
                         std::span<const float> speaker_embedding,
                         std::string_view language, bool non_streaming,
                         size_t max_context, TtsPrompt* out) {
  return PlanPrompt(TtsVariant::kBase17B, text, instruction, {},
                    speaker_embedding, language, non_streaming, max_context,
                    out);
}

Status PlanTtsBaseIclPrompt(std::span<const int32_t> text,
                            std::span<const int32_t> reference_text,
                            std::span<const TtsCodes> reference_codes,
                            std::span<const int32_t> instruction,
                            std::span<const float> speaker_embedding,
                            std::string_view language, bool non_streaming,
                            size_t max_context, TtsPrompt* out) {
  if (!out || text.empty() || reference_text.empty() ||
      reference_text.size() > 32700 ||
      text.size() > 32700 - reference_text.size() || !Content(reference_text) ||
      reference_codes.empty() ||
      reference_codes.size() > TtsPrompt::kMaxReferenceFrames ||
      max_context > 32768)
    return Status::Fail("TTS ICL reference content or context invalid");
  for (const auto& frame : reference_codes)
    for (const auto code : frame)
      if (code < 0 || code >= TtsConfig::kCodebook)
        return Status::Fail("TTS ICL reference contains a non-audio code");
  std::vector<int32_t> combined(reference_text.begin(), reference_text.end());
  combined.insert(combined.end(), text.begin(), text.end());
  TtsPrompt p;
  if (auto status = PlanTtsBasePrompt(combined, instruction, speaker_embedding,
                                      language, non_streaming, 32768, &p);
      !status)
    return status;
  p.reference_codes.assign(reference_codes.begin(), reference_codes.end());
  const int32_t text_start = p.pad_index + 3, eos = p.pad_index + 2;
  for (size_t i = 0; i < reference_codes.size(); ++i) {
    const size_t position = i + 1;  // codec BOS is the preceding existing row.
    const int32_t index = non_streaming || position > combined.size()
                              ? p.pad_index
                          : position == combined.size()
                              ? eos
                              : text_start + static_cast<int32_t>(position);
    p.prefill.push_back(
        {index, TtsPromptRow::kReferenceFrame - static_cast<int32_t>(i)});
  }
  if (!non_streaming) {
    p.trailing_text.clear();
    for (size_t i = reference_codes.size() + 1; i <= combined.size(); ++i)
      p.trailing_text.push_back(
          i == combined.size() ? eos : text_start + static_cast<int32_t>(i));
    if (p.trailing_text.empty()) p.trailing_text.push_back(p.pad_index);
  }
  if (p.prefill.size() > max_context)
    return Status::Fail("TTS ICL prompt exceeds the configured context budget");
  if (auto status = ValidateTtsPrompt(p); !status) return status;
  *out = std::move(p);
  return {};
}

Status ValidateTtsPrompt(const TtsPrompt& p) {
  const auto index = [&](int32_t i) {
    return i >= 0 && static_cast<size_t>(i) < p.text_ids.size();
  };
  if (p.text_ids.empty() || p.text_ids.size() > 32768 || p.prefill.size() < 8 ||
      p.prefill.size() > 32768 || p.trailing_text.empty() ||
      p.trailing_text.size() > 32768 || !index(p.pad_index) ||
      p.text_ids[p.pad_index] != 151671)
    return Status::Fail("TTS prompt layout invalid");
  for (const auto id : p.text_ids)
    if (id < 0 || id >= 151676)
      return Status::Fail("TTS text ID exceeds tokenizer vocabulary");
  if (p.reference_codes.size() > TtsPrompt::kMaxReferenceFrames ||
      (!p.reference_codes.empty() && p.speaker_embedding.empty()))
    return Status::Fail(
        "TTS reference condition exceeds storage or lacks speaker");
  for (const auto& frame : p.reference_codes)
    for (const auto code : frame)
      if (code < 0 || code >= TtsConfig::kCodebook)
        return Status::Fail("TTS reference condition has non-audio code");
  size_t speaker_rows = 0, reference_rows = 0;
  for (size_t i = 0; i < p.prefill.size(); ++i) {
    const auto& row = p.prefill[i];
    if (!index(row.text_index) ||
        row.codec_id <
            TtsPromptRow::kReferenceFrame -
                static_cast<int32_t>(TtsPrompt::kMaxReferenceFrames - 1) ||
        row.codec_id >= 3072)
      return Status::Fail("TTS dual-track row outside its storage");
    if (row.codec_id <= TtsPromptRow::kReferenceFrame) {
      const size_t frame = TtsPromptRow::kReferenceFrame - row.codec_id;
      if (frame != reference_rows || frame >= p.reference_codes.size() ||
          i == 0 || (frame == 0 && p.prefill[i - 1].codec_id != 2149) ||
          i + p.reference_codes.size() - frame != p.prefill.size())
        return Status::Fail(
            "TTS reference frame missing, reordered or misplaced");
      ++reference_rows;
    }
    if (row.codec_id == TtsPromptRow::kSpeakerCondition) {
      if (row.text_index != p.pad_index || i == 0 ||
          i + 1 == p.prefill.size() || p.prefill[i - 1].codec_id != 2157 ||
          p.prefill[i + 1].codec_id != 2148 ||
          !index(p.prefill[i + 1].text_index) ||
          p.text_ids[p.prefill[i + 1].text_index] != 151672)
        return Status::Fail(
            "TTS speaker condition position or pad track invalid");
      ++speaker_rows;
    }
  }
  if (reference_rows != p.reference_codes.size())
    return Status::Fail("TTS reference condition has unused frames");
  if ((!p.speaker_embedding.empty() &&
       (!SpeakerEmbedding(p.speaker_embedding) || speaker_rows != 1)) ||
      (p.speaker_embedding.empty() && speaker_rows != 0))
    return Status::Fail("TTS speaker condition ownership invalid");
  for (const auto i : p.trailing_text)
    if (!index(i)) return Status::Fail("TTS trailing text outside storage");
  return {};
}

Status ValidateTtsPrompt(const TtsPrompt& p, TtsVariant variant) {
  if (auto status = ValidateTtsPrompt(p); !status) return status;
  if (!IsTtsVariant(variant) ||
      (variant == TtsVariant::kBase17B) != !p.speaker_embedding.empty())
    return Status::Fail("TTS condition and trained weight variant differ");
  const auto bos = std::find_if(
      p.prefill.begin(), p.prefill.end(), [&](const TtsPromptRow& row) {
        return row.codec_id == 2148 && p.text_ids[row.text_index] == 151672;
      });
  const bool design_prefix = bos != p.prefill.end() &&
                             bos != p.prefill.begin() &&
                             (bos - 1)->codec_id == 2157;
  if ((variant == TtsVariant::kVoiceDesign17B) != design_prefix)
    return Status::Fail("TTS speaker prefix and trained weight variant differ");
  return {};
}

Status TtsCodeSampler::Init(const TtsSampling& options, uint64_t seed) {
  return Init(options, options, seed);
}

Status TtsCodeSampler::Init(const TtsSampling& talker,
                            const TtsSampling& predictor, uint64_t seed) {
  if (!ValidSampling(talker) || !ValidSampling(predictor))
    return Status::Fail("TTS sampling parameters invalid");
  talker_ = talker;
  predictor_ = predictor;
  const auto low = static_cast<uint32_t>(seed);
  const auto high = static_cast<uint32_t>(seed >> 32);
  if (high == 0) {
    random_.seed(low);
  } else {
    std::seed_seq words{low, high};
    random_.seed(words);
  }
  initialized_ = true;
  return {};
}

Status TtsCodeSampler::Select(std::span<const uint16_t> logits, bool group_zero,
                              bool allow_eos, std::span<const int32_t> history,
                              int32_t* token) {
  const size_t count = group_zero ? 3072 : 2048;
  if (logits.size() != count)
    return Status::Fail("TTS logits dimensions invalid");
  std::array<float, 3072> expanded;
  for (size_t i = 0; i < count; ++i)
    expanded[i] = std::bit_cast<float>(static_cast<uint32_t>(logits[i]) << 16);
  return Select(std::span<const float>(expanded.data(), count), group_zero,
                allow_eos, history, token);
}

Status TtsCodeSampler::Select(std::span<const float> logits, bool group_zero,
                              bool allow_eos, std::span<const int32_t> history,
                              int32_t* token) {
  const size_t count = group_zero ? 3072 : 2048;
  if (!initialized_ || !token || logits.size() != count ||
      history.size() > 4096)
    return Status::Fail("TTS logits or sampler state invalid");
  const auto& options = group_zero ? talker_ : predictor_;
  std::array<bool, 2048> repeated{};
  for (const int32_t id : history) {
    if (id < 0 || id >= 2048)
      return Status::Fail("TTS repetition history contains non-audio token");
    repeated[id] = true;
  }
  struct Candidate {
    int32_t id;
    float score;
    double mass = 0;
  };
  std::vector<Candidate> candidates;
  for (size_t i = 0; i < count; ++i) {
    float score = logits[i];
    if (!std::isfinite(score))
      return Status::Fail("TTS model logits are not finite");
    if (i >= 2048 && !(i == TtsConfig::kCodecEos && allow_eos)) continue;
    if (group_zero && i < repeated.size() && repeated[i])
      score = score < 0 ? score * options.repetition_penalty
                        : score / options.repetition_penalty;
    if (options.sample) score /= options.temperature;
    if (!std::isfinite(score))
      return Status::Fail("TTS processed logits are not finite");
    candidates.push_back({static_cast<int32_t>(i), score});
  }
  std::sort(candidates.begin(), candidates.end(), [](auto a, auto b) {
    return a.score == b.score ? a.id < b.id : a.score > b.score;
  });
  if (!options.sample) {
    *token = candidates.front().id;
    return {};
  }
  if (options.top_k > 0 &&
      candidates.size() > static_cast<size_t>(options.top_k)) {
    const auto threshold = candidates[options.top_k - 1].score;
    std::erase_if(candidates, [&](auto x) { return x.score < threshold; });
  }
  double total = 0;
  const float maximum = candidates.front().score;
  for (auto& c : candidates) {
    c.mass = std::exp(static_cast<double>(c.score) - maximum);
    total += c.mass;
  }
  // Retain the smallest descending prefix reaching top_p, including the
  // threshold token. At least one remains; a zero-mass tail never wins.
  if (options.top_p < 1) {
    double cumulative = 0;
    size_t keep = 0;
    do {
      cumulative += candidates[keep++].mass;
    } while (keep < candidates.size() && cumulative < options.top_p * total);
    candidates.resize(keep);
  }
  // All 16 code groups consume one request-owned stream in vocabulary order.
  // Skipping masked scores avoids their logarithms but advances the same RNG.
  std::sort(candidates.begin(), candidates.end(),
            [](const auto& a, const auto& b) { return a.id < b.id; });
  double best = -1;
  size_t next = 0;
  int32_t selected = 0;
  for (const auto& c : candidates) {
    const auto index = static_cast<size_t>(c.id);
    random_.discard(2 * (index - next));
    const float noise = DrawExponential(random_);
    next = index + 1;
    if (c.mass == 0) continue;
    const double priority =
        noise == 0 ? std::numeric_limits<double>::infinity() : c.mass / noise;
    if (priority > best) {
      best = priority;
      selected = c.id;
    }
  }
  random_.discard(2 * (count - next));
  *token = selected;
  return {};
}

Status TtsGenerationState::Init(size_t max_frames) {
  if (initialized_ || max_frames < 2 || max_frames > 4096)
    return Status::Fail("TTS generation frame budget invalid");
  frames_.reserve(max_frames);
  first_codes_.reserve(max_frames);
  max_frames_ = max_frames;
  initialized_ = true;
  return {};
}

Status TtsGenerationState::Accept(size_t group, int32_t token) {
  if (!initialized_ || eos_ || at_limit() || group != next_group_)
    return Status::Fail("TTS generation step out of order or exhausted");
  if (group == 0 && token == TtsConfig::kCodecEos && allow_eos()) {
    eos_ = true;
    return {};
  }
  if (token < 0 || token >= TtsConfig::kCodebook)
    return Status::Fail("TTS frame contains invalid audio code");
  pending_[next_group_++] = token;
  if (next_group_ == TtsConfig::kCodeGroups) {
    frames_.push_back(pending_);
    first_codes_.push_back(pending_[0]);
    next_group_ = 0;
  }
  return {};
}

}  // namespace q4t::audio
