// Word alignment and the score follow the previous q4t English METEOR worker.
// The lexicon is a fixed Princeton WordNet 3.0 table with its license embedded.
#include "eval_meteor.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <span>
#include <stdexcept>
#include <unordered_set>
#include <vector>

#include "q4t/text/unicode.h"

namespace q4t::server::meteor {
namespace {
namespace u = text::unicode;
using Word = std::u32string;
using Words = std::vector<Word>;
struct Mapping {
  uint32_t from, first, second, third;
};
struct CaseRange {
  uint32_t start, flags;
};
#include "meteor_lower.h"

unsigned Case(uint32_t cp) {
  auto it = std::ranges::upper_bound(kCaseRanges, cp, {}, &CaseRange::start);
  return std::prev(it)->flags;
}
bool FollowedByCased(std::u32string_view after) {
  for (const auto c : after) {
    const auto flags = Case(c);
    if (!(flags & 1)) return flags & 2;
  }
  return false;
}

bool Split(std::string_view text, Words& out, uint64_t& chars) {
  Word word;
  const auto flush = [&] {
    if (word.empty()) return true;
    if (out.size() == 65536) return false;
    out.push_back(Lower(word));
    word.clear();
    return out.back().size() <= 256;
  };
  for (size_t at = 0; at < text.size();) {
    uint32_t c;
    if (!u::Read(text, &at, &c)) throw std::invalid_argument("invalid UTF-8");
    ++chars;
    if (u::Lookup(c).Has(u::kSpace) || (c >= 0x1c && c <= 0x1f)) {
      if (!flush()) return false;
    } else if (word.size() == 256) {
      return false;
    } else {
      word += c;
    }
  }
  return flush();
}

using Ids = std::unordered_set<unsigned>;
using Rule = std::pair<std::string_view, std::string_view>;
constexpr Rule nouns[] = {{"s", ""},      {"ses", "s"},   {"ves", "f"},
                          {"xes", "x"},   {"zes", "z"},   {"ches", "ch"},
                          {"shes", "sh"}, {"men", "man"}, {"ies", "y"}};
constexpr Rule verbs[] = {{"s", ""},   {"ies", "y"}, {"es", "e"},  {"es", ""},
                          {"ed", "e"}, {"ed", ""},   {"ing", "e"}, {"ing", ""}};
constexpr Rule adjectives[] = {
    {"er", ""}, {"est", ""}, {"er", "e"}, {"est", "e"}};
constexpr std::array<std::span<const Rule>, 4> rules{nouns, verbs, adjectives,
                                                     std::span<const Rule>{}};

// Only the exact table checked by UnpackLexicon() reaches these offsets.
class Lexicon {
 public:
  unsigned Find(std::string_view key) const {
    unsigned lo = 0, hi = count_;
    while (lo < hi) {
      const unsigned mid = (lo + hi) / 2;
      auto w = Name(mid);
      if (w == key) return mid;
      if (w < key)
        lo = mid + 1;
      else
        hi = mid;
    }
    return count_;
  }

  Ids Synonyms(const std::string& word) const {
    const auto id = Find(word);
    Ids results;
    for (unsigned pos = 0; pos < rules.size(); ++pos) {
      auto include = [&](unsigned base) {
        Each(base, pos, [&](unsigned member) { results.insert(member); });
      };
      include(id);
      if (Each(id, pos + 4, include)) continue;
      for (auto [suffix, ending] : rules[pos]) {
        if (!word.ends_with(suffix)) continue;
        auto form = word.substr(0, word.size() - suffix.size());
        form.append(ending);
        include(Find(form));
      }
    }
    return results;
  }

 private:
  unsigned Get(size_t at) const {
    unsigned v = 0;
    for (int i = 3; i >= 0; --i)
      v = (v << 8) | static_cast<unsigned char>(raw_.at(at + i));
    return v;
  }
  std::string_view Name(unsigned id) const {
    const auto start = Get(offsets_ + 4 * id);
    const auto end = Get(offsets_ + 4 * id + 4);
    return std::string_view(raw_).substr(names_ + start, end - start);
  }
  bool Each(unsigned id, unsigned column, auto visit) const {
    if (id == count_) return false;
    const auto group = Get(matrix_ + 32 * id + 4 * column);
    const auto start = Get(groups_ + 4 * group),
               end = Get(groups_ + 4 * group + 4);
    for (auto i = start; i < end; ++i) visit(Get(members_ + 4 * i));
    return start < end;
  }
  const std::string raw_ = UnpackLexicon();
  const unsigned count_ = Get(8);
  const size_t offsets_ = 28 + Get(24), names_ = offsets_ + 4 * (count_ + 1);
  const size_t matrix_ = names_ + Get(12), groups_ = matrix_ + 32 * count_;
  const size_t members_ = groups_ + 4 * (Get(16) + 1);
};

std::string Utf8(const Word& word) {
  std::string encoded;
  for (char32_t c : word) u::Append(c, &encoded);
  return encoded;
}
}  // namespace

Word Lower(std::u32string_view text) {
  bool preceded = false;
  Word output;
  for (size_t i = 0; i < text.size(); ++i) {
    auto c = text[i];
    if (c == 0x3a3 && preceded && !FollowedByCased(text.substr(i + 1))) {
      output += 0x3c2;
    } else {
      const auto it = std::ranges::lower_bound(kLower, c, {}, &Mapping::from);
      if (it == std::end(kLower) || it->from != c)
        output += c;
      else {
        output += it->first;
        if (it->second) output += it->second;
        if (it->third) output += it->third;
      }
    }
    auto flags = Case(c);
    if (!(flags & 1)) preceded = (flags & 2) != 0;
  }
  return output;
}

Result Grade(std::string_view input, std::string_view reference,
             uint64_t budget) {
  Words left, right;
  uint64_t cost = 0;
  if (!Split(input, left, cost) || !Split(reference, right, cost)) return {};
  const uint64_t m = left.size(), n = right.size();
  cost += 3 * m * n + 64 * (m + n);
  if (cost > budget) return {};
  if (!m || !n) return {false, cost, 0};
  std::vector<int> positions(m, -1);
  std::vector<bool> used(n);
  size_t matches = 0;
  // Match backwards and keep earlier passes frozen, including duplicate words.
  auto align = [&](const Lexicon* table) {
    std::vector<unsigned> ids;
    if (table)
      for (const auto& w : right) ids.push_back(table->Find(Utf8(w)));
    for (size_t i = m; i--;) {
      if (positions[i] >= 0) continue;
      Ids synonyms;
      if (table) synonyms = table->Synonyms(Utf8(left[i]));
      for (size_t j = n; j--;) {
        if (used[j]) continue;
        if (left[i] == right[j] || (table && synonyms.contains(ids[j]))) {
          positions[i] = static_cast<int>(j);
          used[j] = true;
          ++matches;
          break;
        }
      }
    }
  };
  align(nullptr);
  if (matches < std::min(m, n)) {
    for (size_t i = 0; i < m; ++i)
      if (positions[i] < 0) left[i] = Stem(std::move(left[i]));
    for (size_t j = 0; j < n; ++j)
      if (!used[j]) right[j] = Stem(std::move(right[j]));
    align(nullptr);
    if (matches < std::min(m, n)) {
      static const Lexicon table;
      align(&table);
    }
  }
  if (!matches) return {false, cost, 0};
  unsigned chunks = 0;
  int previous = -1;
  for (int p : positions) {
    if (p >= 0 && (previous < 0 || p != previous + 1)) ++chunks;
    previous = p;
  }
  double count = static_cast<double>(matches);
  const double precision = count / m, recall = count / n;
  const double weighted =
      precision * recall / (0.9 * precision + (1.0 - 0.9) * recall);
  return {false, cost, weighted * (1.0 - 0.5 * std::pow(chunks / count, 3.0))};
}
}  // namespace q4t::server::meteor
