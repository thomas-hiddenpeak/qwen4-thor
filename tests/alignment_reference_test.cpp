// Optional differential test against the retired ICU 74 word iterator.
// The default host tests and production engine do not include ICU.
#include <unicode/ubrk.h>
#include <unicode/uchar.h>
#include <unicode/utext.h>

#include <algorithm>
#include <fstream>
#include <iostream>
#include <memory>
#include <random>
#include <sstream>
#include <stdexcept>

#include "q4t/audio/aligner_postprocess.h"
#include "q4t/text/unicode.h"

namespace {
using namespace q4t::audio;
namespace u = q4t::text::unicode;

std::vector<AlignerWord> Reference(std::string_view text,
                                   const char* language) {
  UErrorCode error = U_ZERO_ERROR;
  std::unique_ptr<UBreakIterator, decltype(&ubrk_close)> iterator(
      ubrk_open(UBRK_WORD, language, nullptr, 0, &error), &ubrk_close);
  UText source = UTEXT_INITIALIZER;
  utext_openUTF8(&source, text.data(), text.size(), &error);
  if (U_SUCCESS(error)) ubrk_setUText(iterator.get(), &source, &error);
  utext_close(&source);
  if (U_FAILURE(error)) throw std::runtime_error("iterator unavailable");
  std::vector<AlignerWord> words;
  size_t at = ubrk_first(iterator.get());
  for (auto end = ubrk_next(iterator.get()); end != UBRK_DONE;
       end = ubrk_next(iterator.get())) {
    AlignerWord word;
    while (at < static_cast<size_t>(end)) {
      uint32_t cp;
      size_t start = at;
      if (!u::Read(text, &at, &cp)) throw std::runtime_error("input UTF-8");
      if (cp != '\'' && !(U_GET_GC_MASK(cp) & (U_GC_L_MASK | U_GC_N_MASK)))
        continue;
      if (word.text.empty()) word.source_begin = start;
      word.source_end = at;
      word.text += text.substr(start, at - start);
    }
    if (!word.text.empty()) words.push_back(std::move(word));
  }
  return words;
}

bool Same(const AlignerWord& a, const AlignerWord& b) {
  return a.text == b.text && a.source_begin == b.source_begin &&
         a.source_end == b.source_end;
}
void Print(const std::vector<AlignerWord>& words) {
  for (const auto& w : words)
    std::cerr << " " << w.text << "[" << w.source_begin << "," << w.source_end
              << "]";
  std::cerr << "\n";
}
struct Batch {
  size_t inputs = 0, words = 0, differences = 0;
  void Check(const std::string& input) {
    auto language = inputs++ % 2 ? "ko" : "ja";
    const auto expected = Reference(input, language);
    std::vector<AlignerWord> actual;
    if (!SplitAlignerWords(input, language, {}, &actual))
      throw std::runtime_error("native split failed");
    words += expected.size();
    if (!std::ranges::equal(expected, actual, Same) && ++differences <= 10) {
      std::cerr << language << " " << input << "\n";
      Print(expected);
      Print(actual);
    }
  }
  bool Report(const std::string& name) const {
    std::cout << name << " inputs=" << inputs << " words=" << words
              << " differences=" << differences << std::endl;
    return inputs > 0 && differences == 0;
  }
};
}  // namespace

// Run once per mark in a fresh process. The old device iterator loads its
// CJK dictionary only on encountering a character with a specific script.
// Native segmentation must be stable on both sides of that transition.
int CheckFirstUse(std::string mark) {
  if (mark != "ー" && mark != "ｰ") return 2;
  std::string input = mark + "東京大学";
  const std::vector<AlignerWord> expected{
      {mark, 0, 3}, {"東京", 3, 9}, {"大学", 9, 15}};
  std::vector<AlignerWord> first, again;
  if (!SplitAlignerWords(input, "ja", {}, &first)) return 1;
  auto cold = Reference(input, "ja");
  Reference("東京", "ja");
  auto warm = Reference(input, "ja");
  if (!SplitAlignerWords(input, "ja", {}, &again)) return 1;
  std::cout << mark << " cold=" << cold.size() << " warm=" << warm.size()
            << " first=" << first.size() << " again=" << again.size() << "\n";
  const std::vector<AlignerWord> initial{{mark + "東京", 0, 9},
                                         {"大学", 9, 15}};
  return std::ranges::equal(cold, initial, Same) &&
                 std::ranges::equal(warm, expected, Same) &&
                 std::ranges::equal(first, expected, Same) &&
                 std::ranges::equal(again, expected, Same)
             ? 0
             : 1;
}

int main(int argc, char** argv) {
  if (argc != 3 || U_ICU_VERSION_MAJOR_NUM != 74) return 2;
  if (std::string_view(argv[1]) == "--first-use") return CheckFirstUse(argv[2]);
  std::string dir = std::string(argv[1]) + "/";
  bool ok = true;
  std::mt19937 gen(1505);
  for (auto name :
       {"cjdict", "thaidict", "burmesedict", "laodict", "khmerdict"}) {
    std::ifstream in(dir + name + ".txt");
    Batch raw, phrases;
    std::vector<std::string> keys;
    std::string line;
    while (std::getline(in, line)) {
      if (line.starts_with("\xef\xbb\xbf")) line.erase(0, 3);
      std::istringstream row(line.substr(0, line.find('#')));
      std::string key;
      if (!(row >> key)) continue;
      raw.Check(key);
      keys.push_back(key);
    }
    if (!in.eof() || keys.empty()) return 2;
    ok &= raw.Report(name);
    for (int i = 0; i < 10000; ++i) {
      std::string phrase;
      for (int j = 0; j < 4; ++j) phrase += keys[gen() % keys.size()];
      phrases.Check(phrase);
    }
    ok &= phrases.Report(std::string(name) + "-joined");
  }
  std::ifstream tests(argv[2]);
  std::string line;
  Batch unicode;
  while (std::getline(tests, line)) {
    std::istringstream row(line.substr(0, line.find('#')));
    std::string text, code;
    while (row >> code) {
      if (code == "×" || code == "÷") continue;
      u::Append(std::stoul(code, nullptr, 16), &text);
    }
    if (!text.empty()) unicode.Check(text);
  }
  if (!tests.eof() || unicode.inputs != 1826) return 2;
  ok &= unicode.Report("unicode");
  Batch mixed;
  const std::vector<std::string> pieces{
      "昨日",   "中文",   "日本語",   "한글",    "가",       "아",
      "ﾊﾟ",     "ｶﾞ",     "シ",       "ひら",    "東京",     "します",
      "毎日",   "バス",   "タクシー", "ー",      "カ\u3099", "練",
      "𠮷",     "abc",    "가",      "ㅈ",      "13",       "９",
      "42",     "א",      "ה",        "é",       "e\u0301",  ".",
      "_",      "'",      "’",        ":",       ",",        " ",
      "\u200d", "\u200c", "🙂",       "。",      "、",       "\"",
      "℃",      "々",     "㍍",       "ภาษาไทย", "မြန်မာ",    "ພາສາລາວ",
      "កម្ពុជា"};
  for (int i = 0; i < 50000; ++i) {
    std::string line;
    for (int j = 0; j < 12; ++j) line += pieces[gen() % pieces.size()];
    mixed.Check(line);
  }
  ok &= mixed.Report("mixed");
  Batch forms;
  for (uint32_t cp = 0; cp <= 0x10ffff; ++cp) {
    if (!((cp >= 0x2e80 && cp <= 0x33ff) || (cp >= 0xf900 && cp <= 0xffef) ||
          (cp >= 0x1aff0 && cp <= 0x1b16f) || (cp >= 0x2f800 && cp <= 0x2fa1f)))
      continue;
    std::string text = "東京";
    u::Append(cp, &text);
    text += "大学 カ";
    u::Append(cp, &text);
    forms.Check(text + "タカナ");
  }
  ok &= forms.Report("forms");
  std::mt19937 marks(300);
  for (bool punctuation : {false, true}) {
    std::u32string_view pool =
        punctuation
            ? U"漢字韓国a가가漢1,.'_:’׳א\u200d\u00ad\u0301\u3099'"
            : U"あいうえおカキクケコー゙゚㌔ｱｲｶﾞﾟｰ国東京中㍍一々A漢\u200d\u0301_";
    Batch pressure;
    for (int i = 0; i < 50000; ++i) {
      std::string input;
      for (int j = 0; j < 16; ++j)
        u::Append(pool[marks() % pool.size()], &input);
      pressure.Check(input);
    }
    ok &= pressure.Report(punctuation ? "punctuation" : "kana-marks");
  }
  Batch joiners;
  for (uint32_t cp = 0; cp <= 0x10ffff; ++cp) {
    if (!u_hasBinaryProperty(cp, UCHAR_EXTENDED_PICTOGRAPHIC)) continue;
    std::string symbol;
    u::Append(cp, &symbol);
    for (std::string prefix : {"漢", "가", "カ", "a", "1", "א"}) {
      joiners.Check(prefix + "\u200d" + symbol + "a");
      joiners.Check(prefix + "\u200d\u0301" + symbol + "a");
    }
  }
  ok &= joiners.Report("pictographs");
  return ok ? 0 : 1;
}
