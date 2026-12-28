// Optional developer oracle. Compare the native path to Unicode 15.1 and
// the historical ICU common library, including fine edit spans used by echo.
#include "q4t/text/unicode.h"

#include <unicode/bytestream.h>
#include <unicode/edits.h>
#include <unicode/normalizer2.h>
#include <unicode/uchar.h>
#include <unicode/unistr.h>

#include <array>
#include <fstream>
#include <iostream>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>

namespace {
namespace u = q4t::text::unicode;
void Check(bool ok) {
  if (!ok) throw std::runtime_error("Unicode comparison failed");
}
std::string Decode(std::string text) {
  std::istringstream in(text);
  std::string result;
  uint32_t cp;
  while (in >> std::hex >> cp) u::Append(cp, &result);
  return result;
}
struct Comparison {
  UErrorCode error = U_ZERO_ERROR;
  const icu::Normalizer2* oracle = icu::Normalizer2::getNFCInstance(error);
  size_t total = 0, failures = 0;
  std::string Compare(const std::string& input) {
    icu::Edits edits;
    std::string original, actual;
    icu::StringByteSink<std::string> sink(&original);
    oracle->normalizeUTF8(0, input, sink, &edits, error);
    std::vector<u::Edit> changes;
    Check(u::Normalize(input, &actual, &changes).ok());
    Check(U_SUCCESS(error) && original == actual);
    auto it = edits.getFineIterator();
    size_t next = 0;
    bool ok = true;
    while (it.next(error)) {
      if (!it.hasChange()) continue;
      if (next >= changes.size()) {
        ok = false;
        break;
      }
      auto [source, source_end, start, end] = changes[next++];
      if (source_end != source + it.oldLength() ||
          source != size_t(it.sourceIndex()) ||
          start != size_t(it.destinationIndex()) ||
          end != start + it.newLength())
        ok = false;
    }
    if (!ok || next != changes.size()) {
      if (++failures <= 8) {
        std::cerr << "edit mismatch ";
        uint32_t cp;
        for (size_t at = 0; u::Read(input, &at, &cp);)
          std::cerr << std::hex << cp << ' ';
        std::cerr << std::dec << "native ";
        for (auto e : changes)
          std::cerr << e.source << ':' << e.destination << ':' << e.end << " ";
        auto ref = edits.getFineIterator();
        std::cerr << "prior ";
        while (ref.next(error))
          if (ref.hasChange())
            std::cerr << ref.sourceIndex() << ':' << ref.destinationIndex()
                      << ':' << ref.newLength() << ' ';
        std::cerr << "\n";
      }
    }
    ++total;
    return actual;
  }
};
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 1;
  std::ifstream input(argv[1]);
  std::string line;
  Comparison test;
  Check(input && test.oracle);
  size_t rows = 0;
  while (std::getline(input, line)) {
    if (line.empty() || line[0] == '@' || line[0] == '#') continue;
    std::istringstream data(line);
    std::array<std::string, 5> forms;
    for (auto& form : forms) {
      Check(bool(std::getline(data, form, ';')));
      form = Decode(form);
    }
    for (size_t j = 0; j < 5; ++j)
      Check(test.Compare(forms[j]) == forms[j < 3 ? 1 : 3]);
    ++rows;
  }
  Check(rows == 19074);
  std::cerr << "rows=" << rows << " edits=" << test.failures << "\n";
  int left = 0, right = 0;
  for (UChar32 cp = 0; cp <= 0x10ffff; ++cp) {
    if (cp >= 0xd800 && cp <= 0xdfff) continue;
    auto p = u::Lookup(cp);
    if (p.Has(u::kJoinsLeft) == test.oracle->hasBoundaryBefore(cp)) ++left;
    if (p.Has(u::kJoinsRight) == test.oracle->hasBoundaryAfter(cp)) {
      if (++right <= 6)
        std::cerr << "right=" << std::hex << cp << std::dec << '\n';
    }
    const auto mask = U_GET_GC_MASK(cp);
    Check(p.Has(u::kLetter) == bool(mask & U_GC_L_MASK));
    Check(p.Has(u::kMark) == bool(mask & U_GC_M_MASK));
    Check(p.Has(u::kNumber) == bool(mask & U_GC_N_MASK));
    Check(p.Has(u::kDecimal | u::kLetter) == bool(u_isalnum(cp)));
    Check(p.Has(u::kSpace) == bool(u_isUWhiteSpace(cp)));
    Check(p.Has(u::kPunctuation) == bool(u_ispunct(cp)));
    Check(p.Has(u::kHidden) == bool(mask & (U_GC_CC_MASK | U_GC_CF_MASK)));
    Check(p.combining == u_getCombiningClass(cp));
    std::string folded, expected, one;
    u::Fold(cp, &folded);
    icu::UnicodeString(cp).foldCase().toUTF8String(expected);
    Check(folded == expected);
    u::Append(cp, &one);
    test.Compare(one);
    test.Compare(one + "\u0344");
    test.Compare("e" + one + "\u0301\u0327");
  }
  std::cerr << "left=" << left << " right=" << right
            << " edits=" << test.failures << '\n';
  constexpr uint32_t alphabet[] = {
      0,       1,      32,     'A',    'e',    '!',    'x',     'y',
      'H',     0xe9,   0x300,  0x301,  0x302,  0x327,  0x315,   0x335,
      0x340,   0x344,  0x212b, 0x958,  0x93c,  0x1112, 0x1100,  0x1161,
      0x1162,  0x11a8, 0x11ae, 0xac00, 0xac01, 0x325,  0x5c1,   0x1f4a1,
      0x10404, 0x116b, 0x11b4, 0xb47,  0xb3e,  0x9be,  0x1d160, 0x9c7};
  std::mt19937 rng(1501);
  for (int j = 0; j < 100000; ++j) {
    std::string in;
    for (int k = 0; k < 16; ++k)
      u::Append(alphabet[rng() % std::size(alphabet)], &in);
    test.Compare(in);
  }
  std::cout << "cases=" << test.total << " edit_failures=" << test.failures
            << '\n';
  return left || right || test.failures ? 2 : 0;
}
