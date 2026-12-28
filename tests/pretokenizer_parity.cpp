// Offline tokenizer comparison. Build once per revision against its tokenizer,
// then compare the emitted token ID and source byte offset streams exactly.
#include "q4t/text/tokenizer.h"

#include <iostream>
#include <iterator>
#include <memory>
#include <random>
#include <string>
#include <vector>

int main(int argc, char** argv) {
  using q4t::text::Tokenizer;
  std::unique_ptr<Tokenizer> tok;
  if (argc != 2 || !Tokenizer::Load(argv[1], {}, &tok).ok()) return 1;
  const std::string pieces[] = {"你",     "e\xcc\x81", "\n",
                                "'t",     "\r",        "\t",
                                " ",      "  ",        "a",
                                "?",      "b",         "'s",
                                "'ſ",     "𐐀",         "👨‍👨‍👧",
                                "\v",     "Hello",     "#",
                                "_",      "！",        "<|im_start|>",
                                "\x01",   "1",         "12",
                                "Ó",      "न",         "Ι",
                                "ㄓ",     "か",        "ба",
                                "ሀ",      "ث",         "\u200C",
                                "\u200d", "\u2028",    "\u0085",
                                "\u3000", "。",        "´",
                                "ـ",      "ะ",         "'LL",
                                "'ve",    "X",         "中文",
                                "Ա",      "민",        "ن",
                                "？！",   "①",         "١"};
  std::mt19937 engine(1499);
  std::vector<uint32_t> ids;
  std::vector<size_t> offsets;
  for (int i = 0; i < 1500; ++i) {
    std::string input;
    for (int j = 0; j < 48; ++j) input += pieces[engine() % std::size(pieces)];
    if (!i) input = "e\u0301\nX 中文 I'm   23!?\r\n\t 𐐀";
    for (bool special : {false, true}) {
      if (!tok->Encode(input, &ids, {.recognize_special_tokens = special})
               .ok() ||
          !tok->EchoByteOffsets(input, ids, true, &offsets).ok())
        return 2;
      for (auto t : ids) std::cout << t << ',';
      std::cout << "|";
      for (auto t : offsets) std::cout << t << ',';
      std::cout << "\n";
    }
  }
  return std::cout.flush() ? 0 : 3;
}
