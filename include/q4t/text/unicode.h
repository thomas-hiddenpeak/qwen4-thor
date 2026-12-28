// Unicode 15.1 data and NFC for the trained tokenizer and consent comparison.
#pragma once

#include <cstdint>
#include <functional>
#include <string>
#include <string_view>
#include <vector>

#include "q4t/status.h"

namespace q4t::text::unicode {
enum Flag : uint16_t {
  kLetter = 1,
  kMark = 2,
  kNumber = 4,
  kDecimal = 8,
  kSpace = 16,
  kPunctuation = 32,
  kHidden = 64,
  kJoinsLeft = 128,
  kJoinsRight = 256,
  kNotNormalized = 512,
  kDecomposition = 1024,
  kCaseFold = 2048
};
struct Properties {
  uint16_t flags;
  uint8_t combining;
  bool Has(int mask) const { return (flags & mask) != 0; }
};
struct Edit {
  size_t source;
  size_t source_end;
  size_t destination;
  size_t end;
};

// Only changed spans are recorded. Other bytes map one to one.
Status Normalize(std::string_view input, std::string* output,
                 std::vector<Edit>* edits = nullptr,
                 const std::function<bool()>& cancelled = {});
Properties Lookup(uint32_t cp);
bool Read(std::string_view text, size_t* at, uint32_t* cp);
void Append(uint32_t cp, std::string* output);
uint32_t SingleFold(uint32_t cp);
void Fold(uint32_t cp, std::string* output);
}  // namespace q4t::text::unicode
