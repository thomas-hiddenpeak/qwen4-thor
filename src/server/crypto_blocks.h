// Private fixed-size primitives shared by the application and SIP media.
// Keep keys and protocol framing with the caller.
#pragma once

#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <cstring>

#if defined(__aarch64__) && defined(__linux__) && \
    __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
#include <arm_neon.h>
#include <asm/hwcap.h>
#include <sys/auxv.h>
#define Q4T_AES_ARM 1
#endif

namespace q4t::crypto {
using Block = std::array<uint8_t, 16>;
template <size_t N>
using RoundKeys = std::array<Block, N>;

// FIPS 197 sections 4 and 5. No tables indexed by key or state bytes.
// The same fixed-operation SubBytes is used for the AES-128 and AES-256
// schedules on every host and by the block fallback on hosts without Arm AES.
inline uint8_t Xtime(uint8_t x) { return (x << 1) ^ (0x1bU & (0U - (x >> 7))); }

inline uint8_t Multiply(uint8_t x, uint8_t y) {
  uint8_t product = 0;
  for (int i = 0; i < 8; ++i) {
    product ^= x & (0U - (y & 1U));
    x = Xtime(x);
    y >>= 1;
  }
  return product;
}

inline uint8_t Substitute(uint8_t x) {
  // x^254 in the AES field also maps zero to zero before the affine step.
  uint8_t inverse = x;
  for (int i = 0; i < 6; ++i) inverse = Multiply(Multiply(inverse, inverse), x);
  inverse = Multiply(inverse, inverse);
  return inverse ^ std::rotl(inverse, 1) ^ std::rotl(inverse, 2) ^
         std::rotl(inverse, 3) ^ std::rotl(inverse, 4) ^ 0x63;
}

template <size_t N>
void Expand(const std::array<uint8_t, N == 11 ? 16 : 32>& key,
            RoundKeys<N>* keys) {
  static_assert(N == 11 || N == 15);
  constexpr size_t step = N == 11 ? 1 : 2;
  auto& rounds = *keys;
  for (size_t i = 0; i < step; ++i)
    std::copy_n(key.begin() + 16 * i, 16, rounds[i].begin());
  uint8_t constant = 1;
  for (size_t i = step; i < rounds.size(); ++i) {
    const bool rotate = (i % step == 0);
    for (size_t j = 0; j < 4; ++j) {
      const uint8_t prev = rounds[i - 1][12 + (j + rotate) % 4];
      rounds[i][j] = rounds[i - step][j] ^ Substitute(prev);
    }
    if (rotate) {
      rounds[i][0] ^= constant;
      constant = Xtime(constant);
    }
    for (size_t j = 4; j < 16; ++j)
      rounds[i][j] = rounds[i - step][j] ^ rounds[i][j - 4];
  }
}

#if defined(Q4T_AES_ARM) && !defined(Q4T_TEST_PORTABLE_AES)
template <size_t N>
__attribute__((target("+crypto"), noinline)) Block
EncryptArm(const RoundKeys<N>& keys, const Block& input) {
  auto block = vld1q_u8(input.data());
  for (size_t i = 0; i < N - 2; ++i)
    block = vaesmcq_u8(vaeseq_u8(block, vld1q_u8(keys[i].data())));
  block = vaeseq_u8(block, vld1q_u8(keys[N - 2].data()));
  Block result;
  vst1q_u8(result.data(), veorq_u8(block, vld1q_u8(keys[N - 1].data())));
  return result;
}
#endif

template <size_t N>
Block EncryptPortable(const RoundKeys<N>& keys, const Block& input) {
  Block state = input, shifted{};
  for (size_t i = 0; i < 16; ++i) state[i] ^= keys[0][i];
  for (size_t round = 1; round < N; ++round) {
    for (size_t i = 0; i < 16; ++i)
      shifted[i] = Substitute(state[(i + 4 * (i % 4)) % 16]);
    for (size_t i = 0; i < 16; i += 4) {
      const auto* col = &shifted[i];
      const uint8_t sum = col[0] ^ col[1] ^ col[2] ^ col[3];
      for (size_t j = 0; j < 4; ++j) {
        uint8_t value = col[j];
        if (round != N - 1) value ^= sum ^ Xtime(col[j] ^ col[(j + 1) % 4]);
        state[i + j] = value ^ keys[round][i + j];
      }
    }
  }
  explicit_bzero(shifted.data(), shifted.size());
  return state;
}

template <size_t N>
using Encrypt = Block (*)(const RoundKeys<N>&, const Block&);
template <size_t N>
Encrypt<N> BlockCipher() {
#if defined(Q4T_AES_ARM) && !defined(Q4T_TEST_PORTABLE_AES)
  if (getauxval(AT_HWCAP) & HWCAP_AES) return EncryptArm<N>;
#endif
  return EncryptPortable<N>;
}

// FIPS 180-4 section 6.1. For the two legacy wire protocols only.
using Sha1State = std::array<uint32_t, 5>;
inline constexpr Sha1State kSha1Initial{0x67452301, 0xefcdab89, 0x98badcfe,
                                        0x10325476, 0xc3d2e1f0};

inline void Sha1Compress(Sha1State& hash, const uint8_t* input) {
  constexpr uint32_t constants[]{0x5a827999, 0x6ed9eba1, 0x8f1bbcdc,
                                 0xca62c1d6};
  uint32_t w[80]{};
  for (int i = 0; i < 64; ++i) w[i / 4] = (w[i / 4] << 8) | input[i];
  for (int i = 16; i < 80; ++i)
    w[i] = std::rotl(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
  auto [a, b, c, d, e] = hash;
  for (int i = 0; i < 80; ++i) {
    uint32_t f = b ^ c ^ d;
    if (i < 20) f = (b & c) | (~b & d);
    if (i >= 40 && i < 60) f = (b & c) | (c & d) | (b & d);
    const auto next = std::rotl(a, 5) + f + e + w[i] + constants[i / 20];
    e = d;
    d = c;
    c = std::rotl(b, 30);
    b = a;
    a = next;
  }
  hash[0] += a;
  hash[1] += b;
  hash[2] += c;
  hash[3] += d;
  hash[4] += e;
  explicit_bzero(w, sizeof(w));
}
}  // namespace q4t::crypto
