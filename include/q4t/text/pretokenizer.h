// Ordered matching for the two split patterns pinned in tokenizer.cpp.
// Each call owns its UTF-8 cursor over validated NFC text.
#pragma once

#include <cstdint>
#include <string_view>

#include "q4t/text/unicode.h"

namespace q4t::text::detail {
namespace split {
struct Scalar {
  int32_t code;
  size_t end;
  bool word, number, space;

  bool LineBreak() const { return code == '\r' || code == '\n'; }
  bool Symbol() const { return code >= 0 && !word && !number && !space; }
};

inline Scalar Read(std::string_view text, size_t pos, bool marks) {
  uint32_t cp;
  if (!unicode::Read(text, &pos, &cp)) return {-1, pos, false, false, false};
  auto p = unicode::Lookup(cp);
  return {static_cast<int32_t>(cp), pos,
          p.Has(unicode::kLetter) || (marks && p.Has(unicode::kMark)),
          p.Has(unicode::kNumber), p.Has(unicode::kSpace)};
}

inline size_t Contraction(std::string_view text, size_t at) {
  uint32_t cp;
  if (!unicode::Read(text, &at, &cp)) return 0;
  const auto first = unicode::SingleFold(cp);
  if (first == 's' || first == 't' || first == 'm' || first == 'd') return at;
  if (!unicode::Read(text, &at, &cp)) return 0;
  const auto second = unicode::SingleFold(cp);
  if (((first == 'r' || first == 'v') && second == 'e') ||
      (first == 'l' && second == 'l'))
    return at;
  return 0;
}
}  // namespace split

// Match at scalar boundaries, emitting contiguous half-open UTF-8 byte spans.
// The optional word prefix takes priority over punctuation and whitespace.
// Only the Qwen4 pattern includes marks in the word class.
template <class Emit, class Cancelled>
bool SplitNormalized(std::string_view text, bool marks, Emit emit,
                     Cancelled cancelled) {
  auto read = [&](size_t pos) { return split::Read(text, pos, marks); };
  uint32_t scanned = 0;
  size_t start = 0;
  while (start < text.length()) {
    if (cancelled()) return false;
    const auto first = read(start);
    if (first.code < 0) return false;
    const auto second = read(first.end);
    size_t end = first.end;
    const auto contraction =
        first.code == '\'' ? split::Contraction(text, first.end) : 0;
    if (contraction) {
      end = contraction;
    } else if (first.word ||
               (!first.LineBreak() && !first.number && second.word)) {
      for (auto c = second; c.word; c = read(end)) {
        end = c.end;
        if ((++scanned & 4095) == 0 && cancelled()) return false;
      }
    } else if (first.number) {
      // Each Unicode number is a separate piece.
    } else if (first.Symbol() || (first.code == ' ' && second.Symbol())) {
      auto c = second;
      while (c.Symbol()) {
        end = c.end;
        if ((++scanned & 4095) == 0 && cancelled()) return false;
        c = read(end);
      }
      while (c.LineBreak()) {
        end = c.end;
        if ((++scanned & 4095) == 0 && cancelled()) return false;
        c = read(end);
      }
    } else {
      // Greedy whitespace up to the last CR/LF. Without a line break,
      // leave one space for the following alternative before non-space.
      size_t previous = start;
      size_t line = first.LineBreak() ? end : 0;
      for (auto c = second; c.space; c = read(end)) {
        previous = end;
        end = c.end;
        if (c.LineBreak()) line = end;
        if ((++scanned & 4095) == 0 && cancelled()) return false;
      }
      if (line)
        end = line;
      else if (end < text.length() && previous != start)
        end = previous;
    }
    if (!emit(start, end)) return false;
    start = end;
  }
  return true;
}
}  // namespace q4t::text::detail
