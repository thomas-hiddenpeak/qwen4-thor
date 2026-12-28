#include "raster_internal.h"

#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstring>
#include <string_view>

#include "png_crc.h"
#include "q4t/io/inflate.h"

namespace q4t::vision::raster {
namespace {
std::string_view Text(Bytes b) {
  return {reinterpret_cast<const char*>(b.data()), b.size()};
}

// ReadMediaHeader already checked IHDR including legal depth/color pairs.
struct Chunks {
  Bytes palette, alpha, single;
  size_t compressed = 0;

  void Read(Bytes input, int color, int depth) {
    bool after = false, seen_alpha = false;
    while (input.size() >= 12) {
      const size_t n = Big32(input.data());
      Require(n <= input.size() - 12);
      const auto name = Text(input.subspan(4, 4));
      const auto data = input.subspan(8, n);
      Require(PngCrc(input.subspan(4, n + 4)) == Big32(input.data() + 8 + n));
      input = input.subspan(n + 12);
      if (name == "IDAT") {
        Require(!after && (color != 3 || !palette.empty()));
        if (!data.empty()) single = data;
        compressed += n;
        continue;
      }
      if (compressed) after = true;
      if (name == "IEND") {
        Require(!n && compressed >= 6);
        return;
      }
      if (name == "PLTE") {
        Require(!after && palette.empty() && n > 0 && n <= 768 && n % 3 == 0);
        Require(color != 3 || n / 3 <= (1u << depth));
        palette = data;
      } else if (name == "tRNS") {
        Require(!after && !seen_alpha &&
                ((color == 0 && n == 2) || (color == 2 && n == 6) ||
                 (color == 3 && !palette.empty() && n <= palette.size() / 3)));
        seen_alpha = true;
        alpha = data;
      } else {
        Require((name[0] & 32) != 0);
      }
    }
    throw Invalid{};
  }

  // Concatenate only when the encoded stream actually spans chunks.
  Bytes Collect(Bytes input, Decoder& decoder, Pixels* storage) const {
    if (compressed == single.size()) return single;
    *storage = decoder.Allocate(compressed);
    size_t offset = 0;
    while (offset < compressed) {
      const size_t n = Big32(input.data());
      if (Text(input.subspan(4, 4)) == "IDAT") {
        std::memcpy(storage->get() + offset, input.data() + 8, n);
        offset += n;
      }
      input = input.subspan(n + 12);
    }
    return {storage->get(), compressed};
  }
};

void Expand(Bytes z, std::span<uint8_t> buffer) {
  Require((z[0] & 15) == 8 && z[0] <= 0x78 && !(z[1] & 32) &&
          Big16(z.data()) % 31 == 0);
  // The final IDAT can contain unused bytes after Adler-32. Locate the
  // checksum from the end of DEFLATE, even if split between two chunks.
  size_t consumed = 0;
  Require(io::InflateRawPrefix(
      Text(z.subspan(2, z.size() - 6)),
      {reinterpret_cast<char*>(buffer.data()), buffer.size()}, &consumed));
  unsigned a = 1, b = 0;
  for (uint8_t value : buffer) {
    a = (a + value) % 65521;
    b = (b + a) % 65521;
  }
  Require((b << 16 | a) == Big32(z.data() + 2 + consumed));
}

int Paeth(int left, int up, int corner) {
  const int x = up - corner, y = left - corner;
  const int best = std::min({std::abs(x), std::abs(y), std::abs(x + y)});
  if (best == std::abs(x)) return left;
  return best == std::abs(y) ? up : corner;
}
void Reconstruct(unsigned filter, std::span<uint8_t> row, const uint8_t* above,
                 size_t step) {
  Require(filter <= 4);
  if (!filter) return;
  for (size_t i = 0; i < row.size(); ++i) {
    int left = i >= step ? row[i - step] : 0;
    int up = above ? above[i] : 0;
    int corner = above && i >= step ? above[i - step] : 0;
    row[i] += filter == 1   ? left
              : filter == 2 ? up
              : filter == 3 ? (left + up) / 2
                            : Paeth(left, up, corner);
  }
}

struct Pass {
  unsigned x, y, dx, dy;
};
constexpr Pass kPasses[] = {{0, 0, 8, 8}, {4, 0, 8, 8}, {0, 4, 4, 8},
                            {2, 0, 4, 4}, {0, 2, 2, 4}, {1, 0, 2, 2},
                            {0, 1, 1, 2}, {0, 0, 1, 1}};

struct Layout {
  unsigned depth, color, samples;
  const Chunks& chunks;

  void Pixel(const uint8_t* row, size_t index, uint8_t* pixel,
             int count) const {
    auto sample = [&](unsigned component) -> unsigned {
      const size_t n = index * samples + component;
      if (depth == 8) return row[n];
      if (depth == 16) return Big16(row + 2 * n);
      const size_t bit = n * depth;
      return (row[bit / 8] >> (8 - depth - bit % 8)) & ((1u << depth) - 1);
    };
    if (color == 3) {
      const unsigned i = sample(0);
      Require(i < chunks.palette.size() / 3);
      std::memcpy(pixel, chunks.palette.data() + i * 3, 3);
      if (count == 4)
        pixel[3] = i < chunks.alpha.size() ? chunks.alpha[i] : 255;
      return;
    }
    const unsigned base = color & 2 ? 3 : 1;
    bool transparent = !chunks.alpha.empty();
    for (unsigned i = 0; i < base; ++i) {
      const auto raw = sample(i);
      const auto mask = (1u << depth) - 1;
      if (transparent && raw != (Big16(chunks.alpha.data() + 2 * i) & mask))
        transparent = false;
      pixel[i] = depth == 16 ? raw >> 8 : raw * 255 / mask;
    }
    if (base == 1) pixel[2] = pixel[1] = pixel[0];
    if (count == 4)
      pixel[3] =
          color & 4 ? sample(base) >> (depth - 8) : (transparent ? 0 : 255);
  }
};
}  // namespace

void Decoder::Png(Bytes source) {
  const unsigned depth = source[24], color = source[25];
  const unsigned samples = (color & 2 && color != 3 ? 3 : 1) + (color >> 2);
  const unsigned bits = samples * depth;
  const auto passes =
      source[28] ? std::span(kPasses).first(7) : std::span(kPasses).last(1);
  const auto chunks = source.subspan(33);
  Chunks data;
  data.Read(chunks, color, depth);
  const Layout layout{depth, color, samples, data};
  auto rows = [&](auto process) {
    for (auto pass : passes) {
      if (pass.x >= header.width || pass.y >= header.height) continue;
      const size_t n = (header.width - pass.x + pass.dx - 1) / pass.dx;
      const size_t h = (header.height - pass.y + pass.dy - 1) / pass.dy;
      process(pass, n, h, (n * bits + 7) / 8);
    }
  };
  size_t total = 0;
  rows([&](Pass, size_t, size_t h, size_t stride) {
    total += (stride + 1) * h;
  });
  Pixels compressed;
  const auto zlib = data.Collect(chunks, *this, &compressed);
  Pixels raw = Allocate(total);
  std::span scan(raw.get(), total);
  Expand(zlib, scan);
  rows([&](Pass pass, size_t n, size_t h, size_t stride) {
    const uint8_t* above = nullptr;
    for (size_t y = 0; y < h; ++y) {
      auto row = scan.subspan(1, stride);
      Reconstruct(scan[0], row, above, (bits + 7) / 8);
      const size_t first = (pass.y + y * pass.dy) * header.width + pass.x;
      for (size_t x = 0; x < n; ++x)
        layout.Pixel(row.data(), x,
                     pixels.get() + (first + x * pass.dx) * channels, channels);
      above = row.data();
      scan = scan.subspan(stride + 1);
    }
  });
}
}  // namespace q4t::vision::raster
