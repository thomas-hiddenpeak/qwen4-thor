// Decode the intra-only VP8 picture carried by a still WebP (RFC 6386).
// The control and coefficient partitions are independently bounded.
#include "webp_internal.h"

#include <cstdlib>

#include "webp_tables.h"

namespace q4t::vision::webp {
namespace {
class Range {
 public:
  explicit Range(Bytes bytes) : data_(bytes) {}
  int Bit(unsigned probability = 128) {
    // Delay normalization until the next symbol. The arithmetic stream
    // needs up to seven trailing zero bits to finish its final interval.
    if (position_ == 0) {
      Require(!data_.empty());
      value_ = data_[0];
      position_ = 8;
    }
    while (range_ < 128) {
      Require(position_ < data_.size() * 8 + 7);
      const auto i = position_++;
      const int bit =
          i / 8 < data_.size() ? (data_[i / 8] >> (7 - i % 8)) & 1 : 0;
      value_ = value_ * 2 + bit;
      range_ *= 2;
    }
    const unsigned split = 1 + (((range_ - 1) * probability) >> 8);
    if (value_ < split) {
      range_ = split;
      return 0;
    }
    value_ -= split;
    range_ -= split;
    return 1;
  }
  int Read(int count) {
    int value = 0;
    while (count--) value = value * 2 + Bit();
    return value;
  }
  int Delta(int n) {
    if (!Bit()) return 0;
    const int value = Read(n);
    return Bit() ? -value : value;
  }

 private:
  Bytes data_;
  size_t position_ = 0;
  unsigned range_ = 255, value_ = 0;
};

struct Options {
  bool map = false, absolute = false, simple = false, skip = false;
  std::array<int, 4> segment_q{}, segment_f{};
  int tree[3]{};
  int level = 0, sharpness = 0, ref_delta = 0, mode_delta = 0;
  int count = 0, base = 0, dq[5]{}, skip_prob = 0;
  std::array<uint8_t, 1056> probs{};
  explicit Options(Range& r) {
    Require(r.Bit() == 0);
    r.Bit();  // Clamping hint.
    if (r.Bit()) {
      map = r.Bit();
      if (r.Bit()) {
        absolute = r.Bit();
        for (auto& v : segment_q) v = r.Delta(7);
        for (auto& v : segment_f) v = r.Delta(6);
      }
      if (map)
        for (auto& p : tree) p = r.Bit() ? r.Read(8) : 255;
    }
    simple = r.Bit();
    level = r.Read(6);
    sharpness = r.Read(3);
    if (r.Bit() && r.Bit()) {
      for (int i = 0; i < 8; ++i) {
        const int delta = r.Delta(6);
        if (i == 0) ref_delta = delta;
        if (i == 4) mode_delta = delta;
      }
    }
    count = 1 << r.Read(2);
    base = r.Read(7);
    for (auto& d : dq) d = r.Delta(4);
    r.Bit();  // Entropy refresh has no successor in a still image.
    for (size_t i = 0; i < probs.size(); ++i)
      probs[i] = r.Bit(kUpdate[i]) ? r.Read(8) : kDefault[i];
    skip = r.Bit();
    if (skip) skip_prob = r.Read(8);
  }
};

struct Quant {
  int dc, ac;
};
struct Edge {
  std::array<int, 4> modes{};
  int y2 = 0;
  std::array<int, 8> nonzero{};
};
enum Mode {
  kFlat,
  kTrue,
  kVertical,
  kHorizontal,
  kDownLeft,
  kDownRight,
  kVerticalRight,
  kVerticalLeft,
  kHorizontalDown,
  kHorizontalUp
};
int Mode4(Range& r, int top, int left) {
  const auto* p = kMode + (top * 10 + left) * 9;
  if (!r.Bit(p[0])) return kFlat;
  if (!r.Bit(p[1])) return kTrue;
  if (!r.Bit(p[2])) return kVertical;
  if (!r.Bit(p[3])) {
    if (!r.Bit(p[4])) return kHorizontal;
    return r.Bit(p[5]) ? kVerticalRight : kDownRight;
  }
  if (!r.Bit(p[6])) return kDownLeft;
  if (!r.Bit(p[7])) return kVerticalLeft;
  return r.Bit(p[8]) ? kHorizontalUp : kHorizontalDown;
}

struct Macroblock {
  bool small, skip;
  int segment, luma = kFlat, chroma;
  int modes[16]{};
  Macroblock(Range& r, const Options& o, Edge& top, Edge& left) {
    segment = o.map
                  ? (r.Bit(o.tree[0]) ? 2 + r.Bit(o.tree[2]) : r.Bit(o.tree[1]))
                  : 0;
    skip = o.skip && r.Bit(o.skip_prob);
    small = !r.Bit(145);
    if (small) {
      for (int y = 0; y < 4; ++y)
        for (int x = 0; x < 4; ++x) {
          const int mode = Mode4(r, top.modes[x], left.modes[y]);
          modes[4 * y + x] = top.modes[x] = left.modes[y] = mode;
        }
    } else {
      luma = r.Bit(156) ? (r.Bit(128) ? kTrue : kHorizontal)
                        : (r.Bit(163) ? kVertical : kFlat);
      top.modes.fill(luma);
      left.modes.fill(luma);
    }
    chroma = !r.Bit(142)   ? kFlat
             : !r.Bit(114) ? kVertical
             : !r.Bit(183) ? kHorizontal
                           : kTrue;
  }
};

int Magnitude(Range& r, const uint8_t* p) {
  if (!r.Bit(p[2])) return 1;
  if (!r.Bit(p[3])) return r.Bit(p[4]) ? 3 + r.Bit(p[5]) : 2;
  int category;
  if (!r.Bit(p[6]))
    category = r.Bit(p[7]);
  else
    category = r.Bit(p[8]) ? 4 + r.Bit(p[10]) : 2 + r.Bit(p[9]);
  constexpr int starts[] = {5, 7, 11, 19, 35, 67};
  constexpr uint8_t tail[6][11] = {
      {159},
      {165, 145},
      {173, 148, 140},
      {176, 155, 140, 135},
      {180, 157, 141, 134, 130},
      {254, 254, 243, 230, 196, 177, 153, 140, 133, 130, 129}};
  int extra = 0;
  for (auto prob : tail[category]) {
    if (!prob) break;
    extra = extra * 2 + r.Bit(prob);
  }
  return starts[category] + extra;
}

using Block = std::array<int, 16>;
bool Coefficients(Range& r, const Options& o, int type, int context,
                  Quant quant, Block& c) {
  constexpr int bands[] = {0, 1, 2, 3, 6, 4, 5, 6, 6, 6, 6, 6, 6, 6, 6, 7};
  constexpr int zigzag[] = {0, 1,  4,  8,  5, 2,  3,  6,
                            9, 12, 13, 10, 7, 11, 14, 15};
  bool zero = false, any = false;
  for (int i = type == 0 ? 1 : 0; i < 16; ++i) {
    const auto* p = o.probs.data() + ((type * 8 + bands[i]) * 3 + context) * 11;
    if (!zero && !r.Bit(p[0])) break;
    zero = !r.Bit(p[1]);
    if (zero) {
      context = 0;
      continue;
    }
    const int magnitude = Magnitude(r, p);
    const int signed_value = r.Bit() ? -magnitude : magnitude;
    c[zigzag[i]] =
        static_cast<int16_t>(signed_value * (i ? quant.ac : quant.dc));
    context = magnitude == 1 ? 1 : 2;
    any = true;
  }
  return any;
}

int Mul(int a, int b) { return int((int64_t(a) * b) >> 16); }
void Inverse(Block& values, bool walsh) {
  Block temp{};
  for (int pass = 0; pass < 2; ++pass) {
    auto& from = pass ? temp : values;
    auto& to = pass ? values : temp;
    for (int i = 0; i < 4; ++i) {
      const int x = from[i], y = from[i + 4], z = from[i + 8], w = from[i + 12];
      const int a = x + (walsh ? w : z), b = x - (walsh ? w : z);
      const int c = walsh ? y - z : Mul(y, 35468) - Mul(w, 85627);
      const int d = walsh ? y + z : Mul(y, 85627) + Mul(w, 35468);
      to[4 * i] = a + d;
      to[4 * i + 1] = b + c;
      to[4 * i + 2] = walsh ? a - d : b - c;
      to[4 * i + 3] = walsh ? b - c : a - d;
    }
  }
  for (auto& v : values) v = (v + (walsh ? 3 : 4)) >> 3;
}

void Large(Plane& plane, int x, int y, int size, int mode) {
  int total = 0;
  for (int i = 0; i < size; ++i) {
    if (x) total += plane.Get(x - 1, y + i);
    if (y) total += plane.Get(x + i, y - 1);
  }
  const int n = size * ((x != 0) + (y != 0));
  const int dc = n ? (total + n / 2) / n : 128;
  const int corner = !y ? 127 : !x ? 129 : plane.Get(x - 1, y - 1);
  for (int j = 0; j < size; ++j) {
    const int l = x ? plane.Get(x - 1, y + j) : 129;
    auto* dst = plane.At(x, y + j);
    for (int i = 0; i < size; ++i) {
      const int t = y ? plane.Get(x + i, y - 1) : 127;
      dst[i] = mode == kFlat         ? dc
               : mode == kVertical   ? t
               : mode == kHorizontal ? l
                                     : Clip(l + t - corner);
    }
  }
}

void Small(Plane& plane, int x, int y, int mode) {
  // The rightmost subblocks all reference the above-right macroblock,
  // even below the top row of this macroblock.
  std::array<int, 13> storage{};
  int* e = storage.data() + 4;
  e[0] = !y ? 127 : !x ? 129 : plane.Get(x - 1, y - 1);
  int sum = 0;
  for (int i = 0; i < 4; ++i) {
    e[-1 - i] = x ? plane.Get(x - 1, y + i) : 129;
    e[1 + i] = y ? plane.Get(x + i, y - 1) : 127;
    sum += e[-1 - i] + e[1 + i];
    int row = (x % 16 == 12 ? y & ~15 : y);
    e[5 + i] =
        row ? plane.Get(std::min(x + 4 + i, plane.stride - 1), row - 1) : 127;
  }
  const auto sample = [&](int n) { return e[std::clamp(n, -4, 8)]; };
  const auto half = [&](int index, int du) {
    return (sample(index) + sample(index + du) + 1) / 2;
  };
  const auto smooth = [&](int k) {
    return (sample(k - 1) + 2 * sample(k) + sample(k + 1) + 2) / 4;
  };
  for (int j = 0; j < 4; ++j) {
    auto* dst = plane.At(x, y + j);
    for (int i = 0; i < 4; ++i) {
      int value = 0;
      switch (mode) {
        case kFlat:
          value = (sum + 4) / 8;
          break;
        case kTrue:
          value = Clip(e[1 + i] + e[-1 - j] - e[0]);
          break;
        case kVertical:
          value = smooth(i + 1);
          break;
        case kHorizontal:
          value = smooth(-1 - j);
          break;
        case kDownLeft:
          value = smooth(i + j + 2);
          break;
        case kDownRight:
          value = smooth(i - j);
          break;
        case kVerticalRight:
        case kHorizontalDown: {
          int step = mode == kVerticalRight ? 1 : -1;
          int offset = step == 1 ? 2 * i - j : 2 * j - i;
          if (offset < 0)
            value = smooth(step * (offset + 1));
          else if (offset & 1)
            value = smooth(step * (offset / 2 + 1));
          else
            value = half(step * (offset / 2), step);
          break;
        }
        case kVerticalLeft: {
          int k = 2 * i + j;
          value = k >= 8  ? smooth(k - 2)
                  : k & 1 ? smooth(k / 2 + 2)
                          : half(k / 2 + 1, 1);
          break;
        }
        case kHorizontalUp: {
          int k = 2 * j + i;
          value = k & 1 ? smooth(-2 - k / 2) : half(-1 - k / 2, -1);
          break;
        }
      }
      dst[i] = value;
    }
  }
}

bool Reconstruct(Frame& frame, Range& data, const Options& o,
                 const Macroblock& mb, Edge& top, Edge& left, int mx, int my) {
  const int q = o.segment_q[mb.segment] + (o.absolute ? 0 : o.base);
  auto dc = [&](int delta) { return int(kDc[std::clamp(q + delta, 0, 127)]); };
  auto ac = [&](int delta) { return int(kAc[std::clamp(q + delta, 0, 127)]); };
  bool any = false;
  Block y2{};
  if (!mb.small) {
    const Quant quant{2 * dc(o.dq[1]), std::max(8, ac(o.dq[2]) * 155 / 100)};
    any = !mb.skip && Coefficients(data, o, 1, top.y2 + left.y2, quant, y2);
    top.y2 = left.y2 = any;
    if (any) Inverse(y2, true);
    Large(frame.y, mx * 16, my * 16, 16, mb.luma);
  }
  for (int p = 0; p < 3; ++p) {
    Plane& plane = p == 0 ? frame.y : p == 1 ? frame.u : frame.v;
    const int n = p ? 2 : 4;
    const int offset = p ? 2 + 2 * p : 0;
    const int bx = mx * 4 * n, by = my * 4 * n;
    if (p) Large(plane, bx, by, 8, mb.chroma);
    const Quant quant = p ? Quant{std::min(132, dc(o.dq[3])), ac(o.dq[4])}
                          : Quant{dc(o.dq[0]), ac(0)};
    for (int y = 0; y < n; ++y)
      for (int x = 0; x < n; ++x) {
        const int i = 4 * y + x;
        const int u = bx + 4 * x, v = by + 4 * y;
        if (!p && mb.small) Small(plane, u, v, mb.modes[i]);
        Block block{};
        if (!p) block[0] = y2[i];
        int& a = top.nonzero[offset + x];
        int& b = left.nonzero[offset + y];
        a = b = !mb.skip && Coefficients(data, o,
                                         p          ? 2
                                         : mb.small ? 3
                                                    : 0,
                                         a + b, quant, block);
        any |= a;
        if (a || block[0]) {
          Inverse(block, false);
          for (int j = 0; j < 4; ++j) {
            auto* dst = plane.At(u, v + j);
            for (int k = 0; k < 4; ++k)
              dst[k] = Clip(dst[k] + block[4 * j + k]);
          }
        }
      }
  }
  return any || mb.small;
}

struct Filter {
  int level, inner, hev;
  bool simple, inside;
  void EdgeLine(uint8_t* q, int stride, bool outer) const {
    const int p0 = q[-stride], p1 = q[-2 * stride], q0 = q[0], q1 = q[stride];
    const int bound = 2 * level + inner + (outer ? 4 : 0);
    if (2 * std::abs(q0 - p0) + std::abs(q1 - p1) / 2 > bound) return;
    if (!simple) {
      for (int i = 1; i <= 3; ++i)
        if (std::abs(q[i * stride] - q[(i - 1) * stride]) > inner ||
            std::abs(q[-i * stride] - q[(-i - 1) * stride]) > inner)
          return;
    }
    const bool high =
        simple || std::abs(p0 - p1) > hev || std::abs(q0 - q1) > hev;
    const auto clamp = [](int n) { return std::clamp(n, -128, 127); };
    const int d = clamp(3 * (q0 - p0) + ((outer || high) ? clamp(p1 - q1) : 0));
    if (outer && !high) {
      for (int i = 0; i < 3; ++i) {
        const int change = (63 + d * 9 * (3 - i)) >> 7;
        q[i * stride] = Clip(q[i * stride] - change);
        q[(-i - 1) * stride] = Clip(q[(-i - 1) * stride] + change);
      }
    } else {
      const int shift = clamp(d + 4) >> 3;
      q[0] = Clip(q0 - shift);
      q[-stride] = Clip(p0 + (clamp(d + 3) >> 3));
      if (!high) {
        const int small = (shift + 1) >> 1;
        q[stride] = Clip(q1 - small);
        q[-2 * stride] = Clip(p1 + small);
      }
    }
  }
  void Apply(Plane& plane, int x, int y, int n) const {
    auto* start = plane.At(x * n, y * n);
    for (int direction = 0; direction < 2; ++direction) {
      const int along = direction ? 1 : plane.stride;
      const int across = direction ? plane.stride : 1;
      for (int k = (direction ? y : x) ? 0 : 4; k < n; k += 4) {
        if (k && !inside) break;
        for (int i = 0; i < n; ++i)
          EdgeLine(start + k * across + i * along, across, k == 0);
      }
    }
  }
};

Filter Strength(const Options& opt, const Macroblock& mb, bool inside) {
  int n = opt.segment_f[mb.segment] + (opt.absolute ? 0 : opt.level);
  n = std::clamp(n + opt.ref_delta + (mb.small ? opt.mode_delta : 0), 0, 63);
  int inner = n;
  if (opt.sharpness)
    inner = std::min(9 - opt.sharpness, n >> (opt.sharpness > 4 ? 2 : 1));
  return {n, std::max(inner, 1),
          n >= 40   ? 2
          : n >= 15 ? 1
                    : 0,
          opt.simple, inside};
}
}  // namespace

Frame KeyFrame(Bytes bytes, int w, int h, bool filter) {
  Require(bytes.size() >= 10);
  const auto tag = Little(bytes, 3);
  const size_t first = tag >> 5;
  Require((tag & 0x19) == 0x10 && Little(bytes.subspan(3), 3) == 0x2a019d &&
          (Little(bytes.subspan(6), 2) & 0x3fff) == unsigned(w) &&
          (Little(bytes.subspan(8), 2) & 0x3fff) == unsigned(h) &&
          first <= bytes.size() - 10);
  Range modes(bytes.subspan(10, first));
  Options opt(modes);
  const auto sizes = bytes.subspan(10 + first);
  Require(sizes.size() >= 3u * (opt.count - 1));
  auto payload = sizes.subspan(3 * (opt.count - 1));
  std::vector<Range> parts;
  for (int i = 0; i < opt.count; ++i) {
    const auto size =
        i + 1 == opt.count ? payload.size() : Little(sizes.subspan(3 * i), 3);
    Require(size <= payload.size());
    parts.emplace_back(payload.first(size));
    payload = payload.subspan(size);
  }
  const int cols = (w + 15) / 16, rows = (h + 15) / 16;
  Frame frame;
  frame.y.Allocate(cols * 16, rows * 16);
  frame.u.Allocate(cols * 8, rows * 8);
  frame.v.Allocate(cols * 8, rows * 8);
  std::vector<Edge> top(cols);
  std::vector<Filter> filters;
  filters.reserve(size_t(cols) * rows);
  for (int y = 0; y < rows; ++y) {
    Edge left;
    auto& data = parts[y % opt.count];
    for (int x = 0; x < cols; ++x) {
      Macroblock mb(modes, opt, top[x], left);
      const bool inside = Reconstruct(frame, data, opt, mb, top[x], left, x, y);
      filters.push_back(Strength(opt, mb, inside));
    }
  }
  if (!filter) return frame;
  // Intra prediction always uses the unfiltered neighbors.
  for (int y = 0; y < rows; ++y)
    for (int x = 0; x < cols; ++x) {
      const auto& f = filters[y * cols + x];
      if (!f.level || !opt.level) continue;
      f.Apply(frame.y, x, y, 16);
      if (!f.simple) {
        f.Apply(frame.u, x, y, 8);
        f.Apply(frame.v, x, y, 8);
      }
    }
  return frame;
}
}  // namespace q4t::vision::webp
