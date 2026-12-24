#include "q4t/io/zip_decode.h"

#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <utility>
#include <vector>

namespace q4t::io {
namespace {
struct Invalid {};
struct Randomized {};
void Check(bool value) {
  if (!value) throw Invalid{};
}
class Bits {
 public:
  explicit Bits(std::string_view input) : input_(input) {}
  uint32_t Read(unsigned width) {
    while (left_ < width) {
      Check(!input_.empty());
      bits_ = (bits_ << 8) | static_cast<uint8_t>(input_.front());
      input_.remove_prefix(1);
      left_ += 8;
    }
    left_ -= width;
    return (bits_ >> left_) & ((uint64_t{1} << width) - 1);
  }
  bool End() const {
    return input_.empty() && !(bits_ & ((uint64_t{1} << left_) - 1));
  }

 private:
  std::string_view input_;
  uint64_t bits_ = 0;
  unsigned left_ = 0;
};

struct Tree {
  std::array<uint16_t, 21> count{};
  std::array<uint16_t, 258> symbols{};
  void Read(Bits* bits, unsigned n) {
    int length = bits->Read(5);
    std::array<unsigned, 258> widths{};
    for (unsigned i = 0; i < n; ++i) {
      for (;;) {
        Check(length >= 1 && length <= 20);
        if (!bits->Read(1)) break;
        length += bits->Read(1) ? -1 : 1;
      }
      widths[i] = length;
      ++count[length];
    }
    unsigned next = 0;
    int space = 1;
    for (unsigned width = 1; width <= 20; ++width) {
      space = 2 * space - count[width];
      Check(space >= 0);
      for (unsigned i = 0; i < n; ++i)
        if (widths[i] == width) symbols[next++] = i;
    }
  }
  unsigned Decode(Bits* bits) const {
    unsigned code = 0, index = 0;
    for (unsigned i = 1; i <= 20; ++i) {
      code = code * 2 + bits->Read(1);
      if (code < count[i]) return symbols[index + code];
      code -= count[i];
      index += count[i];
    }
    throw Invalid{};
  }
};

template <size_t N>
uint8_t MoveToFront(std::array<uint8_t, N>* table, size_t rank) {
  auto begin = table->begin();
  const auto byte = (*table)[rank];
  std::move_backward(begin, begin + rank, begin + rank + 1);
  return table->front() = byte;
}
uint32_t UpdateCrc(uint32_t crc, uint8_t byte) {
  static constexpr auto table = [] {
    std::array<uint32_t, 256> result{};
    for (unsigned i = 0; i < 256; ++i) {
      uint32_t v = i << 24;
      for (int j = 0; j < 8; ++j) v = (v << 1) ^ ((v >> 31) ? 0x04c11db7u : 0);
      result[i] = v;
    }
    return result;
  }();
  return (crc << 8) ^ table[(crc >> 24) ^ byte];
}
class Block {
 public:
  Block(Bits* bits, size_t limit, const ZipActive& active)
      : bits_(bits), limit_(limit), active_(active) {}
  uint32_t Decode(size_t expected, std::string* out) {
    const auto checksum = bits_->Read(32);
    if (bits_->Read(1)) throw Randomized{};
    const auto first = bits_->Read(24);
    std::array<uint8_t, 256> alphabet{};
    unsigned n = 0;
    const auto used = bits_->Read(16);
    for (unsigned i = 0; i < 256; ++i) {
      if ((used & (0x8000u >> (i / 16))) && bits_->Read(1)) alphabet[n++] = i;
    }
    Check(n > 0);
    const auto groups = bits_->Read(3);
    const auto selectors = bits_->Read(15);
    Check(groups >= 2 && groups <= 6 && selectors > 0 && selectors <= 18002);
    std::array<uint8_t, 6> order{0, 1, 2, 3, 4, 5};
    std::vector<uint8_t> schedule(selectors);
    for (auto& group : schedule) {
      unsigned rank = 0;
      while (bits_->Read(1)) Check(++rank < groups);
      group = MoveToFront(&order, rank);
    }
    std::array<Tree, 6> trees{};
    for (unsigned g = 0; g < groups; ++g) trees[g].Read(bits_, n + 2);
    // RUNA/RUNB encode the number of copies of the current front symbol.
    std::vector<uint8_t> last;
    size_t weight = 1;
    for (unsigned i = 0;; ++i) {
      if (!(i & 16383)) Check(!active_ || active_());
      Check(i / 50 < selectors);
      const auto symbol = trees[schedule[i / 50]].Decode(bits_);
      if (symbol == n + 1) break;
      if (symbol < 2) {
        const auto copies = weight * (1 + symbol);
        Check(copies <= limit_ - last.size());
        last.insert(last.end(), copies, alphabet[0]);
        weight *= 2;
      } else {
        Check(last.size() < limit_);
        last.push_back(MoveToFront(&alphabet, symbol - 1));
        weight = 1;
      }
    }
    Check(first < last.size());
    // Invert the Burrows-Wheeler permutation by stable byte order.
    std::array<unsigned, 257> offsets{};
    for (auto c : last) ++offsets[c + 1];
    for (unsigned i = 1; i < offsets.size(); ++i) offsets[i] += offsets[i - 1];
    std::vector<unsigned> next(last.size());
    for (unsigned i = 0; i < last.size(); ++i) next[offsets[last[i]]++] = i;
    uint32_t crc = UINT32_MAX;
    unsigned pos = first, previous = 256, run = 0;
    size_t poll = 0;
    for (size_t i = 0; i < last.size(); ++i) {
      if (out->size() >= poll) {
        Check(!active_ || active_());
        poll = out->size() + 65536;
      }
      pos = next[pos];
      const auto c = last[pos];
      if (run == 4) {
        Check(c <= expected - out->size());
        out->append(c, static_cast<char>(previous));
        for (unsigned j = 0; j < c; ++j) crc = UpdateCrc(crc, previous);
        previous = 256;
        run = 0;
      } else {
        Check(out->size() < expected);
        out->push_back(static_cast<char>(c));
        crc = UpdateCrc(crc, c);
        run = c == previous ? run + 1 : 1;
        previous = c;
      }
    }
    Check(run != 4 && ~crc == checksum);
    return checksum;
  }

 private:
  Bits* bits_;
  size_t limit_;
  const ZipActive& active_;
};
}  // namespace

ZipDecoded ReadBzip2(std::string_view data, size_t size,
                     const ZipActive& active, std::string* output) {
  if (!output || !data.starts_with("BZh") || data.size() < 4 || data[3] < '1' ||
      data[3] > '9')
    return ZipDecoded::kInvalid;
  try {
    Bits bits(data.substr(4));
    Block block(&bits, 100000 * (data[3] - '0'), active);
    uint32_t combined = 0;
    std::string out;
    for (;;) {
      Check(!active || active());
      const auto high = bits.Read(24);
      const auto low = bits.Read(24);
      if (high == 0x177245 && low == 0x385090) break;
      Check(high == 0x314159 && low == 0x265359);
      combined = std::rotl(combined, 1) ^ block.Decode(size, &out);
    }
    Check(out.size() == size && combined == bits.Read(32) && bits.End());
    *output = std::move(out);
    return ZipDecoded::kOk;
  } catch (const Randomized&) {
    return ZipDecoded::kLegacy;
  } catch (const Invalid&) {
    return ZipDecoded::kInvalid;
  }
}
}  // namespace q4t::io
