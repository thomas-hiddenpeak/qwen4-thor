// Unicode cleaning and timestamp repair adapted from Qwen3ForceAlignProcessor.
// Copyright 2026 The Alibaba Qwen team. Apache-2.0; source, license and native
// segmentation differences are recorded in third_party/licenses/qwen3-asr.
#include "q4t/audio/aligner_postprocess.h"

#include <algorithm>
#include <limits>
#include <utility>

#include "q4t/audio/aligner_config.h"
#include "q4t/text/unicode.h"
#include "word_break.h"

namespace q4t::audio {
namespace {
namespace u = q4t::text::unicode;
using word_break::Character;
bool Kept(uint32_t c) {
  return c == '\'' || u::Lookup(c).Has(u::kLetter | u::kNumber);
}
bool Cjk(uint32_t c) {
  return (c >= 0x4e00 && c <= 0x9fff) || (c >= 0x3400 && c <= 0x4dbf) ||
         (c >= 0x20000 && c <= 0x2a6df) || (c >= 0x2a700 && c <= 0x2b73f) ||
         (c >= 0x2b740 && c <= 0x2b81f) || (c >= 0x2b820 && c <= 0x2ceaf) ||
         (c >= 0xf900 && c <= 0xfaff);
}
bool Space(uint32_t c) {
  return u::Lookup(c).Has(u::kSpace) || (c >= 0x1c && c <= 0x1f);
}
Status Cancelled() { return Status::Fail("alignment processing cancelled"); }
}  // namespace

Status SplitAlignerWords(std::string_view text, std::string_view language,
                         const AlignerWordLimits& limits,
                         std::vector<AlignerWord>* out,
                         const std::function<bool()>& cancelled) {
  if (!out || text.size() > limits.max_bytes || text.size() > 64 * 1024 ||
      !limits.max_words || limits.max_words > 2048)
    return Status::Fail("alignment word/byte budget exceeded");
  if (cancelled && cancelled()) return Cancelled();
  std::vector<Character> characters;
  characters.reserve(text.size());
  for (size_t i = 0; i < text.size();) {
    const auto first = i;
    uint32_t value;
    if (!u::Read(text, &i, &value))
      return Status::Fail("invalid alignment UTF-8 text");
    characters.push_back({value, first, i});
    if ((characters.size() & 63) == 0 && cancelled && cancelled())
      return Cancelled();
  }
  std::vector<AlignerWord> words;
  AlignerWord current;
  bool full = false;
  const auto flush = [&] {
    if (current.text.empty()) return;
    if (words.size() == limits.max_words) {
      full = true;
      return;
    }
    words.push_back(std::move(current));
    current = {};
  };
  const auto append = [&](const Character& c) {
    if (current.text.empty()) current.source_begin = c.first;
    current.source_end = c.end;
    current.text.append(text.substr(c.first, c.end - c.first));
  };
  const bool dictionary = language == "ja" || language == "Japanese" ||
                          language == "ko" || language == "Korean";
  if (dictionary && !text.empty()) {
    std::vector<uint8_t> before(characters.size());
    if (!word_break::Boundaries(text, characters, before, cancelled))
      return Cancelled();
    for (size_t i = 0; i < characters.size(); ++i) {
      if (before[i]) {
        if (cancelled && cancelled()) return Cancelled();
        flush();
        if (full) break;
      }
      if (Kept(characters[i].value)) append(characters[i]);
    }
    if (!full) flush();
  } else {
    for (const auto& c : characters) {
      if (Space(c.value))
        flush();
      else if (Cjk(c.value)) {
        flush();
        append(c);
        flush();
      } else if (Kept(c.value))
        append(c);
      if (full) break;
    }
    flush();
  }
  if (full) return Status::Fail("alignment word count exceeds budget");
  if (cancelled && cancelled()) return Cancelled();
  *out = std::move(words);
  return {};
}

Status RepairAlignerTimestamps(std::span<const uint32_t> classes, size_t words,
                               int64_t duration_ms, AlignerTimes* out,
                               const std::function<bool()>& cancelled) {
  if (!out || words > 2048 || classes.size() != words * 2 || duration_ms <= 0)
    return Status::Fail("alignment timestamp shape/duration differs");
  if (cancelled && cancelled()) return Cancelled();
  AlignerTimes result;
  for (const auto value : classes) {
    if (value >= AlignerConfig::kClasses)
      return Status::Fail("alignment timestamp class outside trained head");
    const int64_t ms = value * AlignerConfig::kTimestampMilliseconds;
    if (ms > duration_ms &&
        ms - duration_ms > AlignerConfig::kTimestampMilliseconds)
      return Status::Fail("alignment prediction exceeds audio duration");
    result.raw_ms.push_back(ms);
  }
  result.fixed_ms = result.raw_ms;
  const int n = static_cast<int>(classes.size());
  std::vector<int> length(n, 1), parent(n, -1);
  int longest = 0;
  for (int i = 1; i < n; ++i) {
    if (cancelled && cancelled()) return Cancelled();
    for (int j = 0; j < i; ++j)
      if (result.raw_ms[j] <= result.raw_ms[i] && length[j] + 1 > length[i]) {
        length[i] = length[j] + 1;
        parent[i] = j;
      }
    if (length[i] > length[longest]) longest = i;
  }
  std::vector<bool> anchor(n, false);
  if (n)
    for (int i = longest; i != -1; i = parent[i]) anchor[i] = true;
  for (int first = 0; first < n;) {
    if (cancelled && cancelled()) return Cancelled();
    if (anchor[first]) {
      ++first;
      continue;
    }
    int end = first;
    while (end < n && !anchor[end]) ++end;
    const bool left = first > 0, right = end < n;
    const auto a = left ? result.fixed_ms[first - 1] : result.fixed_ms[end];
    const auto b = right ? result.fixed_ms[end] : a;
    for (int i = first; i < end; ++i) {
      if (!left)
        result.fixed_ms[i] = b;
      else if (!right)
        result.fixed_ms[i] = a;
      else if (end - first <= 2)
        result.fixed_ms[i] = i - first + 1 <= end - i ? a : b;
      else
        result.fixed_ms[i] = static_cast<int64_t>(
            a +
            (static_cast<double>(b - a) / (end - first + 1)) * (i - first + 1));
    }
    first = end;
  }
  for (int i = 0; i < n; ++i) {
    if (result.fixed_ms[i] != result.raw_ms[i]) ++result.repaired;
    if (result.fixed_ms[i] > duration_ms) {
      result.fixed_ms[i] = duration_ms;
      ++result.clipped;
    }
  }
  *out = std::move(result);
  return {};
}
}  // namespace q4t::audio
