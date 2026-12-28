#include "q4t/io/zip_decode.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <utility>
#include <vector>

#include "q4t/io/deflate.h"
#include "q4t/trace/sha256.h"

namespace q4t::io {
namespace {
using View = std::string_view;
struct Invalid {};
void Check(bool condition) {
  if (!condition) throw Invalid{};
}
uint32_t Little(View bytes) {
  Check(bytes.size() >= 4);
  uint32_t value = 0;
  for (int i = 3; i >= 0; --i)
    value = (value << 8) | static_cast<uint8_t>(bytes[i]);
  return value;
}

struct Probability {
  unsigned zero = 1024;
};
class Range {
 public:
  explicit Range(View input) : input_(input) {
    Check(Byte() == 0);
    for (int i = 0; i < 4; ++i) value_ = (value_ << 8) | Byte();
    Check(value_ < width_);
  }
  unsigned Bit(Probability& p) {
    const uint32_t split = (width_ >> 11) * p.zero;
    const unsigned bit = value_ >= split;
    if (bit) {
      width_ -= split;
      value_ -= split;
      p.zero -= p.zero >> 5;
    } else {
      width_ = split;
      p.zero += (2048 - p.zero) >> 5;
    }
    Normalize();
    return bit;
  }
  unsigned Direct(unsigned n) {
    unsigned value = 0;
    while (n--) {
      width_ >>= 1;
      const unsigned bit = value_ >= width_;
      if (bit) value_ -= width_;
      Check(value_ < width_);
      value = (value << 1) | bit;
      Normalize();
    }
    return value;
  }
  bool Finished() const { return !value_ && input_.empty(); }

 private:
  unsigned Byte() {
    Check(!input_.empty());
    const auto next = static_cast<uint8_t>(input_.front());
    input_.remove_prefix(1);
    return next;
  }
  void Normalize() {
    if (width_ < (1u << 24)) {
      width_ <<= 8;
      value_ = (value_ << 8) | Byte();
    }
  }
  View input_;
  uint32_t value_ = 0;
  uint32_t width_ = UINT32_MAX;
};

template <unsigned Bits>
struct Tree {
  std::array<Probability, 1u << Bits> nodes;
  unsigned Decode(Range* range) {
    unsigned i = 1;
    while (i < nodes.size()) i = i * 2 + range->Bit(nodes[i]);
    return i - nodes.size();
  }
};
unsigned Reverse(Range* range, Probability* nodes, unsigned bits) {
  unsigned i = 1, result = 0;
  for (unsigned j = 0; j < bits; ++j) {
    auto bit = range->Bit(nodes[i - 1]);
    i = i * 2 + bit;
    result |= bit << j;
  }
  return result;
}
struct Lengths {
  Probability large, upper;
  Tree<3> low[16], mid[16];
  Tree<8> high;
  unsigned Read(Range* range, unsigned pos) {
    if (!range->Bit(large)) return 2 + low[pos].Decode(range);
    if (!range->Bit(upper)) return 10 + mid[pos].Decode(range);
    return 18 + high.Decode(range);
  }
};
struct Models {
  Probability match[12][16], repeat[12], recent[12], second[12], third[12];
  Probability long_repeat[12][16], small[114], align[15];
  Tree<6> slots[4];
  Lengths normal, recycled;
};

class Decoder {
 public:
  explicit Decoder(uint32_t dictionary)
      : dictionary_(std::max(dictionary, 4096u)) {}
  void Properties(unsigned code) {
    Check(code < 225);
    lc_ = code % 9;
    code /= 9;
    const unsigned lp = code % 5;
    Check(lp + lc_ <= 4);
    literal_mask_ = (1u << lp) - 1;
    pos_mask_ = (1u << (code / 5)) - 1;
    literal_.resize(0x300u << (lp + lc_));
    Reset();
  }
  void Reset() {
    state_ = 0;
    recent_.fill(0);
    models_ = {};
    std::fill(literal_.begin(), literal_.end(), Probability{});
  }
  void StartDictionary(size_t begin) { start_ = begin; }

  // Raw ZIP members can signal end with distance UINT32_MAX. LZMA2
  // chunks have a declared output length and no marker.
  void Expand(View data, size_t limit, bool marker, const ZipActive& active,
              std::string* out, bool chunk = false) {
    Range range(data);
    size_t poll = 0;
    for (;;) {
      if (out->size() >= poll) {
        Check(!active || active());
        poll = out->size() + 65536;
      }
      if (!marker && out->size() == limit && range.Finished()) break;
      const auto pos = Position(*out) & pos_mask_;
      if (!range.Bit(models_.match[state_][pos])) {
        Check(out->size() < limit);
        Literal(&range, out);
        state_ = state_ < 4 ? 0 : state_ < 10 ? state_ - 3 : state_ - 6;
        continue;
      }
      unsigned length;
      if (!range.Bit(models_.repeat[state_])) {
        length = models_.normal.Read(&range, pos);
        const auto distance = Distance(&range, length);
        if (distance == UINT32_MAX) {
          Check(!chunk && out->size() == limit && range.Finished());
          break;
        }
        Update(3, distance);
        state_ = state_ < 7 ? 7 : 10;
      } else {
        bool single = false;
        if (!range.Bit(models_.recent[state_])) {
          single = !range.Bit(models_.long_repeat[state_][pos]);
        } else {
          const unsigned i = !range.Bit(models_.second[state_])  ? 1
                             : !range.Bit(models_.third[state_]) ? 2
                                                                 : 3;
          Update(i, recent_[i]);
        }
        length = single ? 1 : models_.recycled.Read(&range, pos);
        state_ = state_ < 7 ? (single ? 9 : 8) : 11;
      }
      Check(length <= limit - out->size());
      size_t from = Source(*out);
      for (unsigned i = 0; i < length; ++i) out->push_back((*out)[from + i]);
    }
  }

 private:
  size_t Position(const std::string& out) const { return out.size() - start_; }
  size_t Source(const std::string& out) const {
    Check(recent_[0] < dictionary_ && recent_[0] < Position(out));
    return out.size() - recent_[0] - 1;
  }
  void Update(unsigned index, uint32_t distance) {
    for (unsigned i = index; i > 0; --i) recent_[i] = recent_[i - 1];
    recent_[0] = distance;
  }
  void Literal(Range* range, std::string* out) {
    Check(!literal_.empty());
    const auto pos = Position(*out);
    unsigned previous = pos ? static_cast<uint8_t>(out->back()) : 0;
    const auto context =
        ((pos & literal_mask_) << lc_) | (previous >> (8 - lc_));
    auto* tree = literal_.data() + context * 0x300;
    unsigned code = 1;
    if (state_ >= 7) {
      unsigned match = static_cast<uint8_t>((*out)[Source(*out)]);
      while (code < 256) {
        const auto bit = (match >> 7) & 1;
        match <<= 1;
        const auto value = range->Bit(tree[256 + (bit << 8) + code]);
        code = code * 2 + value;
        if (bit != value) break;
      }
    }
    while (code < 256) code = code * 2 + range->Bit(tree[code]);
    out->push_back(static_cast<char>(code - 256));
  }
  uint32_t Distance(Range* range, unsigned length) {
    const auto slot = models_.slots[std::min(3u, length - 2)].Decode(range);
    if (slot < 4) return slot;
    const unsigned bits = (slot >> 1) - 1;
    const uint32_t base = (2u | (slot & 1)) << bits;
    if (slot < 14)
      return base + Reverse(range, models_.small + (base - slot), bits);
    const auto upper = range->Direct(bits - 4);
    return base + (upper << 4) + Reverse(range, models_.align, 4);
  }
  uint32_t dictionary_;
  unsigned state_ = 0, lc_ = 0, literal_mask_ = 0, pos_mask_ = 0;
  size_t start_ = 0;
  std::array<uint32_t, 4> recent_{};
  Models models_;
  std::vector<Probability> literal_;
};

View Take(View* data, size_t count) {
  Check(count <= data->size());
  auto result = data->substr(0, count);
  data->remove_prefix(count);
  return result;
}
unsigned Byte(View* data) {
  return static_cast<uint8_t>(Take(data, 1).front());
}
unsigned Size16(View* data) {
  unsigned high = Byte(data);
  return 1 + (high << 8) + Byte(data);
}
uint64_t Integer(View* data) {
  uint64_t result = 0;
  for (unsigned shift = 0; shift < 63; shift += 7) {
    unsigned b = Byte(data);
    Check(!shift || b != 0);
    result |= uint64_t{b & 127} << shift;
    if (!(b & 128)) return result;
  }
  throw Invalid{};
}

void Lzma2(View data, uint32_t dictionary, size_t limit,
           const ZipActive& active, std::string* out) {
  Decoder decoder(dictionary);
  bool need_dictionary = true, need_properties = true, need_state = true;
  for (;;) {
    Check(!active || active());
    const unsigned code = Byte(&data);
    if (!code) break;
    if (code == 1 || code >= 224) {
      decoder.StartDictionary(out->size());
      need_dictionary = false;
      need_properties = true;
    }
    Check(!need_dictionary);
    if (code == 1 || code == 2) {
      const auto count = Size16(&data);
      Check(count <= limit - out->size());
      out->append(Take(&data, count));
      need_state = true;
      continue;
    }
    Check(code >= 128);
    const auto count = ((code & 31) << 16) + Size16(&data);
    Check(count <= limit - out->size());
    const auto compressed = Size16(&data);
    if (code >= 192) {
      decoder.Properties(Byte(&data));
      need_properties = need_state = false;
    } else if (code >= 160) {
      decoder.Reset();
      need_state = false;
    }
    Check(!need_state && !need_properties);
    decoder.Expand(Take(&data, compressed), out->size() + count, false, active,
                   out, true);
  }
  Check(data.empty() && out->size() == limit);
}

uint64_t Crc64(View data) {
  static constexpr auto table = [] {
    std::array<uint64_t, 256> lut{};
    for (unsigned i = 0; i < 256; ++i) {
      uint64_t n = i;
      for (unsigned j = 0; j < 8; ++j)
        n = (n >> 1) ^ ((n & 1) ? 0xc96c5795d7870f42ULL : 0);
      lut[i] = n;
    }
    return lut;
  }();
  uint64_t crc = UINT64_MAX;
  for (unsigned char byte : data) crc = (crc >> 8) ^ table[(crc ^ byte) & 255];
  return ~crc;
}

void Zeros(View padding) {
  Check(padding.find_first_not_of('\0') == View::npos);
}
void CheckBlock(View value, View sum) {
  if (sum.empty()) return;
  if (sum.size() == 4)
    Check(Little(sum) == PngCrc32(value));
  else if (sum.size() == 8) {
    const auto crc = Crc64(value);
    Check(Little(sum) == static_cast<uint32_t>(crc) &&
          Little(sum.substr(4)) == crc >> 32);
  } else {
    const auto digest = trace::Sha256(
        {reinterpret_cast<const uint8_t*>(value.data()), value.size()});
    Check(sum ==
          View(reinterpret_cast<const char*>(digest.data()), digest.size()));
  }
}

// XZ filters operate on one decoded block. Offsets wrap at 32 bits.
struct Filter {
  unsigned kind;
  uint32_t base;
};
Filter ReadFilter(View* fields) {
  auto kind = Integer(fields);
  auto count = Integer(fields);
  if (kind == 3) {
    Check(count == 1);
    return {3, Byte(fields) + 1};
  }
  constexpr unsigned alignment[] = {1, 4, 16, 4, 2, 4, 4};
  Check(kind >= 4 && kind <= 10 && (count == 0 || count == 4));
  const uint32_t base = count ? Little(Take(fields, 4)) : 0;
  Check(base % alignment[kind - 4] == 0);
  return {static_cast<unsigned>(kind), base};
}

void SetWord(uint8_t* dst, uint32_t word, bool big = false) {
  for (int j = 0; j < 4; ++j) dst[big ? 3 - j : j] = word >> (8 * j);
}

void IntelBranches(uint8_t* data, size_t length, uint32_t base,
                   const ZipActive& active) {
  // Track possible overlaps with the last three rejected displacements.
  // If the selected byte becomes a sign extension, undo the alternate
  // encoding before restoring the signed 25-bit displacement.
  unsigned recent = 0;
  size_t poll = 0;
  auto sign = [](uint8_t b) { return b == 0 || b == 255; };
  for (size_t i = 0; i + 5 <= length; ++i) {
    if (i >= poll) {
      Check(!active || active());
      poll = i + 65536;
    }
    auto* p = data + i;
    const bool branch = (*p & 254) == 0xe8;
    const unsigned k = recent / 2;
    if (!branch || !sign(p[4]) ||
        (recent && ((recent & (recent - 1)) || sign(p[1 + k])))) {
      recent = (recent >> 1) | (branch ? 4u : 0u);
      continue;
    }
    const uint32_t pc = base + i + 5;
    uint32_t rel =
        (p[1] | (p[2] << 8) | (p[3] << 16) | (uint32_t{p[4]} << 24)) - pc;
    if (recent && sign(rel >> (k * 8))) {
      const uint32_t mask = (1u << (8 * (k + 1))) - 1;
      rel = (rel ^ mask) - pc;
    }
    SetWord(p + 1, (rel & 0xffffffu) - (rel & 0x1000000u));
    recent = 0;
    i += 4;
  }
}

void ItaniumBundle(uint8_t* bundle, uint32_t pc) {
  // The template specifies which of the three 41-bit slots can branch.
  constexpr unsigned slots[] = {0, 0, 0, 0, 0, 0, 0, 0, 4, 6, 0, 7, 4, 0, 4, 0};
  const unsigned mask = slots[(bundle[0] & 31) >> 1];
  for (unsigned s = 0; s < 3; ++s) {
    if (!(mask & (1u << s))) continue;
    const unsigned bit = 5 + s * 41;
    auto* start = bundle + bit / 8;
    uint64_t window = 0;
    for (int j = 5; j >= 0; --j) window = window * 256 + start[j];
    const uint64_t inst = window >> (bit % 8);
    if (((inst >> 37) & 15) != 5 || ((inst >> 9) & 7)) continue;
    const uint32_t target =
        ((inst >> 13) & 0xfffff) | ((inst >> 16) & 0x100000);
    const uint64_t distance = (target - (pc >> 4)) & 0x1fffff;
    const auto fields = ((distance & 0xfffff) << 13) | ((distance >> 20) << 36);
    constexpr uint64_t imm = (0xfffffull << 13) | (1ull << 36);
    window ^= ((inst ^ fields) & imm) << (bit % 8);
    for (int j = 0; j < 6; ++j) start[j] = window >> (8 * j);
  }
}

void InvertFilter(Filter f, size_t from, std::string* out,
                  const ZipActive& active) {
  auto* bytes = reinterpret_cast<uint8_t*>(out->data() + from);
  const auto length = out->size() - from;
  if (f.kind == 3) {
    for (size_t i = f.base; i < length; ++i) {
      if (!(i & 65535)) Check(!active || active());
      bytes[i] += bytes[i - f.base];
    }
    return;
  }
  if (f.kind == 4) return IntelBranches(bytes, length, f.base, active);
  const size_t width = f.kind == 6 ? 16 : 4;
  for (size_t i = 0; i + width <= length;) {
    if (!(i & 65535)) Check(!active || active());
    auto* p = bytes + i;
    uint32_t pc = f.base + i;
    i += width;
    if (f.kind == 6) {
      ItaniumBundle(p, pc);
      continue;
    }
    if (f.kind == 8) {
      if ((p[1] >> 3) != 30 || (p[3] >> 3) != 31) {
        i -= 2;
        continue;
      }
      unsigned addr =
          ((p[1] & 7) << 19) | (p[0] << 11) | ((p[3] & 7) << 8) | p[2];
      addr -= (pc + 4) >> 1;
      p[0] = addr >> 11;
      p[1] = 0xf0 | ((addr >> 19) & 7);
      p[2] = addr;
      p[3] = 0xf8 | ((addr >> 8) & 7);
      continue;
    }
    if (f.kind == 5 || f.kind == 9) {
      uint32_t op = (uint32_t{p[0]} << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
      if (f.kind == 5 && (op & 0xfc000003) == 0x48000001)
        SetWord(p, 0x48000000 | ((op - pc) & 0x03ffffff), true);
      if (f.kind == 9 && (op >> 22 == 0x100 || op >> 22 == 0x1ff)) {
        const auto disp = op - (pc >> 2);
        SetWord(
            p,
            0x40000000 | (((disp & 0x3fffff) - (disp & 0x400000)) & 0x3fffffff),
            true);
      }
      continue;
    }
    const auto op = Little(View(reinterpret_cast<const char*>(p), 4));
    if (f.kind == 7) {
      if (p[3] == 0xeb)
        SetWord(p, 0xeb000000 | ((op - ((pc + 8) >> 2)) & 0xffffff));
    } else if (op >> 26 == 0x25) {
      SetWord(p, 0x94000000 | ((op - (pc >> 2)) & 0x3ffffff));
    } else if ((op & 0x9f000000) == 0x90000000) {
      // AArch64 ADRP. Only signed 18-bit page deltas are converted.
      auto pages = ((op >> 29) & 3) | ((op >> 3) & 0x1ffffc);
      if (((pages + 0x20000) & 0x1fffff) >= 0x40000) continue;
      pages -= pc >> 12;
      pages = (pages & 0x1ffff) - (pages & 0x20000);
      SetWord(p, (op & 0x9f00001f) | ((pages & 3) << 29) |
                     ((pages & 0x1ffffc) << 3));
    }
  }
}

void XzBlock(View* blocks, size_t unpadded, size_t expected, size_t checksum,
             const ZipActive& active, std::string* out) {
  Check(!blocks->empty());
  const size_t length = (static_cast<uint8_t>(blocks->front()) + 1u) * 4;
  Check(length >= 8 && unpadded >= length + checksum);
  const auto header = Take(blocks, length);
  View fields = header.substr(0, length - 4);
  Check(PngCrc32(fields) == Little(header.substr(length - 4)));
  fields.remove_prefix(1);
  const auto flags = Byte(&fields);
  Check(!(flags & 0x3c));
  const auto compressed = unpadded - length - checksum;
  if (flags & 64) Check(Integer(&fields) == compressed);
  if (flags & 128) Check(Integer(&fields) == expected);
  std::array<Filter, 3> filters{};
  unsigned count = flags & 3;
  for (unsigned i = 0; i < count; ++i) filters[i] = ReadFilter(&fields);
  Check(Integer(&fields) == 0x21);
  Check(Integer(&fields) == 1);
  const auto property = Byte(&fields);
  Check(property <= 40);
  Zeros(fields);
  const uint32_t dictionary = property == 40 ? UINT32_MAX
                                             : (2u + (property & 1))
                                                   << (property / 2 + 11);
  const size_t from = out->size();
  Lzma2(Take(blocks, compressed), dictionary, from + expected, active, out);
  Zeros(Take(blocks, (4 - compressed % 4) % 4));
  while (count) InvertFilter(filters[--count], from, out, active);
  CheckBlock(View(*out).substr(from), Take(blocks, checksum));
}

void XzStream(View data, size_t size, const ZipActive& active,
              std::string* out) {
  Check(data.size() % 4 == 0);
  while (data.ends_with(View("\0\0\0\0", 4))) data.remove_suffix(4);
  Check(data.size() >= 32 &&
        data.starts_with(View("\xfd"
                              "7zXZ\0",
                              6)) &&
        data.ends_with("YZ"));
  const View flags = data.substr(6, 2);
  Check(!flags[0] && PngCrc32(flags) == Little(data.substr(8)));
  const unsigned check = static_cast<uint8_t>(flags[1]);
  Check(check == 0 || check == 1 || check == 4 || check == 10);
  const unsigned checksum = check == 0   ? 0
                            : check == 1 ? 4
                            : check == 4 ? 8
                                         : 32;
  const auto footer = data.substr(data.size() - 12);
  Check(footer.substr(8, 2) == flags &&
        Little(footer) == PngCrc32(footer.substr(4, 6)));
  const size_t length = 4 * (1ULL + Little(footer.substr(4)));
  data.remove_prefix(12);
  data.remove_suffix(12);
  Check(length >= 8 && length <= data.size());
  View index = data.substr(data.size() - length, length - 4);
  Check(Little(data.substr(data.size() - 4)) == PngCrc32(index));
  data.remove_suffix(length);
  Check(!Byte(&index));
  const auto count = Integer(&index);
  Check(count <= index.size() / 2);
  for (uint64_t i = 0; i < count; ++i) {
    Check(!active || active());
    auto unpadded = Integer(&index);
    auto expected = Integer(&index);
    Check(unpadded <= data.size() && expected <= size - out->size());
    XzBlock(&data, unpadded, expected, checksum, active, out);
  }
  Check(index.size() < 4 && data.empty() && out->size() == size);
  Zeros(index);
}

}  // namespace

ZipDecoded ReadZipLzma(std::string_view data, size_t size, bool end_marker,
                       const ZipActive& active, std::string* output) {
  try {
    Check(output && data.size() >= 9 && data[2] == 5 && data[3] == 0);
    Decoder decoder(Little(data.substr(5)));
    decoder.Properties(static_cast<uint8_t>(data[4]));
    std::string next;
    decoder.Expand(data.substr(9), size, end_marker, active, &next);
    *output = std::move(next);
    return ZipDecoded::kOk;
  } catch (const Invalid&) {
    return ZipDecoded::kInvalid;
  }
}
ZipDecoded ReadZipXz(std::string_view data, size_t size,
                     const ZipActive& active, std::string* output) {
  if (!output) return ZipDecoded::kInvalid;
  try {
    std::string next;
    XzStream(data, size, active, &next);
    *output = std::move(next);
    return ZipDecoded::kOk;
  } catch (const Invalid&) {
    return ZipDecoded::kInvalid;
  }
}
}  // namespace q4t::io
