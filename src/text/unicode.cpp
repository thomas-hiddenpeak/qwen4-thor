#include "q4t/text/unicode.h"

#include <algorithm>
#include <iterator>
#include <utility>

namespace q4t::text::unicode {
namespace {
struct Range {
  uint32_t start;
  Properties properties;
};
struct Mapping {
  uint32_t from, first, second, third;
};
struct Pair {
  uint32_t first, second, result;
};

#include "q4t/text/unicode_data.h"

constexpr uint32_t kS = 0xac00, kL = 0x1100, kV = 0x1161, kT = 0x11a7;
constexpr uint32_t kVowels = 21, kTails = 28, kBlock = kVowels * kTails;
bool Syllable(uint32_t cp) { return cp - kS < 19 * kBlock; }
bool OpenSyllable(uint32_t cp) {
  return Syllable(cp) && (cp - kS) % kTails == 0;
}

const Mapping& Find(const auto& table, uint32_t cp) {
  // The property bit and its mapping come from the same generated input.
  return *std::ranges::lower_bound(table, cp, {}, &Mapping::from);
}

uint32_t Join(uint32_t first, uint32_t second) {
  if (first - kL < 19 && second - kV < kVowels)
    return kS + ((first - kL) * kVowels + (second - kV)) * kTails;
  if (OpenSyllable(first) && second - kT - 1 < kTails - 1)
    return first + second - kT;
  const auto key = std::pair(first, second);
  auto pair = std::ranges::lower_bound(kPairs, key, {}, [](const Pair& p) {
    return std::pair(p.first, p.second);
  });
  if (pair == std::end(kPairs) || pair->first != first ||
      pair->second != second)
    return 0;
  return pair->result;
}

struct Atom {
  uint32_t cp;
  uint8_t cc;
};

class Segment {
 public:
  void Decompose(uint32_t cp, Properties p) {
    if (Syllable(cp)) {
      const auto index = cp - kS;
      atoms_.push_back({kL + index / kBlock, 0});
      atoms_.push_back({kV + (index % kBlock) / kTails, 0});
      if (index % kTails) atoms_.push_back({kT + index % kTails, 0});
    } else if (p.Has(kDecomposition)) {
      const auto& row = Find(kDecompose, cp);
      Decompose(row.first, Lookup(row.first));
      if (row.second) Decompose(row.second, Lookup(row.second));
    } else {
      atoms_.push_back({cp, p.combining});
    }
  }

  void Emit(std::string* output) {
    // Stable canonical ordering never crosses a starter. Sort only disordered
    // runs, avoiding quadratic insertion for long inputs of combining marks.
    for (size_t at = 0; at < atoms_.size();) {
      if (!atoms_[at].cc) {
        ++at;
        continue;
      }
      size_t begin = at++;
      bool ordered = true;
      while (at < atoms_.size() && atoms_[at].cc) {
        if (atoms_[at - 1].cc > atoms_[at].cc) ordered = false;
        ++at;
      }
      if (!ordered)
        std::stable_sort(atoms_.begin() + begin, atoms_.begin() + at,
                         [](Atom a, Atom b) { return a.cc < b.cc; });
    }
    size_t starter = std::string::npos, used = 0;
    uint8_t last = 0;
    for (auto atom : atoms_) {
      // Only retained intervening characters can block a composition.
      if (starter != std::string::npos && (last == 0 || last < atom.cc)) {
        auto joined = Join(atoms_[starter].cp, atom.cp);
        if (joined) {
          atoms_[starter].cp = joined;
          continue;
        }
      }
      if (!atom.cc) starter = used;
      atoms_[used++] = atom;
      last = atom.cc;
    }
    for (size_t i = 0; i < used; ++i) Append(atoms_[i].cp, output);
    atoms_.clear();
  }

 private:
  std::vector<Atom> atoms_;
};
}  // namespace

Properties Lookup(uint32_t cp) {
  if (cp < 128) return kProperties[cp].properties;
  auto p = (std::ranges::upper_bound(kProperties, cp, {}, &Range::start) - 1)
               ->properties;
  if (OpenSyllable(cp)) p.flags |= kJoinsRight;
  return p;
}

void Append(uint32_t cp, std::string* output) {
  if (cp < 0x80) {
    output->push_back(static_cast<char>(cp));
    return;
  }
  if (cp < 0x800) {
    output->push_back(static_cast<char>(0xc0 | (cp >> 6)));
  } else {
    if (cp < 0x10000) {
      output->push_back(static_cast<char>(0xe0 | (cp >> 12)));
    } else {
      output->push_back(static_cast<char>(0xf0 | (cp >> 18)));
      output->push_back(static_cast<char>(0x80 | ((cp >> 12) & 63)));
    }
    output->push_back(static_cast<char>(0x80 | ((cp >> 6) & 63)));
  }
  output->push_back(static_cast<char>(0x80 | (cp & 63)));
}

uint32_t SingleFold(uint32_t cp) {
  if (!Lookup(cp).Has(kCaseFold)) return cp;
  const auto& m = Find(kFold, cp);
  return m.second ? cp : m.first;
}

void Fold(uint32_t cp, std::string* output) {
  if (!Lookup(cp).Has(kCaseFold)) {
    Append(cp, output);
    return;
  }
  const auto& m = Find(kFold, cp);
  Append(m.first, output);
  if (m.second) Append(m.second, output);
  if (m.third) Append(m.third, output);
}

Status Normalize(std::string_view input, std::string* output,
                 std::vector<Edit>* edits,
                 const std::function<bool()>& cancelled) {
  output->clear();
  if (edits) edits->clear();
  output->reserve(input.size());
  Segment segment;
  size_t begin = 0, at = 0, copied = 0, steps = 0;
  uint32_t first = 0, hangul = 0;
  Properties prior{};
  bool multiple = false;
  auto flush = [&](size_t end) {
    if (begin == end) return;
    if (multiple || prior.Has(kNotNormalized)) {
      output->append(input.substr(copied, begin - copied));
      const size_t destination = output->size();
      if (!multiple) segment.Decompose(first, prior);
      segment.Emit(output);
      if (edits && std::string_view(*output).substr(destination) !=
                       input.substr(begin, end - begin))
        edits->push_back({begin, end, destination, output->size()});
      copied = end;
    }
    multiple = false;
    begin = end;
  };
  while (at < input.size()) {
    if ((++steps & 4095) == 0 && cancelled && cancelled())
      return Status::Fail("encoding cancelled");
    const auto start = at;
    uint32_t cp;
    if (!Read(input, &at, &cp)) return Status::Fail("input is not valid UTF-8");
    auto p = Lookup(cp);
    if (!prior.Has(kJoinsRight) || !p.Has(kJoinsLeft)) flush(start);
    if (begin == start) {
      first = cp;
      hangul = cp;
    } else {
      if (!multiple) segment.Decompose(first, prior);
      multiple = true;
      segment.Decompose(cp, p);
      if (hangul - kL < 19 || OpenSyllable(hangul)) {
        hangul = Join(hangul, cp);
        // A finished Hangul syllable is an edit boundary even if the next
        // scalar has a nonzero combining class.
        if (Syllable(hangul) && !OpenSyllable(hangul)) flush(at);
      }
    }
    prior = p;
  }
  flush(at);
  output->append(input.substr(copied));
  return {};
}

// Decode a single UTF-8 code point at `offset`, advancing `offset`.
bool Read(std::string_view input, std::size_t* offset,
          std::uint32_t* codepoint) {
  const std::size_t start = *offset;
  if (start >= input.size()) return false;
  const unsigned char* b =
      reinterpret_cast<const unsigned char*>(input.data() + start);
  auto cont = [&](std::size_t i) -> bool {
    return start + i < input.size() && (b[i] & 0xC0) == 0x80;
  };
  std::uint32_t cp = 0;
  std::size_t len = 0;
  if (b[0] < 0x80) {
    cp = b[0];
    len = 1;
  } else if ((b[0] & 0xE0) == 0xC0 && cont(1)) {
    cp = ((b[0] & 0x1F) << 6) | (b[1] & 0x3F);
    len = 2;
  } else if ((b[0] & 0xF0) == 0xE0 && cont(1) && cont(2)) {
    cp = ((b[0] & 0x0F) << 12) | ((b[1] & 0x3F) << 6) | (b[2] & 0x3F);
    len = 3;
  } else if ((b[0] & 0xF8) == 0xF0 && cont(1) && cont(2) && cont(3)) {
    cp = ((b[0] & 0x07) << 18) | ((b[1] & 0x3F) << 12) | ((b[2] & 0x3F) << 6) |
         (b[3] & 0x3F);
    len = 4;
  } else {
    return false;
  }
  // Reject overlong encodings and surrogates.
  if (len == 2 && cp < 0x80) return false;
  if (len == 3 && cp < 0x800) return false;
  if (len == 4 && cp < 0x10000) return false;
  if (cp > 0x10ffff || (cp >= 0xD800 && cp <= 0xDFFF)) return false;
  *codepoint = cp;
  *offset = start + len;
  return true;
}

}  // namespace q4t::text::unicode
