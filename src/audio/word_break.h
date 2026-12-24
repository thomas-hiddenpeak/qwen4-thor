// Internal to the aligner's validated UTF-8 input. All positions index the
// original scalar sequence, including punctuation and combining marks.
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <span>
#include <string_view>

namespace q4t::audio::word_break {
struct Character {
  uint32_t value;
  size_t first, end;
};

bool Boundaries(std::string_view text, std::span<const Character> characters,
                std::span<uint8_t> before,
                const std::function<bool()>& cancelled);
}  // namespace q4t::audio::word_break
