// RFC 9649 sections 3.5-3.7. Subimages share the bit cursor, but have
// their own literal codes, cache and copy history. Only the outer stream
// can contain transforms or an entropy map.
#include "webp_internal.h"

#include <cstdlib>

#include "webp_tables.h"

namespace q4t::vision::webp {
namespace {
class Bits {
 public:
  explicit Bits(Bytes source) : data_(source) {}
  unsigned Take(int n) {
    while (count_ < n) {
      Require(!data_.empty());
      buffer_ |= unsigned(data_.front()) << count_;
      data_ = data_.subspan(1);
      count_ += 8;
    }
    const unsigned result = buffer_ & ((1u << n) - 1);
    count_ -= n;
    buffer_ >>= n;
    return result;
  }
  int Prefix(int code) {
    if (code < 4) return code + 1;
    const int extra = (code >> 1) - 1;
    return 1 + ((2 + (code & 1)) << extra) + Take(extra);
  }

 private:
  Bytes data_;
  unsigned buffer_ = 0;
  int count_ = 0;
};

class Tree {
 public:
  void Build(std::span<const uint8_t> lengths) {
    for (auto n : lengths)
      if (n) ++count_[n];
    std::array<int, 16> cursor{};
    int free = 1;
    for (int i = 1; i <= 15; ++i) {
      free = free * 2 - count_[i];
      Require(free >= 0);
      cursor[i] = cursor[i - 1] + count_[i - 1];
    }
    const int used = cursor[15] + count_[15];
    Require(used == 1 || !free);
    symbols_.resize(used);
    for (size_t i = 0; i < lengths.size(); ++i)
      if (lengths[i]) symbols_[cursor[lengths[i]]++] = i;
  }
  int Read(Bits& bits) const {
    if (symbols_.size() == 1) return symbols_[0];
    unsigned relative = 0;
    size_t first = 0;
    for (int n = 1; n <= 15; ++n) {
      relative = 2 * relative + bits.Take(1);
      if (relative < count_[n]) return symbols_[first + relative];
      relative -= count_[n];
      first += count_[n];
    }
    throw Invalid{};
  }

  void Load(Bits& bits, int alphabet) {
    std::vector<uint8_t> lengths(alphabet);
    if (bits.Take(1)) {
      const bool pair = bits.Take(1);
      const int first = bits.Take(bits.Take(1) ? 8 : 1);
      Require(first < alphabet);
      lengths[first] = 1;
      if (pair) {
        const int second = bits.Take(8);
        Require(second < alphabet && second != first);
        lengths[second] = 1;
      }
    } else {
      constexpr int order[] = {17, 18, 0, 1,  2,  3,  4,  5,  16, 6,
                               7,  8,  9, 10, 11, 12, 13, 14, 15};
      std::array<uint8_t, 19> header{};
      const int count = 4 + bits.Take(4);
      for (int i = 0; i < count; ++i) header[order[i]] = bits.Take(3);
      Tree table;
      table.Build(header);
      int codes = alphabet;
      if (bits.Take(1)) {
        codes = 2 + bits.Take(2 + 2 * bits.Take(3));
        Require(codes <= alphabet);
      }
      int last = 8, i = 0;
      while (i < alphabet && codes-- > 0) {
        const int code = table.Read(bits);
        if (code < 16) {
          if (code) last = code;
          lengths[i++] = code;
        } else {
          const int n = code == 18 ? 11 + bits.Take(7)
                                   : 3 + bits.Take(code == 16 ? 2 : 3);
          Require(n <= alphabet - i);
          if (code == 16) std::fill_n(lengths.begin() + i, n, last);
          i += n;
        }
      }
    }
    Build(lengths);
  }

 private:
  std::array<uint16_t, 16> count_{};
  std::vector<uint16_t> symbols_;
};

int Blocks(int n, int bits) { return 1 + ((n - 1) >> bits); }
int Index(int x, int y, int width, int bits) {
  return (x >> bits) + (y >> bits) * Blocks(width, bits);
}

Pixels Image(Bits& bits, int width, int height, bool main) {
  unsigned shift = 0;
  if (bits.Take(1)) {
    shift = bits.Take(4);
    Require(shift && shift <= 11);
  }
  Pixels cache(shift ? 1 << shift : 0);
  Pixels map;
  int group_bits = 0;
  unsigned last = 0;
  if (main && bits.Take(1)) {
    group_bits = 2 + bits.Take(3);
    map = Image(bits, Blocks(width, group_bits), Blocks(height, group_bits),
                false);
    for (auto& id : map) {
      id = (id >> 8) & 65535;
      last = std::max(id, last);
    }
  }
  using Group = std::array<Tree, 5>;
  std::vector<Group> groups(last + 1);
  for (auto& group : groups) {
    group[0].Load(bits, 280 + cache.size());
    for (int j = 1; j <= 3; ++j) group[j].Load(bits, 256);
    group[4].Load(bits, 40);
  }
  Pixels result(size_t(width) * height);
  size_t i = 0;
  auto put = [&](uint32_t c) {
    result[i++] = c;
    if (shift) cache[(c * 0x1e35a7bdu) >> (32 - shift)] = c;
  };
  while (i < result.size()) {
    const unsigned table =
        map.empty() ? 0 : map[Index(i % width, i / width, width, group_bits)];
    const auto& g = groups[table];
    const int code = g[0].Read(bits);
    if (code < 256) {
      const unsigned r = g[1].Read(bits);
      const unsigned b = g[2].Read(bits);
      const unsigned a = g[3].Read(bits);
      put((a << 24) | (r << 16) | (code << 8) | b);
    } else if (code < 280) {
      const size_t length = bits.Prefix(code - 256);
      const int distance = bits.Prefix(g[4].Read(bits));
      int offset = distance - 120;
      if (offset <= 0) {
        const int pair = kDistance[distance - 1];
        offset = std::max(1, (pair >> 4) * width + (pair & 15) - 7);
      }
      Require(size_t(offset) <= i && length <= result.size() - i);
      for (size_t n = length; n; --n) put(result[i - offset]);
    } else {
      Require(size_t(code - 280) < cache.size());
      put(cache[code - 280]);
    }
  }
  return result;
}

uint32_t Add(uint32_t a, uint32_t b) {
  constexpr uint32_t mask = 0x00ff00ff;
  return (((a & mask) + (b & mask)) & mask) |
         (((a & ~mask) + (b & ~mask)) & ~mask);
}

uint32_t Mean(uint32_t a, uint32_t b) {
  return (a & b) + (((a ^ b) >> 1) & 0x7f7f7f7f);
}

uint32_t Predict(int mode, uint32_t l, uint32_t t, uint32_t tl, uint32_t tr) {
  switch (mode) {
    case 0:
      return 0xff000000;
    case 1:
      return l;
    case 2:
      return t;
    case 3:
      return tr;
    case 4:
      return tl;
    case 5:
      return Mean(Mean(l, tr), t);
    case 6:
      return Mean(l, tl);
    case 7:
      return Mean(l, t);
    case 8:
      return Mean(tl, t);
    case 9:
      return Mean(t, tr);
    case 10:
      return Mean(Mean(l, tl), Mean(t, tr));
  }
  Require(mode <= 13);
  int distance = 0;
  uint32_t pixel = 0;
  for (int s = 0; s <= 24; s += 8) {
    const int a = (l >> s) & 255, b = (t >> s) & 255, c = (tl >> s) & 255;
    const int avg = (a + b) / 2;
    distance += std::abs(b - c) - std::abs(a - c);
    pixel |= uint32_t(Clip(mode == 12 ? a + b - c : avg + (avg - c) / 2)) << s;
  }
  return mode == 11 ? (distance < 0 ? l : t) : pixel;
}

uint32_t Recolor(uint32_t pixel, uint32_t factors) {
  const auto delta = [](int8_t a, int8_t b) { return (int(a) * int(b)) >> 5; };
  const uint8_t r = (pixel >> 16) + delta(factors, pixel >> 8);
  const uint8_t b =
      pixel + delta(factors >> 8, pixel >> 8) + delta(factors >> 16, r);
  return (pixel & 0xff00ff00) | (uint32_t(r) << 16) | b;
}

struct Transform {
  int kind, width, bits = 0;
  Pixels data{};
  void Undo(Pixels& pixels, int height) const {
    if (kind == 3) {
      const int packed = Blocks(width, bits);
      const int step = 8 >> bits;
      const unsigned mask = (1u << step) - 1;
      pixels.resize(size_t(width) * height);
      // Expanding backwards avoids a second full-sized image.
      for (int y = height - 1; y >= 0; --y)
        for (int x = width - 1; x >= 0; --x) {
          const auto index =
              (pixels[y * packed + (x >> bits)] >> (8 + (x * step) % 8)) & mask;
          pixels[y * width + x] = index < data.size() ? data[index] : 0;
        }
      return;
    }
    for (int y = 0; y < height; ++y) {
      for (int x = 0; x < width; ++x) {
        const int i = y * width + x;
        auto& p = pixels[i];
        if (kind == 2) {
          const unsigned g = (p >> 8) & 255;
          p = Add(p, g * 0x10001);
          continue;
        }
        const uint32_t value = data[Index(x, y, width, bits)];
        if (kind == 1) {
          p = Recolor(p, value);
          continue;
        }
        const int mode = (value >> 8) & 255;
        if (!y)
          p = Add(p, x ? pixels[i - 1] : 0xff000000);
        else if (!x)
          p = Add(p, pixels[i - width]);
        else
          p = Add(p, Predict(mode, pixels[i - 1], pixels[i - width],
                             pixels[i - width - 1], pixels[i - width + 1]));
      }
    }
  }
};
}  // namespace

Pixels Lossless(Bytes data, int width, int height) {
  Bits bits(data);
  unsigned seen = 0;
  std::vector<Transform> transforms;
  while (bits.Take(1)) {
    const int kind = bits.Take(2);
    Require(!(seen & (1 << kind)));
    seen |= 1 << kind;
    auto& t = transforms.emplace_back(kind, width);
    if (kind == 3) {
      const int size = 1 + bits.Take(8);
      t.bits = size <= 2 ? 3 : size <= 4 ? 2 : size <= 16 ? 1 : 0;
      t.data = Image(bits, size, 1, false);
      for (int i = 1; i < size; ++i) t.data[i] = Add(t.data[i - 1], t.data[i]);
      width = Blocks(width, t.bits);
    } else if (kind != 2) {
      t.bits = 2 + bits.Take(3);
      t.data =
          Image(bits, Blocks(width, t.bits), Blocks(height, t.bits), false);
    }
  }
  Pixels result = Image(bits, width, height, true);
  for (auto i = transforms.rbegin(); i != transforms.rend(); ++i)
    i->Undo(result, height);
  return result;
}
}  // namespace q4t::vision::webp
