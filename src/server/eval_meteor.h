#pragma once

#include <cstdint>
#include <string>
#include <string_view>

namespace q4t::server::meteor {
struct Result {
  bool over_budget = true;
  uint64_t work = 0;
  double score = 0;
};

// Called in a single-use sandbox. Malformed inputs never produce a grade.
Result Grade(std::string_view input, std::string_view reference,
             uint64_t budget);
std::u32string Lower(std::u32string_view text);
std::u32string Stem(std::u32string word);
std::string UnpackLexicon();
}  // namespace q4t::server::meteor
