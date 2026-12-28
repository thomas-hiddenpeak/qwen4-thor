// Bounded decoder for the pinned WordNet table only. RFC 1951 sections
// 3.2.2 and 3.2.5-7. No user data or path enters this reader.
#include "eval_meteor.h"

#include <array>
#include <span>
#include <stdexcept>
#include <vector>

#include "q4t/server/eval_meteor.h"
#include "q4t/trace/sha256.h"

namespace q4t::server::meteor {
namespace {
constexpr size_t kSize = 8132581;
void Require(bool valid) {
  if (!valid) throw std::runtime_error("invalid embedded WordNet data");
}

class Bits {
 public:
  unsigned Take(unsigned n) {
    while (count_ < n) {
      Require(at_ + 1 < sizeof(kWordNetHex) - 1 - 8);
      unsigned byte = 0;
      for (int i = 0; i < 2; ++i) {
        const char c = kWordNetHex[at_++];
        byte = byte * 16 + (c <= '9' ? c - '0' : c - 'a' + 10);
      }
      bits_ |= byte << count_;
      count_ += 8;
    }
    const auto value = bits_ & ((1u << n) - 1);
    bits_ >>= n;
    count_ -= n;
    return value;
  }

 private:
  size_t at_ = 4;  // Skip the fixed zlib header.
  unsigned bits_ = 0, count_ = 0;
};

class Codes {
 public:
  explicit Codes(std::span<const unsigned> lengths) {
    for (auto n : lengths) ++count_.at(n);
    for (size_t n = 1; n < count_.size(); ++n)
      for (size_t i = 0; i < lengths.size(); ++i)
        if (lengths[i] == n) symbols_.push_back(i);
  }

  unsigned Read(Bits& bits) const {
    unsigned first = 0, base = 0, code = 0;
    for (size_t n = 1; n < count_.size(); ++n) {
      code = code * 2 + bits.Take(1);
      if (code - first < count_[n]) return symbols_.at(base + code - first);
      first = (first + count_[n]) * 2;
      base += count_[n];
    }
    throw std::runtime_error("invalid WordNet prefix code");
  }

 private:
  std::array<unsigned, 16> count_{};
  std::vector<unsigned> symbols_;
};

// Each block in this particular table uses a dynamic code tree.
void Block(Bits& bits, std::string& raw) {
  Require(bits.Take(2) == 2);
  const unsigned literals = 257 + bits.Take(5);
  const unsigned total = literals + 1 + bits.Take(5);
  const unsigned sizes = 4 + bits.Take(4);
  constexpr unsigned order[] = {16, 17, 18, 0, 8,  7, 9,  6, 10, 5,
                                11, 4,  12, 3, 13, 2, 14, 1, 15};
  std::array<unsigned, 19> lengths{};
  for (unsigned i = 0; i < sizes; ++i) lengths[order[i]] = bits.Take(3);
  Codes header(lengths);
  std::vector<unsigned> widths;
  while (widths.size() < total) {
    const auto token = header.Read(bits);
    if (token < 16) {
      widths.push_back(token);
      continue;
    }
    Require(token != 16 || !widths.empty());
    const unsigned count =
        token == 18 ? 11 + bits.Take(7) : 3 + bits.Take(token == 16 ? 2 : 3);
    const unsigned value = token == 16 ? widths.back() : 0;
    Require(widths.size() + count <= total);
    widths.insert(widths.end(), count, value);
  }
  const Codes bytes(std::span{widths}.first(literals));
  const Codes distances(std::span{widths}.subspan(literals));
  constexpr unsigned starts[] = {3,  4,  5,  6,   7,   8,   9,   10,  11, 13,
                                 15, 17, 19, 23,  27,  31,  35,  43,  51, 59,
                                 67, 83, 99, 115, 131, 163, 195, 227, 258};
  for (;;) {
    const auto code = bytes.Read(bits);
    if (code == 256) return;
    Require(code <= 285 && raw.size() < kSize);
    if (code < 256) {
      raw.push_back(static_cast<char>(code));
      continue;
    }
    const auto k = code - 257;
    auto length = starts[k] + bits.Take(k < 8 || k == 28 ? 0 : k / 4 - 1);
    const auto d = distances.Read(bits);
    Require(d < 30);
    const auto extra = d < 4 ? 0 : d / 2 - 1;
    const auto distance =
        d < 4 ? d + 1 : ((2 + (d & 1)) << extra) + 1 + bits.Take(extra);
    Require(distance <= raw.size() && length <= kSize - raw.size());
    while (length--) raw.push_back(raw[raw.size() - distance]);
  }
}
}  // namespace

std::string UnpackLexicon() {
  Bits bits;
  std::string raw;
  raw.reserve(kSize);
  bool last;
  do {
    last = bits.Take(1);
    Block(bits, raw);
  } while (!last);
  Require(
      raw.size() == kSize &&
      trace::HexDigest(trace::Sha256(
          {reinterpret_cast<const uint8_t*>(raw.data()), raw.size()})) ==
          "7f25d5982b62f62c8713333e7cea38a851b737d4e6f858dfa3987bbaaac8037a");
  return raw;
}
}  // namespace q4t::server::meteor
