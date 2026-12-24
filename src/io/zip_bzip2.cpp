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
// The obsolete randomized BZip2 block format flips the low bit before
// run expansion. Measured from the 512 repeating gaps in the decoder
// output of a known block with the randomization flag toggled.
constexpr std::array<uint16_t, 512> kBitGaps{
    619, 720, 127, 481, 931, 816, 813, 233, 566, 247, 985, 724, 205, 454, 863,
    491, 741, 242, 949, 214, 733, 859, 335, 708, 621, 574, 73,  654, 730, 472,
    419, 436, 278, 496, 867, 210, 399, 680, 480, 51,  878, 465, 811, 169, 869,
    675, 611, 697, 867, 561, 862, 687, 507, 283, 482, 129, 807, 591, 733, 623,
    150, 238, 59,  379, 684, 877, 625, 169, 643, 105, 170, 607, 520, 932, 727,
    476, 693, 425, 174, 647, 73,  122, 335, 530, 442, 853, 695, 249, 445, 515,
    909, 545, 703, 919, 874, 474, 882, 500, 594, 612, 641, 801, 220, 162, 819,
    984, 589, 513, 495, 799, 161, 604, 958, 533, 221, 400, 386, 867, 600, 782,
    382, 596, 414, 171, 516, 375, 682, 485, 911, 276, 98,  553, 163, 354, 666,
    933, 424, 341, 533, 870, 227, 730, 475, 186, 263, 647, 537, 686, 600, 224,
    469, 68,  770, 919, 190, 373, 294, 822, 808, 206, 184, 943, 795, 384, 383,
    461, 404, 758, 839, 887, 715, 67,  618, 276, 204, 918, 873, 777, 604, 560,
    951, 160, 578, 722, 79,  804, 96,  409, 713, 940, 652, 934, 970, 447, 318,
    353, 859, 672, 112, 785, 645, 863, 803, 350, 139, 93,  354, 99,  820, 908,
    609, 772, 154, 274, 580, 184, 79,  626, 630, 742, 653, 282, 762, 623, 680,
    81,  927, 626, 789, 125, 411, 521, 938, 300, 821, 78,  343, 175, 128, 250,
    170, 774, 972, 275, 999, 639, 495, 78,  352, 126, 857, 956, 358, 619, 580,
    124, 737, 594, 701, 612, 669, 112, 134, 694, 363, 992, 809, 743, 168, 974,
    944, 375, 748, 52,  600, 747, 642, 182, 862, 81,  344, 805, 988, 739, 511,
    655, 814, 334, 249, 515, 897, 955, 664, 981, 649, 113, 974, 459, 893, 228,
    433, 837, 553, 268, 926, 240, 102, 654, 459, 51,  686, 754, 806, 760, 493,
    403, 415, 394, 687, 700, 946, 670, 656, 610, 738, 392, 760, 799, 887, 653,
    978, 321, 576, 617, 626, 502, 894, 679, 243, 440, 680, 879, 194, 572, 640,
    724, 926, 56,  204, 700, 707, 151, 457, 449, 797, 195, 791, 558, 945, 679,
    297, 59,  87,  824, 713, 663, 412, 693, 342, 606, 134, 108, 571, 364, 631,
    212, 174, 643, 304, 329, 343, 97,  430, 751, 497, 314, 983, 374, 822, 928,
    140, 206, 73,  263, 980, 736, 876, 478, 430, 305, 170, 514, 364, 692, 829,
    82,  855, 953, 676, 246, 369, 970, 294, 750, 807, 827, 150, 790, 288, 923,
    804, 378, 215, 828, 592, 281, 565, 555, 710, 82,  896, 831, 547, 261, 524,
    462, 293, 465, 502, 56,  661, 821, 976, 991, 658, 869, 905, 758, 745, 193,
    768, 550, 608, 933, 378, 286, 215, 979, 792, 961, 61,  688, 793, 644, 986,
    403, 106, 366, 905, 644, 372, 567, 466, 434, 645, 210, 389, 550, 919, 135,
    780, 773, 635, 389, 707, 100, 626, 958, 165, 504, 920, 176, 193, 713, 857,
    265, 203, 50,  668, 108, 645, 990, 626, 197, 510, 357, 358, 850, 858, 364,
    936, 638};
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
    const bool randomized = bits_->Read(1);
    size_t flip = kBitGaps.front() - 2, gap = 1;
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
      auto c = last[pos];
      if (randomized && i == flip) {
        c ^= 1;
        flip += kBitGaps[gap++ % kBitGaps.size()];
      }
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
  } catch (const Invalid&) {
    return ZipDecoded::kInvalid;
  }
}
}  // namespace q4t::io
