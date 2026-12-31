// Lossless, in-process representation of aligned BF16 prefix blocks.
#pragma once

#include <array>
#include <bit>
#include <cstdint>
#include <cstring>
#include <span>

#if defined(__aarch64__)
#include <arm_neon.h>
#endif

namespace q4t::server::detail::prefix_bf16 {

constexpr size_t kPage = 4096;
constexpr size_t kLimit = 8 << 20;
constexpr size_t kMinimum = 2 << 20;
constexpr size_t kBase = 3 * kPage / 4;
using Lengths = std::array<uint16_t, kLimit / kPage>;

#if defined(__aarch64__)
// Keep both low bytes verbatim. The two sign bits and the upper seven
// exponent bits in [57,64] fit into two nibbles. A pair outside this band
// or the reserved 0xff pair stores both original high bytes in the suffix.
// No floating point operations, including for NaNs, zeros and subnormals.
inline uint64_t Escapes(uint8x16_t codes) {
  const auto mask = vceqq_u8(codes, vdupq_n_u8(255));
  const auto bits = vshrn_n_u16(vreinterpretq_u16_u8(mask), 4);
  return vget_lane_u64(vreinterpret_u64_u8(bits), 0) & 0x1111111111111111ULL;
}

inline size_t Encode(const uint8_t* src, uint8_t* dst) {
  size_t end = kBase;
  for (size_t pos = 0; pos < kPage; pos += 64) {
    const auto in = vld4q_u8(src + pos);
    const auto delta = [](uint8x16_t high) {
      return vandq_u8(vsubq_u8(high, vdupq_n_u8(57)), vdupq_n_u8(127));
    };
    const auto x = delta(in.val[1]);
    const auto y = delta(in.val[3]);
    const auto outside = vcgtq_u8(vorrq_u8(x, y), vdupq_n_u8(7));
    const auto signs =
        vorrq_u8(vandq_u8(vshrq_n_u8(in.val[1], 4), vdupq_n_u8(8)),
                 vandq_u8(in.val[3], vdupq_n_u8(128)));
    const auto codes =
        vorrq_u8(vorrq_u8(x, vshlq_n_u8(y, 4)), vorrq_u8(signs, outside));
    vst3q_u8(dst + pos / 4 * 3, {in.val[0], in.val[2], codes});
    for (auto mask = Escapes(codes); mask; mask &= mask - 1) {
      if (end + 2 >= kPage) return kPage;
      const auto at = pos + std::countr_zero(mask);
      dst[end++] = src[at + 1];
      dst[end++] = src[at + 3];
    }
  }
  return end;
}

inline bool Decode(const uint8_t* src, size_t length, uint8_t* dst) {
  size_t end = kBase;
  for (size_t pos = 0; pos < kPage; pos += 64) {
    const auto in = vld3q_u8(src + pos / 4 * 3);
    const auto codes = in.val[2];
    const auto x = vaddq_u8(vandq_u8(codes, vdupq_n_u8(7)), vdupq_n_u8(57));
    const auto y =
        vaddq_u8(vandq_u8(vshrq_n_u8(codes, 4), vdupq_n_u8(7)), vdupq_n_u8(57));
    const auto a = vsriq_n_u8(vshlq_n_u8(codes, 4), vshlq_n_u8(x, 1), 1);
    const auto b = vsriq_n_u8(codes, vshlq_n_u8(y, 1), 1);
    vst4q_u8(dst + pos, {in.val[0], a, in.val[1], b});
    for (auto mask = Escapes(codes); mask; mask &= mask - 1) {
      if (end + 2 > length) return false;
      const auto at = pos + std::countr_zero(mask);
      dst[at + 1] = src[end++];
      dst[at + 3] = src[end++];
    }
  }
  return end == length;
}

// Each page occupies at most its original footprint, so decoding in reverse
// can never overwrite an earlier page. Copy only the current page aside.
inline bool Expand(uint8_t* data, std::span<const uint16_t> pages, size_t end) {
  std::array<uint8_t, kPage> scratch;
  for (size_t i = pages.size(); i > 0; --i) {
    const size_t length = pages[i - 1];
    if (length < kBase || length > kPage || length > end) return false;
    end -= length;
    auto* dst = data + (i - 1) * kPage;
    if (length == kPage) {
      std::memmove(dst, data + end, length);
    } else {
      std::memcpy(scratch.data(), data + end, length);
      if (!Decode(scratch.data(), length, dst)) return false;
    }
  }
  return end == 0;
}
#endif

// The on-disk record is [pages][zero alignment pad][page lengths]. Equal
// physical and logical sizes always denote an unmodified, literal block.
inline size_t Pack(std::span<uint8_t> bytes) {
#if defined(__aarch64__)
  if (bytes.size() < kMinimum || bytes.size() > kLimit || bytes.size() % kPage)
    return bytes.size();
  Lengths lengths;
  auto pages = std::span(lengths).first(bytes.size() / kPage);
  std::array<uint8_t, kPage> scratch;
  size_t end = 0;
  for (size_t i = 0; i < pages.size(); ++i) {
    const auto* src = bytes.data() + i * kPage;
    const size_t length = Encode(src, scratch.data());
    pages[i] = static_cast<uint16_t>(length);
    std::memmove(bytes.data() + end, length == kPage ? src : scratch.data(),
                 length);
    end += length;
  }
  const size_t stored = (end + pages.size_bytes() + kPage - 1) / kPage * kPage;
  if (stored >= bytes.size()) {
    if (end < bytes.size() && !Expand(bytes.data(), pages, end)) return 0;
    return bytes.size();
  }
  const size_t table = stored - pages.size_bytes();
  std::memset(bytes.data() + end, 0, table - end);
  std::memcpy(bytes.data() + table, pages.data(), pages.size_bytes());
  return stored;
#else
  return bytes.size();
#endif
}

// Caller has checked both digests over the entire physical record.
inline bool Unpack(std::span<uint8_t> bytes, size_t stored) {
#if defined(__aarch64__)
  if (bytes.size() < kMinimum || bytes.size() > kLimit ||
      bytes.size() % kPage || stored % kPage || stored >= bytes.size() ||
      stored < bytes.size() / 4 * 3)
    return false;
  Lengths lengths;
  auto pages = std::span(lengths).first(bytes.size() / kPage);
  const size_t table = stored - pages.size_bytes();
  std::memcpy(pages.data(), bytes.data() + table, pages.size_bytes());
  size_t end = 0;
  for (size_t length : pages) {
    if (length < kBase || length > kPage || length % 2) return false;
    end += length;
  }
  if (end > table || table - end >= kPage) return false;
  return Expand(bytes.data(), pages, end);
#else
  (void)bytes;
  (void)stored;
  return false;
#endif
}

}  // namespace q4t::server::detail::prefix_bf16
