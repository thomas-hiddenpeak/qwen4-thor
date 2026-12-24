// Word boundaries for Japanese and Korean alignment. UAX #29 revision 43,
// tailored to preserve the word spans of the previous ICU 74.2 implementation.
// Language data, costs and provenance in
// third_party/licenses/unicode/word-break.
#include "word_break.h"

#include <algorithm>
#include <iterator>
#include <limits>
#include <string>
#include <vector>

#include "q4t/text/unicode.h"

namespace q4t::audio::word_break {
namespace {
namespace u = q4t::text::unicode;
using namespace std::string_view_literals;
using Cancel = const std::function<bool()>&;

enum class Word {
  ALetter,
  Double_Quote,
  Extend,
  ExtendNumLet,
  Hangul,
  Hebrew_Letter,
  Ideograph,
  Katakana,
  MidLetter,
  MidNum,
  MidNumLet,
  Numeric,
  Other,
  Single_Quote
};
enum class Script { None, Cjk, Thai, Myanmar, Lao, Khmer };
struct Range {
  uint32_t first;
  Word word;
  Script script;
  bool pictograph = false;
};
struct Mapping {
  uint32_t cp;
  uint32_t expansion[6];
};
#include "word_break_data.inc"

const Range& Class(uint32_t cp) {
  return *std::prev(std::ranges::upper_bound(kClasses, cp, {}, &Range::first));
}

struct Span {
  std::string_view text;
  std::span<const Character> data;
  std::span<uint8_t> before;

  std::string_view Slice(size_t first, size_t end) const {
    size_t start = data[first].first;
    return text.substr(start, data[end - 1].end - start);
  }
  Span Subspan(size_t first, size_t end) const {
    return {text, data.subspan(first, end - first),
            before.subspan(first, end - first)};
  }
};

bool Letter(Word w) { return w == Word::ALetter || w == Word::Hebrew_Letter; }
bool Alnum(Word w) { return Letter(w) || w == Word::Numeric; }
bool KanaHan(Word w) { return w == Word::Ideograph || w == Word::Katakana; }
bool Extensible(Word w) {
  return Alnum(w) || w == Word::Katakana || w == Word::ExtendNumLet;
}

// The aligner only keeps letters, numbers and ASCII apostrophes. Boundaries
// between discarded characters matter only where they connect retained ones.
bool Pair(Word left, Word right, bool adjacent) {
  if (Alnum(left) && Alnum(right)) return true;
  if (left == Word::Hebrew_Letter && right == Word::Single_Quote) return true;
  if (left == Word::ExtendNumLet && Extensible(right)) return true;
  if (right == Word::ExtendNumLet && Extensible(left)) return true;
  if (left == Word::Katakana && right == Word::Katakana) return true;
  return adjacent && ((KanaHan(left) && KanaHan(right)) ||
                      (left == Word::Hangul && right == Word::Hangul));
}
bool Triple(Word left, Word middle, Word right) {
  bool either = middle == Word::Single_Quote || middle == Word::MidNumLet;
  if (Letter(left) && Letter(right)) {
    return either || middle == Word::MidLetter ||
           (left == Word::Hebrew_Letter && right == Word::Hebrew_Letter &&
            middle == Word::Double_Quote);
  }
  return left == Word::Numeric && right == Word::Numeric &&
         (either || middle == Word::MidNum);
}

// Within each byte length, entries are sorted and fixed width. No per-request
// dictionary construction, file lookups, hash collisions or initialization.
std::string_view LowerBound(std::string_view rows, size_t width,
                            std::string_view key) {
  size_t lo = 0, hi = rows.size() / width;
  while (lo < hi) {
    const size_t mid = (lo + hi) / 2;
    if (rows.substr(mid * width, key.size()) < key)
      lo = mid + 1;
    else
      hi = mid;
  }
  return rows.substr(lo * width, width);
}
int Digit(char c) { return c >= 'a' ? c - 'a' + 10 : c - '0'; }
int Cost(std::string_view key) {
  const auto n = key.size();
  const auto row = LowerBound(kCjk[n], n + 2, key);
  if (!row.starts_with(key)) return -1;
  return Digit(row[n]) * 16 + Digit(row[n + 1]);
}

// Search on compatibility-normalized forms, then map each cut to its source
// cluster. No normalized text ever reaches the transcript or offset fields.
struct SearchText {
  std::string bytes;
  std::vector<size_t> offset, source;
  std::vector<bool> katakana;

  bool Prepare(Span s, Cancel cancelled) {
    std::string input, normalized;
    for (size_t i = 0; i < s.data.size();) {
      if (cancelled && cancelled()) return false;
      size_t start = i;
      input.clear();
      do {
        uint32_t c = s.data[i++].value;
        auto entry =
            std::ranges::lower_bound(kCompatibility, c, {}, &Mapping::cp);
        if (entry != std::end(kCompatibility) && entry->cp == c) {
          for (auto d : entry->expansion)
            if (d) u::Append(d, &input);
        } else {
          u::Append(c, &input);
        }
      } while (i < s.data.size() &&
               (s.data[i].value == 0xff9e || s.data[i].value == 0xff9f));
      if (!u::Normalize(input, &normalized, nullptr, cancelled)) return false;
      for (size_t p = 0; p < normalized.size();) {
        offset.push_back(bytes.size() + p);
        source.push_back(start);
        uint32_t c;
        if (!u::Read(normalized, &p, &c)) return false;
        katakana.push_back(c >= 0x30a1 && c <= 0x30fe && c != 0x30fb);
      }
      bytes += normalized;
    }
    offset.push_back(bytes.size());
    return true;
  }
};

bool Japanese(Span s, Cancel cancelled) {
  // Fixed lexical costs and loanword prior from the ICU 74.2 CJK word data.
  static constexpr int kKana[] = {8192, 984, 408, 240, 204, 252, 300, 372, 480};
  SearchText t;
  if (!t.Prepare(s, cancelled)) return false;
  const size_t n = t.source.size();
  std::vector<int> cost(n + 1, std::numeric_limits<int>::max());
  std::vector<size_t> parent(n + 1);
  cost[0] = 0;
  for (size_t i = 0; i < n; ++i) {
    if ((i & 63) == 0 && cancelled && cancelled()) return false;
    // Earlier predecessor wins ties. Every scalar has a finite fallback.
    auto relax = [&](size_t end, int weight) {
      const int total = cost[i] + weight;
      if (total < cost[end]) {
        cost[end] = total;
        parent[end] = i;
      }
    };
    for (size_t j = i + 1; j <= n; ++j) {
      const size_t length = t.offset[j] - t.offset[i];
      if (length >= std::size(kCjk)) break;
      if (kCjk[length].empty() && j != i + 1) continue;
      const int score =
          Cost(std::string_view(t.bytes).substr(t.offset[i], length));
      if (score >= 0)
        relax(j, score);
      else if (j == i + 1)
        relax(j, 255);
    }
    if (t.katakana[i] && (!i || !t.katakana[i - 1])) {
      size_t length = 1;
      while (i + length < n && length < 20 && t.katakana[i + length]) ++length;
      if (length < 20)
        relax(i + length, length < std::size(kKana) ? kKana[length] : 8192);
    }
  }
  for (size_t i = parent[n]; i; i = parent[i])
    if (t.source[i]) s.before[t.source[i]] = 1;
  return true;
}

// A Japanese/Korean transcript can switch scripts inside a single phrase.
// For Southeast Asian text, prefer the longest word with two viable successors.
// Unrecognized fragments attach to short roots until a legal restart.
bool Restart(uint32_t prev, uint32_t next, Script script) {
  if (script == Script::Thai)
    return prev != 0xe31 && (prev < 0xe40 || prev > 0xe44) &&
           ((next >= 0xe01 && next <= 0xe2e) ||
            (next >= 0xe40 && next <= 0xe44));
  if (script == Script::Myanmar) return next >= 0x1000 && next <= 0x102a;
  if (script == Script::Khmer)
    return prev != 0x17d2 && next >= 0x1780 && next <= 0x17b3;
  if (prev >= 0xec0 && prev <= 0xec4) return false;
  return (next >= 0xe81 && next <= 0xeae) || (next >= 0xedc && next <= 0xedd) ||
         (next >= 0xec0 && next <= 0xec4);
}

bool LookAhead(Span s, Script script, std::span<const std::string_view> dict,
               Cancel cancelled) {
  const size_t n = s.data.size();
  if (n < 2 || (script == Script::Thai && n <= 4)) return true;
  std::vector<std::vector<size_t>> ends(n + 1);
  std::vector<bool> prefix(n + 1);
  for (size_t i = 0; i < n; ++i) {
    if ((i & 31) == 0 && cancelled && cancelled()) return false;
    for (size_t j = i + 1; j <= n; ++j) {
      auto key = s.Slice(i, j);
      if (key.size() >= dict.size()) break;
      if (LowerBound(dict[key.size()], key.size(), key) == key)
        ends[i].push_back(j);
    }
    if (ends[i].empty() && i + 3 <= n) {
      // The historical three-scalar prefix probe includes the first
      // mismatch. Two matching scalars followed by any third suffice.
      auto key = s.Slice(i, i + 2);
      for (size_t width = key.size(); width < dict.size(); ++width) {
        if (LowerBound(dict[width], width, key).starts_with(key)) {
          prefix[i] = true;
          break;
        }
      }
    }
  }
  auto choose = [&](size_t i) {
    if (ends[i].empty()) return i;
    size_t selected = ends[i].back();
    for (auto it = ends[i].rbegin(); it != ends[i].rend(); ++it) {
      size_t next = *it;
      if (next == n) return next;
      if (ends[next].empty()) continue;
      selected = next;
      for (size_t end : ends[next])
        if (end == n || !ends[end].empty()) return selected;
    }
    return selected;
  };
  for (size_t i = 0; i < n;) {
    if (cancelled && cancelled()) return false;
    size_t j = choose(i);
    if (j < n && j - i < 3 && ends[j].empty() && (i == j || !prefix[j])) {
      while (++j < n)
        if (!ends[j].empty() &&
            Restart(s.data[j - 1].value, s.data[j].value, script))
          break;
    }
    while (j < n && u::Lookup(s.data[j].value).Has(u::kMark)) ++j;
    if (script == Script::Thai && j < n && ends[j].empty()) {
      if (s.data[j].value == 0xe2f && s.data[j - 1].value != 0xe2f &&
          s.data[j - 1].value != 0xe46)
        ++j;
      if (j < n && s.data[j].value == 0xe46 && s.data[j - 1].value != 0xe46)
        ++j;
    }
    if (j < n) s.before[j] = 1;
    i = j;
  }
  return true;
}

bool Refine(Span s, Script script, Cancel cancelled) {
  if (s.data.size() < 2) return true;
  switch (script) {
    case Script::Cjk:
      return Japanese(s, cancelled);
    case Script::Thai:
      return LookAhead(s, script, kThai, cancelled);
    case Script::Myanmar:
      return LookAhead(s, script, kMyanmar, cancelled);
    case Script::Lao:
      return LookAhead(s, script, kLao, cancelled);
    case Script::Khmer:
      return LookAhead(s, script, kKhmer, cancelled);
    case Script::None:
      return true;
  }
  return false;
}
}  // namespace

bool Boundaries(std::string_view text, std::span<const Character> characters,
                std::span<uint8_t> before, Cancel cancelled) {
  Span s{text, characters, before};
  std::fill(before.begin(), before.end(), 0);
  Word prior = Word::Other, previous = Word::Other;
  size_t last = 0;
  std::vector<Script> dictionary;
  dictionary.reserve(characters.size());
  for (size_t i = 0; i < characters.size(); ++i) {
    if ((i & 63) == 0 && cancelled && cancelled()) return false;
    const auto& c = Class(characters[i].value);
    // Halfwidth voicing marks extend an active Kana range. They cannot
    // start a dictionary search after punctuation or a different mark.
    bool orphan = c.script == Script::Cjk && c.word == Word::Extend &&
                  (!i || dictionary.back() != Script::Cjk);
    dictionary.push_back(orphan ? Script::None : c.script);
    if (c.word == Word::Extend) continue;
    // WB3c precedes the usual ignore rule. Even a discarded symbol can
    // join the next letter to the word before an adjacent ZWJ.
    const bool joined = c.pictograph && i && characters[i - 1].value == 0x200d;
    if (Triple(prior, previous, c.word))
      before[last] = 0;
    else
      before[i] = !joined && !Pair(previous, c.word, i == last + 1);
    prior = previous;
    previous = c.word;
    last = i;
  }
  for (size_t i = 0; i < characters.size();) {
    const auto script = dictionary[i];
    size_t end = i + 1;
    while (end < characters.size() && !before[end] && dictionary[end] == script)
      ++end;
    if (!Refine(s.Subspan(i, end), script, cancelled)) return false;
    i = end;
  }
  return true;
}
}  // namespace q4t::audio::word_break
