// Developer-only reference for the two pinned tokenizer schemas. The engine
// and host tokenizer tests link only the ICU common library.
#include "q4t/text/pretokenizer.h"

#include <unicode/uregex.h>
#include <unicode/unistr.h>

#include <array>
#include <cstdio>
#include <memory>
#include <random>
#include <stdexcept>
#include <string>

namespace {
constexpr char kMain[] =
    R"((?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?[\p{L}\p{M}]+|\p{N}| ?[^\s\p{L}\p{M}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+)";
constexpr char kOther[] =
    R"((?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+)";

void Check(bool ok) {
  if (!ok) throw std::runtime_error("pretokenizer comparison failed");
}

void Compare(bool marks) {
  using q4t::text::detail::SplitNormalized;
  UErrorCode error = U_ZERO_ERROR;
  UParseError parse{};
  icu::UnicodeString subject;
  std::unique_ptr<URegularExpression, decltype(&uregex_close)> reference(
      uregex_openC(marks ? kMain : kOther, 0, &parse, &error), uregex_close);
  Check(U_SUCCESS(error) && reference);
  size_t inputs = 0, spans = 0;
  auto compare = [&](const icu::UnicodeString& text) {
    if (text.isEmpty()) return;
    subject = text;
    uregex_setText(reference.get(), subject.getBuffer(), subject.length(),
                   &error);
    Check(U_SUCCESS(error));
    std::string utf8;
    subject.toUTF8String(utf8);
    size_t position = 0;
    int32_t unit = 0;
    auto emit = [&](size_t start, size_t end) {
      Check(start == position && start < end);
      Check(uregex_findNext(reference.get(), &error));
      int32_t first = uregex_start(reference.get(), 0, &error);
      int32_t last = uregex_end(reference.get(), 0, &error);
      const int32_t begin = unit;
      for (size_t b = start; b < end;) {
        uint32_t cp;
        Check(q4t::text::unicode::Read(utf8, &b, &cp) && b <= end);
        unit += U16_LENGTH(cp);
      }
      if (first != begin || last != unit) {
        std::fprintf(stderr, "input %zu marks=%d range %d-%d expected %d-%d\n",
                     inputs, marks, begin, unit, first, last);
        for (int i = begin; i < text.length() && i < begin + 15; ++i)
          std::fprintf(stderr, "%04x ", text.charAt(i));
        std::fprintf(stderr, "\n");
        return false;
      }
      ++spans;
      position = end;
      return true;
    };
    Check(SplitNormalized(utf8, marks, emit, [] { return false; }));
    Check(position == utf8.size() && unit == text.length() &&
          !uregex_findNext(reference.get(), &error));
    Check(U_SUCCESS(error));
    ++inputs;
  };
  compare(
      icu::UnicodeString::fromUTF8("I'm I'M it's 'ſ 'ﬅ 'ﬆ 'RE 'Ve 't 'LL 'd "
                                   "'lL Python 中文é ぽ ㍑ 🧑‍🎤"
                                   "  !?\r\n\t \n \r\n  a  \v\f\t"));
  // Cover every scalar in a prefix, contraction and number context.
  icu::UnicodeString sample;
  for (UChar32 cp = 0; cp <= 0x10ffff; ++cp) {
    if (cp >= 0xd800 && cp <= 0xdfff) continue;
    sample.append(u' ').append(cp).append(u'a').append(u'1');
    sample.append(u'\'').append(cp).append(u'e').append(u'2');
    if (sample.length() > 4096) {
      compare(sample);
      sample.remove();
    }
  }
  compare(sample);
  constexpr std::array<UChar32, 34> alphabet{
      0,      9,      10,      11,      12,      13,     32,     0x85,  0xa0,
      0x2028, 0x2029, 0x3000,  0x200b,  0x200d,  0xfe0f, 0x301,  0x905, 0x93f,
      0x20dd, 0x4f60, 0x1f4a1, 0x10404, 0x1d7f8, 0x2460, 0x2167, 0x660, '9',
      '\'',   's',    'T',     'R',     'e',     '!',    '-'};
  std::mt19937 rng(1499);
  for (int i = 0; i < 5000; ++i) {
    sample.remove();
    for (int j = 0; j < 120; ++j)
      sample.append(alphabet[rng() % alphabet.size()]);
    compare(sample);
  }
  sample.remove();
  for (int i = 0; i < 65536; ++i) sample.append(UChar32{0x10404});
  std::string long_input;
  sample.toUTF8String(long_input);
  int calls = 0;
  Check(!SplitNormalized(
      long_input, marks, [](size_t, size_t) { return true; },
      [&] { return ++calls == 3; }));
  Check(!SplitNormalized(
      long_input, marks, [](size_t, size_t) { return false; },
      [] { return false; }));
  compare(sample);
  std::printf("marks=%d inputs=%zu spans=%zu scalars=1112064\n", marks, inputs,
              spans);
}
}  // namespace

int main() {
  Compare(true);
  Compare(false);
}
