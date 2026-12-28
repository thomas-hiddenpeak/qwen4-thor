#include "q4t/text/unicode.h"

#include <string>
#include <vector>

#include "q4t/test.h"

namespace {
namespace u = q4t::text::unicode;

Q4T_TEST(native_unicode_rejects_invalid_scalar_encodings) {
  for (auto text :
       {"\x80", "\xc0\x80", "\xe0\x80\x80", "\xed\xa0\x80", "\xf0\x80\x80\x80",
        "\xf4\x90\x80\x80", "\xf7\xbf\xbf\xbf", "\xf0\x9f\x98", "\xe1!"}) {
    size_t at = 0;
    uint32_t cp;
    Q4T_CHECK(!u::Read(text, &at, &cp) && at == 0);
    std::string normal;
    Q4T_CHECK(!u::Normalize(text, &normal));
  }
  std::string high;
  u::Append(0x10ffff, &high);
  size_t at = 0;
  uint32_t cp;
  Q4T_CHECK(u::Read(high, &at, &cp) && at == 4 && cp == 0x10ffff);
  return true;
}

Q4T_TEST(native_unicode_owns_changed_spans_and_preserves_utf8_offsets) {
  std::string normal;
  std::vector<u::Edit> edits;
  Q4T_CHECK(u::Normalize("Ą\u0344e\u0301각\u0344", &normal, &edits));
  Q4T_CHECK(normal == "Ą\u0308\u0301é각\u0308\u0301");
  Q4T_CHECK(edits.size() == 4);
  const u::Edit expected[] = {
      {2, 4, 2, 6}, {4, 7, 6, 8}, {7, 16, 8, 11}, {16, 18, 11, 15}};
  for (size_t i = 0; i < edits.size(); ++i) {
    Q4T_CHECK(edits[i].source == expected[i].source);
    Q4T_CHECK(edits[i].source_end == expected[i].source_end);
    Q4T_CHECK(edits[i].destination == expected[i].destination);
    Q4T_CHECK(edits[i].end == expected[i].end);
  }
  std::string repeated;
  Q4T_CHECK(u::Normalize(normal, &repeated, &edits));
  Q4T_CHECK(normal == repeated && edits.empty());
  return true;
}

Q4T_TEST(native_unicode_orders_long_mark_runs_and_honors_cancellation) {
  std::string input = "!";
  for (int i = 0; i < 65536; ++i) input += "\u0315\u0327";
  std::string normal;
  int calls = 0;
  Q4T_CHECK(
      !u::Normalize(input, &normal, nullptr, [&] { return ++calls == 3; }));
  Q4T_CHECK(calls == 3);
  Q4T_CHECK(u::Normalize(input, &normal));
  std::string expected = "!";
  for (int i = 0; i < 65536; ++i) expected += "\u0327";
  for (int i = 0; i < 65536; ++i) expected += "\u0315";
  Q4T_CHECK(normal == expected);
  return true;
}

Q4T_TEST(native_unicode_fold_expands_without_dropping_marks) {
  std::string folded;
  for (auto cp : {0x00df, 0x0130, 0xfb03, 0x017f}) u::Fold(cp, &folded);
  Q4T_CHECK(folded == "ssi\u0307ffis");
  Q4T_CHECK(u::SingleFold(0x017f) == 's');
  Q4T_CHECK(u::SingleFold(0x00df) == 0x00df);
  return true;
}
}  // namespace
