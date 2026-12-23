// Ordered matching for the two split patterns pinned in tokenizer.cpp.
// NFC and Unicode properties use ICU's common library. No regex object or
// subject buffer is shared across calls.
#pragma once

#include <unicode/uchar.h>
#include <unicode/unistr.h>

#include <cstdint>

namespace q4t::text::detail {
namespace split {
struct Scalar {
  UChar32 code;
  int32_t end;
  bool word, number, space;

  bool LineBreak() const { return code == '\r' || code == '\n'; }
  bool Symbol() const { return code >= 0 && !word && !number && !space; }
};

inline Scalar Read(const icu::UnicodeString& text, int32_t pos, bool marks) {
  if (pos == text.length()) return {-1, pos, false, false, false};
  const auto cp = text.char32At(pos);
  const auto mask = U_GET_GC_MASK(cp);
  return {cp, pos + U16_LENGTH(cp),
          (mask & (U_GC_L_MASK | (marks ? U_GC_M_MASK : 0))) != 0,
          (mask & U_GC_N_MASK) != 0, u_isUWhiteSpace(cp) != 0};
}

inline int32_t Contraction(const icu::UnicodeString& text, int32_t at) {
  if (at >= text.length()) return 0;
  const auto cp = text.char32At(at);
  const auto first = u_foldCase(cp, U_FOLD_CASE_DEFAULT);
  at += U16_LENGTH(cp);
  if (first == 's' || first == 't' || first == 'm' || first == 'd') return at;
  if (at >= text.length()) return 0;
  const auto next = text.char32At(at);
  const auto second = u_foldCase(next, U_FOLD_CASE_DEFAULT);
  if (((first == 'r' || first == 'v') && second == 'e') ||
      (first == 'l' && second == 'l'))
    return at + U16_LENGTH(next);
  return 0;
}
}  // namespace split

// Match at scalar boundaries, emitting contiguous half-open UTF-16 spans.
// The optional word prefix takes priority over punctuation and whitespace.
// Only the Qwen4 pattern includes marks in the word class.
template <class Emit, class Cancelled>
bool SplitNormalized(const icu::UnicodeString& text, bool marks, Emit emit,
                     Cancelled cancelled) {
  auto read = [&](int32_t pos) { return split::Read(text, pos, marks); };
  uint32_t scanned = 0;
  int32_t start = 0;
  while (start < text.length()) {
    if (cancelled()) return false;
    const auto first = read(start);
    const auto second = read(first.end);
    int32_t end = first.end;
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
      int32_t previous = start;
      int32_t line = first.LineBreak() ? end : 0;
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
