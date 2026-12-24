#include "raster_internal.h"

#include <algorithm>
#include <array>
#include <cstring>

namespace q4t::vision::raster {
namespace {
// ITU-T T.81, Annexes B, C, F and G. Frame inspection has restricted the
// input to 8-bit sequential or progressive Huffman DCT.
constexpr uint8_t kNatural[64] = {
    0,  1,  8,  16, 9,  2,  3,  10, 17, 24, 32, 25, 18, 11, 4,  5,
    12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6,  7,  14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
    58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63};

uint8_t Clip(int value) {
  if (value < 0) return 0;
  if (value > 255) return 255;
  return uint8_t(value);
}
unsigned Ceil(unsigned n, unsigned d) { return (n + d - 1) / d; }
Bytes Take(Bytes& input, size_t size) {
  Require(size <= input.size());
  const auto result = input.first(size);
  input = input.subspan(size);
  return result;
}
unsigned Byte(Bytes& input) { return Take(input, 1)[0]; }
unsigned Word(Bytes& input) { return Big16(Take(input, 2).data()); }
unsigned Marker(Bytes& input) {
  Require(Byte(input) == 0xff);
  unsigned marker;
  do {
    marker = Byte(input);
  } while (marker == 0xff);
  Require(marker != 0);
  return marker;
}

class Bits {
 public:
  explicit Bits(Bytes& bytes) : bytes_(bytes) {}
  int Read(unsigned n) {
    while (left_ < n) {
      const auto b = Byte(bytes_);
      if (b == 255) Require(Byte(bytes_) == 0);
      value_ = (value_ << 8) | b;
      left_ += 8;
    }
    left_ -= n;
    return (value_ >> left_) & ((1u << n) - 1);
  }
  int Signed(unsigned n) {
    if (!n) return 0;
    int v = Read(n);
    return v < (1 << (n - 1)) ? v + 1 - (1 << n) : v;
  }
  void Restart(unsigned index) {
    left_ = 0;
    Require(Marker(bytes_) == 0xd0 + (index & 7));
  }

 private:
  Bytes& bytes_;
  unsigned value_ = 0, left_ = 0;
};

struct Huffman {
  struct Range {
    unsigned begin, end, offset;
  };
  Range lengths[16]{};
  Bytes symbols;

  void Define(Bytes& bytes) {
    const auto counts = Take(bytes, 16);
    unsigned next = 0, offset = 0;
    for (int i = 0; i < 16; ++i) {
      next *= 2;
      lengths[i] = {next, next + counts[i], offset};
      offset += counts[i];
      next += counts[i];
      Require(next < (2u << i) && offset <= 256);
    }
    symbols = Take(bytes, offset);
  }

  int Decode(Bits& bits) const {
    Require(!symbols.empty());
    unsigned code = 0;
    for (const auto& range : lengths) {
      code = code * 2 + bits.Read(1);
      if (code < range.end) return symbols[range.offset + (code - range.begin)];
    }
    throw Invalid{};
  }
};

using Quant = std::array<unsigned, 64>;
using Block = std::array<int16_t, 64>;
void Assign(int16_t& slot, int value) {
  Require(value >= -32768 && value <= 32767);
  slot = int16_t(value);
}

// Rows of the 12-bit inverse transform, calibrated with unit frequency
// impulses against the prior CPU decoder. The remaining four rows follow
// by reflection, reversing the sign of the odd frequencies.
constexpr int kBasis[4][8] = {
    {4096, 5683, 5352, 4816, 4096, 3219, 2217, 1131},
    {4096, 4816, 2217, -1129, -4096, -5681, -5350, -3218},
    {4096, 3219, -2217, -5681, -4096, 1132, 5350, 4816},
    {4096, 1131, -5352, -3218, 4096, 4816, -2217, -5680}};

template <typename Emit>
void Inverse(const int* values, int shift, Emit emit) {
  for (int i = 0; i < 4; ++i) {
    int64_t even = int64_t{1} << (shift - 1), odd = 0;
    for (int k = 0; k < 8; k += 2) {
      even += int64_t{values[k]} * kBasis[i][k];
      odd += int64_t{values[k + 1]} * kBasis[i][k + 1];
    }
    emit(i, (even + odd) >> shift);
    emit(7 - i, (even - odd) >> shift);
  }
}

struct Plane {
  unsigned id = 0, sx = 0, sy = 0, table = 0;
  unsigned w = 0, h = 0, columns = 0, rows = 0;
  int predictor = 0;
  int layer[64]{};
  Quant weights{};
  Pixels samples, coefficients;

  Block& At(unsigned x, unsigned y) {
    return reinterpret_cast<Block*>(
        coefficients.get())[size_t{y} * columns + x];
  }

  void Render(const Block& block, unsigned x, unsigned y) {
    int temp[8][8];
    for (int col = 0; col < 8; ++col) {
      int input[8];
      bool dc = true;
      for (int k = 0; k < 8; ++k) {
        const int pos = k * 8 + col;
        input[k] = block[pos] * int(weights[pos]);
        Require(input[k] >= -32768 && input[k] <= 32767);
        if (k && input[k]) dc = false;
      }
      if (dc) {
        for (auto& row : temp) row[col] = input[0] * 4;
      } else {
        Inverse(input, 10, [&](int r, int value) { temp[r][col] = value; });
      }
    }
    const size_t stride = columns * 8;
    auto* top = samples.get() + y * 8 * stride + x * 8;
    for (int r = 0; r < 8; ++r)
      Inverse(temp[r], 17, [&](int c, int value) {
        top[r * stride + c] = Clip(128 + value);
      });
  }

  // Ratios of two use centered samples. Preserve the previous horizontal
  // right-edge convention for 4:2:2 and round 4:2:0 only after both axes.
  int Sample(unsigned x, unsigned y, unsigned dx, unsigned dy) const {
    const unsigned u = x / dx, v = y / dy;
    const size_t stride = columns * 8;
    const auto* a = samples.get() + v * stride;
    if (dx > 2 || dy > 2 || (dx == 1 && dy == 1)) return a[u];
    unsigned s = x & 1 ? u + (u + 1 < w) : (u ? u - 1 : 0);
    unsigned t = y & 1 ? v + (v + 1 < h) : (v ? v - 1 : 0);
    if (dy == 1) {
      if (u + 1 == w && !(x & 1)) return (3 * a[s] + a[u] + 2) >> 2;
      return (3 * a[u] + a[s] + 2) >> 2;
    }
    const auto* b = samples.get() + t * stride;
    const int center = 3 * a[u] + b[u];
    if (dx == 1) return (center + 2) >> 2;
    return (center * 3 + 3 * a[s] + b[s] + 8) >> 4;
  }
};

struct Channel {
  Plane* plane;
  const Huffman *dc, *ac;
};

struct Scan {
  int first = 0, last = 0, high = 0, low = 0;
  int remaining = 0;

  void Refine(int16_t& value, Bits& stream) const {
    const int step = 1 << low;
    if (stream.Read(1)) Assign(value, value + (value < 0 ? -step : step));
  }

  void Ac(Block& block, const Huffman& table, Bits& stream) {
    int k = first ? first : 1;
    while (k <= last && !remaining) {
      const int symbol = table.Decode(stream);
      int zeros = symbol >> 4;
      const unsigned size = symbol & 15;
      if (!size && zeros < 15) {
        Require(first || !zeros);
        remaining = (1 << zeros) + stream.Read(zeros);
        break;
      }
      Require(size <= (high ? 1u : 10u));
      const int value = stream.Signed(size) * (1 << low);
      // F0 represents sixteen zero coefficients. Nonzero coefficients
      // already present consume refinement bits, not positions in the run.
      for (;;) {
        Require(k <= last);
        auto& target = block[kNatural[k++]];
        if (target) {
          Require(high != 0);
          Refine(target, stream);
        } else if (!zeros--) {
          Assign(target, value);
          break;
        }
      }
    }
    if (remaining) {
      --remaining;
      if (high)
        for (; k <= last; ++k) {
          auto& target = block[kNatural[k]];
          if (target) Refine(target, stream);
        }
    }
  }

  void Decode(Channel channel, Block& block, Bits& bits) {
    if (first == 0) {
      if (high) {
        block[0] |= bits.Read(1) << low;
      } else {
        unsigned n = channel.dc->Decode(bits);
        Require(n <= 11);
        channel.plane->predictor += bits.Signed(n);
        Assign(block[0], channel.plane->predictor * (1 << low));
      }
    }
    if (last) Ac(block, *channel.ac, bits);
  }
};

struct Frame {
  Decoder& decoder;
  unsigned count = 0, max_x = 1, max_y = 1, across = 0, down = 0;
  unsigned restart = 0;
  bool progressive = false, jfif = false;
  int transform = -1;
  Plane planes[4]{};
  Quant quant[4]{};
  Huffman tables[2][4]{};

  void Start(Bytes data, unsigned marker) {
    Require(!count && Byte(data) == 8);
    const auto& h = decoder.header;
    Require(Word(data) == h.height && Word(data) == h.width);
    count = Byte(data);
    Require(count == 1 || count == 3 || count == 4);
    progressive = marker == 0xc2;
    for (unsigned i = 0; i < count; ++i) {
      auto& plane = planes[i];
      plane.id = Byte(data);
      auto sampling = Byte(data);
      plane.sx = sampling >> 4;
      plane.sy = sampling & 15;
      plane.table = Byte(data);
      Require(plane.sx && plane.sy && plane.table < 4);
      max_x = std::max(max_x, plane.sx);
      max_y = std::max(max_y, plane.sy);
    }
    Require(data.empty());
    across = Ceil(h.width, max_x * 8);
    down = Ceil(h.height, max_y * 8);
    for (unsigned i = 0; i < count; ++i) {
      auto& p = planes[i];
      Require(max_x % p.sx == 0 && max_y % p.sy == 0);
      p.w = Ceil(h.width, max_x / p.sx);
      p.h = Ceil(h.height, max_y / p.sy);
      p.columns = across * p.sx;
      p.rows = down * p.sy;
      const size_t blocks = size_t{p.columns} * p.rows;
      p.samples = decoder.Allocate(blocks, 64);
      if (progressive) {
        p.coefficients = decoder.Allocate(blocks, sizeof(Block));
        std::memset(p.coefficients.get(), 0, blocks * sizeof(Block));
      }
      std::fill_n(p.layer, 64, -1);
    }
  }

  void ReadScan(Bytes data, Bytes& bytes) {
    const unsigned n = Byte(data);
    Require(n >= 1 && n <= count);
    Channel channels[4]{};
    unsigned chosen = 0;
    for (unsigned i = 0; i < n; ++i) {
      unsigned id = Byte(data);
      unsigned plane = 0;
      while (plane < count && planes[plane].id != id) ++plane;
      Require(plane < count && !(chosen & (1u << plane)));
      chosen |= 1u << plane;
      unsigned sel = Byte(data);
      Require((sel & 0xcc) == 0);
      channels[i] = {planes + plane, &tables[0][sel >> 4],
                     &tables[1][sel & 15]};
    }
    Scan scan;
    scan.first = Byte(data);
    scan.last = Byte(data);
    unsigned approx = Byte(data);
    scan.high = approx >> 4;
    scan.low = approx & 15;
    Require(data.empty() && scan.first <= scan.last && scan.last < 64);
    if (progressive) {
      Require((scan.first ? n == 1 : scan.last == 0) && scan.low <= 13 &&
              (!scan.high || scan.high == scan.low + 1));
    } else {
      Require(!scan.first && !approx && (scan.last == 63 || !scan.last));
      scan.last = 63;
    }
    for (unsigned i = 0; i < n; ++i) {
      auto& plane = *channels[i].plane;
      if (!scan.first && !scan.high) {
        plane.weights = quant[plane.table];
        Require(plane.weights[0]);
      } else {
        Require(plane.layer[0] >= 0);
      }
      for (int k = scan.first; k <= scan.last; ++k) {
        Require(plane.layer[k] == (scan.high ? scan.high : -1));
        plane.layer[k] = scan.low;
      }
      plane.predictor = 0;
    }

    Bits bits(bytes);
    const auto& single = *channels[0].plane;
    const unsigned nx = n == 1 ? Ceil(single.w, 8) : across;
    const unsigned ny = n == 1 ? Ceil(single.h, 8) : down;
    unsigned unit = 0, sequence = 0;
    for (unsigned y = 0; y < ny; ++y) {
      for (unsigned x = 0; x < nx; ++x, ++unit) {
        if (restart && unit && unit % restart == 0) {
          Require(!scan.remaining);
          bits.Restart(sequence++);
          for (unsigned i = 0; i < n; ++i) channels[i].plane->predictor = 0;
        }
        for (unsigned i = 0; i < n; ++i) {
          auto& plane = *channels[i].plane;
          const unsigned w = n == 1 ? 1 : plane.sx;
          const unsigned h = n == 1 ? 1 : plane.sy;
          for (unsigned row = y * h; row < (y + 1) * h; ++row)
            for (unsigned col = x * w; col < (x + 1) * w; ++col)
              if (progressive) {
                scan.Decode(channels[i], plane.At(col, row), bits);
              } else {
                Block temp{};
                scan.Decode(channels[i], temp, bits);
                plane.Render(temp, col, row);
              }
        }
      }
    }
    Require(!scan.remaining);
  }

  void Finish() {
    for (unsigned i = 0; i < count; ++i) {
      auto& plane = planes[i];
      Require(plane.layer[0] >= 0);
      if (progressive)
        for (unsigned y = 0; y < Ceil(plane.h, 8); ++y)
          for (unsigned x = 0; x < Ceil(plane.w, 8); ++x)
            plane.Render(plane.At(x, y), x, y);
    }
    const bool direct =
        count == 3 &&
        ((planes[0].id == 'R' && planes[1].id == 'G' && planes[2].id == 'B') ||
         (!jfif && !transform));
    auto* p = decoder.pixels.get();
    int values[4]{};
    for (unsigned y = 0; y < decoder.header.height; ++y) {
      for (unsigned x = 0; x < decoder.header.width; ++x) {
        for (unsigned i = 0; i < count; ++i) {
          const auto& c = planes[i];
          values[i] = c.Sample(x, y, max_x / c.sx, max_y / c.sy);
        }
        if (count == 1) {
          std::fill_n(p, 3, values[0]);
        } else if (direct || (count == 4 && transform == 0)) {
          std::copy_n(values, 3, p);
        } else {
          const auto luma = values[0] * 4096 + 2048;
          const auto u = values[1] - 128, v = values[2] - 128;
          p[0] = Clip((luma + 5743 * v) >> 12);
          // Match the legacy green channel's 4-bit Cb contribution.
          p[1] = Clip((luma - 2925 * v + ((-1410 * u) & ~255)) >> 12);
          p[2] = Clip((luma + 7258 * u) >> 12);
        }
        if (count == 4 && (transform == 0 || transform == 2))
          for (int i = 0; i < 3; ++i) {
            const int ink = transform == 0 ? p[i] : 255 - p[i];
            p[i] = (ink * values[3] + 127) / 255;
          }
        if (decoder.channels == 4) p[3] = 255;
        p += decoder.channels;
      }
    }
  }

  void Decode(Bytes input) {
    Require(Word(input) == 0xffd8);
    for (;;) {
      unsigned code = Marker(input);
      if (code == 0xd9) {
        Require(count != 0);
        Finish();
        return;
      }
      if (code == 1) continue;
      unsigned size = Word(input);
      Require(size >= 2);
      auto data = Take(input, size - 2);
      if (code == 0xdb) {
        while (!data.empty()) {
          const auto table = Byte(data);
          Require((table & 0xec) == 0);
          auto& q = quant[table & 3];
          for (int pos : kNatural) {
            q[pos] = table >> 4 ? Word(data) : Byte(data);
            Require(q[pos]);
          }
        }
      } else if (code == 0xc4) {
        while (!data.empty()) {
          const auto table = Byte(data);
          Require((table & 0xec) == 0);
          tables[table >> 4][table & 3].Define(data);
        }
      } else if (code == 0xdd) {
        restart = Word(data);
        Require(data.empty());
      } else if (code >= 0xc0 && code <= 0xc2) {
        Start(data, code);
      } else if (code == 0xda) {
        ReadScan(data, input);
      } else if (code == 0xdc) {
        Require(Word(data) == decoder.header.height && data.empty());
      } else if (code == 0xe0 && data.size() >= 5 &&
                 !std::memcmp(data.data(), "JFIF", 5)) {
        jfif = true;
      } else if (code == 0xee && data.size() >= 12 &&
                 !std::memcmp(data.data(), "Adobe", 5)) {
        transform = data[11];
      } else {
        Require(code == 0xfe || (code >= 0xe0 && code <= 0xef));
      }
    }
  }
};
}  // namespace

void Decoder::Jpeg(Bytes source) { Frame{*this}.Decode(source); }
}  // namespace q4t::vision::raster
