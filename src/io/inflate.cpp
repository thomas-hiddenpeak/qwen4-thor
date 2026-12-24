#include "q4t/io/inflate.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <span>
#include <utility>

namespace q4t::io {
namespace {
struct Invalid {};
void Check(bool condition) {
  if (!condition) throw Invalid{};
}

class Bits {
 public:
  explicit Bits(std::string_view data) : data_(data) {}
  unsigned Read(unsigned count) {
    while (left_ < count) {
      Check(pos_ < data_.size());
      buffer_ |= static_cast<uint32_t>(static_cast<uint8_t>(data_[pos_++]))
                 << left_;
      left_ += 8;
    }
    const auto value = buffer_ & ((1u << count) - 1);
    buffer_ >>= count;
    left_ -= count;
    return value;
  }
  template <typename Output>
  void Stored(size_t available, Output* out) {
    buffer_ = left_ = 0;
    const auto size = Read(16);
    Check(Read(16) == (size ^ 65535) && size <= available &&
          size <= data_.size() - pos_);
    out->append(data_, pos_, size);
    pos_ += size;
  }
  bool Done() const { return pos_ == data_.size(); }
  size_t Consumed() const { return pos_; }

 private:
  std::string_view data_;
  size_t pos_ = 0;
  uint32_t buffer_ = 0;
  unsigned left_ = 0;
};

// RFC 1951 transmits canonical prefix codes most significant bit first,
// even though the extra bits in the same stream are least significant first.
class Alphabet {
 public:
  explicit Alphabet(std::span<const uint8_t> lengths, bool codes = false) {
    for (const auto n : lengths) {
      if (n) {
        ++counts_[n];
        longest_ = std::max(longest_, n);
      }
    }
    if (!longest_ && !codes) return;  // Literal-only distance alphabet.
    int remaining = 1;
    std::array<unsigned, 16> next{};
    for (unsigned i = 1; i <= longest_; ++i) {
      remaining = 2 * remaining - counts_[i];
      Check(remaining >= 0);
      next[i] = next[i - 1] + counts_[i - 1];
    }
    Check(remaining == 0 || (!codes && longest_ == 1));
    for (unsigned i = 0; i < lengths.size(); ++i) {
      const auto n = lengths[i];
      if (n) symbols_[next[n]++] = i;
    }
  }
  unsigned Decode(Bits* bits) const {
    unsigned index = 0, code = 0;
    for (unsigned length = 1; length <= longest_; ++length) {
      code = (code << 1) | bits->Read(1);
      if (code < counts_[length]) return symbols_[index + code];
      code -= counts_[length];
      index += counts_[length];
    }
    throw Invalid{};
  }

 private:
  std::array<uint16_t, 16> counts_{};
  std::array<uint16_t, 288> symbols_{};
  uint8_t longest_ = 0;
};

struct Tables {
  Alphabet literals;
  Alphabet distances;
};
Tables Fixed() {
  std::array<uint8_t, 288> lengths;
  for (size_t i = 0; i < lengths.size(); ++i)
    lengths[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
  std::array<uint8_t, 32> distances;
  distances.fill(5);
  return {Alphabet(lengths), Alphabet(distances)};
}
Tables Dynamic(Bits* bits) {
  const auto literals = bits->Read(5) + 257;
  const auto distances = bits->Read(5) + 1;
  Check(literals <= 286 && distances <= 30);
  const auto widths = bits->Read(4) + 4;
  constexpr unsigned order[]{16, 17, 18, 0, 8,  7, 9,  6, 10, 5,
                             11, 4,  12, 3, 13, 2, 14, 1, 15};
  std::array<uint8_t, 19> codes{};
  for (unsigned i = 0; i < widths; ++i) codes[order[i]] = bits->Read(3);
  const Alphabet alphabet(codes, true);
  std::array<uint8_t, 316> data{};
  const unsigned total = literals + distances;
  for (unsigned pos = 0; pos < total;) {
    const unsigned symbol = alphabet.Decode(bits);
    if (symbol < 16) {
      data[pos++] = symbol;
      continue;
    }
    Check(symbol != 16 || pos > 0);
    const unsigned count = symbol == 16   ? bits->Read(2) + 3
                           : symbol == 17 ? bits->Read(3) + 3
                                          : bits->Read(7) + 11;
    Check(count <= total - pos);
    const uint8_t value = symbol == 16 ? data[pos - 1] : 0;
    std::fill_n(data.begin() + pos, count, value);
    pos += count;
  }
  Check(data[256] != 0);
  const std::span<const uint8_t> lengths(data);
  return {Alphabet(lengths.first(literals)),
          Alphabet(lengths.subspan(literals, distances))};
}
unsigned Length(unsigned symbol, Bits* bits) {
  Check(symbol <= 285);
  if (symbol == 285) return 258;
  if (symbol < 265) return symbol - 254;
  const unsigned extra = (symbol - 261) / 4;
  return 3 + ((4 + ((symbol - 265) & 3)) << extra) + bits->Read(extra);
}
unsigned Distance(unsigned symbol, Bits* bits) {
  Check(symbol < 30);
  if (symbol < 4) return symbol + 1;
  const unsigned extra = symbol / 2 - 1;
  return 1 + ((2 + (symbol & 1)) << extra) + bits->Read(extra);
}
struct Scratch {
  std::span<char> bytes;
  size_t used = 0;
  size_t size() const { return used; }
  char operator[](size_t i) const { return bytes[i]; }
  void push_back(char byte) { bytes[used++] = byte; }
  void append(std::string_view src, size_t pos, size_t n) {
    src.copy(bytes.data() + used, n, pos);
    used += n;
  }
};

template <typename Output>
bool Inflate(std::string_view input, size_t expected,
             const std::function<bool()>& active, Output& out,
             size_t* consumed) {
  try {
    static const auto fixed = Fixed();
    Bits bits(input);
    size_t next = 0;
    auto checkpoint = [&] {
      if (bits.Consumed() + out.size() >= next) {
        Check(!active || active());
        next = bits.Consumed() + out.size() + 65536;
      }
    };
    bool last;
    do {
      checkpoint();
      last = bits.Read(1);
      const auto type = bits.Read(2);
      Check(type != 3);
      if (!type) {
        bits.Stored(expected - out.size(), &out);
        continue;
      }
      auto decode = [&](const Tables& tables) {
        for (;;) {
          checkpoint();
          const unsigned symbol = tables.literals.Decode(&bits);
          if (symbol == 256) break;
          if (symbol < 256) {
            Check(out.size() < expected);
            out.push_back(static_cast<char>(symbol));
          } else {
            const auto length = Length(symbol, &bits);
            const auto distance =
                Distance(tables.distances.Decode(&bits), &bits);
            Check(distance <= out.size() && length <= expected - out.size());
            const auto begin = out.size() - distance;
            // Previously copied bytes are visible to an overlapping match.
            for (unsigned i = 0; i < length; ++i) out.push_back(out[begin + i]);
          }
        }
      };
      if (type == 1)
        decode(fixed);
      else
        decode(Dynamic(&bits));
    } while (!last);
    if (out.size() != expected) return false;
    if (!consumed) return bits.Done();
    *consumed = bits.Consumed();
    return true;
  } catch (const Invalid&) {
    return false;
  }
}
}  // namespace

bool InflateRaw(std::string_view input, size_t expected,
                const std::function<bool()>& active, std::string* output) {
  if (!output) return false;
  std::string out;
  out.reserve(std::min<size_t>(expected, 1 << 20));
  if (!Inflate(input, expected, active, out, nullptr)) return false;
  *output = std::move(out);
  return true;
}

bool InflateRawPrefix(std::string_view input, std::span<char> scratch,
                      size_t* consumed) {
  Scratch out{scratch};
  return consumed && Inflate(input, scratch.size(), {}, out, consumed);
}
}  // namespace q4t::io
