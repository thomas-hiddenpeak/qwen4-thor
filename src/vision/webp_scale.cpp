// Output conversion for still WebP. The original media contract compares
// exact channel bytes, including fixed-point rounding during resampling.
#include "webp_internal.h"

namespace q4t::vision::webp {
namespace {
constexpr uint64_t kUnit = 1ULL << 32;
uint64_t Round(uint64_t n) { return (n + kUnit / 2) >> 32; }

// Integrate each output interval on the original sample grid. Horizontal
// carry is quantized in sample units, vertical carry in weighted units.
// A smaller chroma plane can instead need interpolation along either axis.
template <class Read>
void Scale(int w, int h, int dw, int dh, Read read, uint8_t* out, int stride,
           int channels = 1) {
  const int weight = w < dw ? dw - 1 : w;
  // Thor's original raster conversion uses Q31 for complete groups
  // of eight channels and Q32 for the final scalar lanes. Emulate that
  // rounding in integers, independent of the compiler's vectorization.
  const auto factor = [=](uint64_t n, int x) {
    return x < (dw * channels / 8) * 8 / channels ? n & ~uint64_t(1) : n;
  };
  std::vector<uint64_t> a(dw), b(dw), sums(dw);
  int previous = -1;
  auto row = [&](int y) {
    if (previous == y) return;
    a.swap(b);
    previous = y;
    for (int x = 0; x < dw; ++x) {
      if (w < dw) {
        const int pos = x * (w - 1);
        const int index = pos / weight, frac = pos % weight;
        b[x] = (weight - frac) * read(index, y) +
               frac * read(std::min(index + 1, w - 1), y);
      } else {
        const int start = x * w, end = start + w;
        const int first = (start + dw - 1) / dw;
        const int last = (end - 1) / dw;
        const int left = first * dw - start;
        const int right = (last + 1) * dw - end;
        uint64_t n =
            left ? Round(uint64_t(read(first - 1, y)) * left * (kUnit / dw))
                 : 0;
        for (int i = first; i <= last; ++i) n += read(i, y);
        b[x] = n * dw - uint64_t(right) * read(last, y);
      }
    }
  };
  int next = 0;
  for (int y = 0; y < dh; ++y) {
    if (h < dh) {
      const int pos = y * (h - 1);
      const int hi = (pos + dh - 2) / (dh - 1);
      while (next <= hi) row(next++);
      const uint64_t fraction = kUnit * (hi * (dh - 1) - pos) / (dh - 1);
      for (int x = 0; x < dw; ++x) {
        const uint64_t value =
            Round(a[x] * fraction + b[x] * (kUnit - fraction));
        out[x * stride] =
            Clip(Round(value * factor(uint32_t(kUnit / weight), x)));
      }
    } else {
      const int end = (y + 1) * h;
      while (next * dh < end) {
        row(next++);
        for (int x = 0; x < dw; ++x) sums[x] += b[x];
      }
      const uint64_t part = (next * dh - end) * (kUnit / dh);
      const uint64_t scale = (kUnit * dh) / (uint64_t(weight) * h);
      for (int x = 0; x < dw; ++x) {
        const auto keep = (b[x] * factor(part, x)) >> 32;
        out[x * stride] = Clip(Round((sums[x] - keep) * factor(scale, x)));
        sums[x] = keep;
      }
    }
    if (y + 1 < dh) out += stride * dw;
  }
}
void Color(int y, int u, int v, uint8_t* out) {
  const int base = (y * 19077) >> 8;
  out[0] = Clip((base + ((v * 26149) >> 8) - 14234) >> 6);
  out[1] = Clip((base - ((u * 6419) >> 8) - ((v * 13320) >> 8) + 8708) >> 6);
  out[2] = Clip((base + ((u * 33050) >> 8) - 17685) >> 6);
}
int Chroma(const Plane& plane, int w, int h, int x, int y) {
  const int u = x / 2, v = y / 2;
  const int s = std::clamp(u + (x % 2 ? 1 : -1), 0, w - 1);
  const int t = std::clamp(v + (y % 2 ? 1 : -1), 0, h - 1);
  return (9 * plane.Get(u, v) + 3 * plane.Get(s, v) + 3 * plane.Get(u, t) +
          plane.Get(s, t) + 8) /
         16;
}
int Multiply(int value, int alpha, bool inverse) {
  if (!alpha || !value) return 0;
  if (alpha == 255) return value;
  constexpr uint64_t unit = 1 << 24;
  const uint64_t factor = inverse ? 255 * unit / alpha : alpha * (unit / 255);
  return Clip((factor * value + unit / 2) >> 24);
}
}  // namespace

void Pack(Pixels& pixels, int w, int h, int dw, int dh, bool preview,
          uint8_t* dst) {
  const int stride = preview ? 4 : 3;
  constexpr int shifts[] = {16, 8, 0, 24};
  if (w == dw && h == dh) {
    for (auto pixel : pixels)
      for (int i = 0; i < stride; ++i) *dst++ = pixel >> shifts[i];
    return;
  }
  // Average premultiplied colors so hidden pixels do not bleed into the
  // thumbnail. Return straight color to the PNG encoder.
  std::vector<uint8_t> alpha(size_t(dw) * dh);
  Scale(
      w, h, dw, dh, [&](int x, int y) { return pixels[y * w + x] >> 24; },
      alpha.data(), 1, 4);
  for (int i = 0; i < 3; ++i) {
    Scale(
        w, h, dw, dh,
        [&](int x, int y) {
          const auto pixel = pixels[y * w + x];
          return Multiply((pixel >> shifts[i]) & 255, pixel >> 24, false);
        },
        dst + i, stride, 4);
  }
  for (auto a : alpha) {
    for (int k = 0; k < 3; ++k) dst[k] = Multiply(dst[k], a, true);
    if (preview) dst[3] = a;
    dst += stride;
  }
}

void Pack(Frame& frame, int w, int h, int dw, int dh, bool preview,
          uint8_t* dst) {
  const int stride = preview ? 4 : 3;
  const int cw = (w + 1) / 2, ch = (h + 1) / 2;
  const bool opaque = frame.alpha.bytes.empty();
  if (w == dw && h == dh) {
    for (int y = 0; y < h; ++y)
      for (int x = 0; x < w; ++x) {
        Color(frame.y.Get(x, y), Chroma(frame.u, cw, ch, x, y),
              Chroma(frame.v, cw, ch, x, y), dst);
        if (preview) dst[3] = opaque ? 255 : frame.alpha.Get(x, y);
        dst += stride;
      }
    return;
  }
  auto plane = [&](const Plane& p, int x, int y, int channel) {
    Scale(
        x, y, dw, dh, [&](int i, int j) { return p.Get(i, j); }, dst + channel,
        stride);
  };
  plane(frame.y, w, h, 0);
  plane(frame.u, cw, ch, 1);
  plane(frame.v, cw, ch, 2);
  if (preview && !opaque) plane(frame.alpha, w, h, 3);
  for (int i = 0; i < dw * dh; ++i) {
    Color(dst[0], dst[1], dst[2], dst);
    if (preview && opaque) dst[3] = 255;
    dst += stride;
  }
}
}  // namespace q4t::vision::webp
