// CPU-only differential driver for docs/evidence/native-meteor-20261224.
#include <iomanip>
#include <iostream>
#include <string>
#include <string_view>

#include "eval_meteor.h"
#include "q4t/io/json.h"
#include "q4t/text/unicode.h"

namespace {
namespace grader = q4t::server::meteor;
namespace unicode = q4t::text::unicode;

std::string Str(std::u32string_view s) {
  std::string out;
  for (auto c : s) unicode::Append(c, &out);
  return out;
}
}  // namespace

int main(int argc, char** argv) {
  if (argc > 2 || (argc == 2 && std::string_view(argv[1]) != "lower" &&
                   std::string_view(argv[1]) != "stem"))
    return 2;
  std::string line;
  if (argc > 1 && std::string_view(argv[1]) == "lower") {
    for (uint32_t i = 0; i <= 0x10ffff; i++) {
      if (i >= 0xd800 && i <= 0xdfff) continue;
      auto w = std::u32string(1, i);
      std::cout << Str(grader::Lower(w)) << '\0'
                << Str(grader::Lower(U"AΣ" + w + U"A")) << '\0'
                << Str(grader::Lower(U"!" + w + U"Σ.")) << '\0';
    }
    return 0;
  }
  while (std::getline(std::cin, line)) {
    if (argc > 1) {
      std::u32string w;
      for (size_t i = 0; i < line.size();) {
        uint32_t c;
        if (!unicode::Read(line, &i, &c)) return 1;
        w.push_back(c);
      }
      std::cout << Str(grader::Stem(grader::Lower(w))) << '\n';
    } else {
      q4t::io::Json row;
      if (!q4t::io::ParseJson(line, &row)) return 2;
      auto r = grader::Grade(row.GetString("input"), row.GetString("reference"),
                             row.GetInt("meteor_work_budget"));
      std::cout << r.over_budget << " " << r.work << " "
                << std::setprecision(17) << r.score << '\n';
    }
  }
}
