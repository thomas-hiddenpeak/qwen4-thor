#include "q4t/server/native_crypto.h"

#include <sys/random.h>

#include <algorithm>
#include <atomic>
#include <bit>
#include <cerrno>
#include <cstring>

#if defined(__aarch64__) && defined(__linux__) && \
    __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
#include <arm_neon.h>
#include <asm/hwcap.h>
#include <sys/auxv.h>
#define Q4T_AES_ARM 1
#endif

#include "q4t/io/base64.h"
#include "q4t/trace/sha256.h"

namespace q4t::server {
namespace {
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
std::atomic<bool> unavailable{false};
#endif
bool Available() noexcept {
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  return !unavailable.load();
#else
  return true;
#endif
}

std::span<const uint8_t> Bytes(std::string_view text) {
  return {reinterpret_cast<const uint8_t*>(text.data()), text.size()};
}

using Block = std::array<uint8_t, 16>;
using RoundKeys = std::array<Block, 15>;

// FIPS 197 sections 4 and 5. No tables indexed by key or state bytes.
// The same fixed-operation SubBytes is used for the AES-256 key schedule
// on every host and by the block fallback on hosts without Arm AES.
uint8_t Xtime(uint8_t x) { return (x << 1) ^ (0x1bU & (0U - (x >> 7))); }

uint8_t Multiply(uint8_t x, uint8_t y) {
  uint8_t product = 0;
  for (int i = 0; i < 8; ++i) {
    product ^= x & (0U - (y & 1U));
    x = Xtime(x);
    y >>= 1;
  }
  return product;
}

uint8_t Substitute(uint8_t x) {
  // x^254 in the AES field also maps zero to zero before the affine step.
  uint8_t inverse = x;
  for (int i = 0; i < 6; ++i) inverse = Multiply(Multiply(inverse, inverse), x);
  inverse = Multiply(inverse, inverse);
  return inverse ^ std::rotl(inverse, 1) ^ std::rotl(inverse, 2) ^
         std::rotl(inverse, 3) ^ std::rotl(inverse, 4) ^ 0x63;
}

void Expand(const CryptoKey& key, RoundKeys* keys) {
  auto& rounds = *keys;
  std::copy_n(key.begin(), 16, rounds[0].begin());
  std::copy_n(key.begin() + 16, 16, rounds[1].begin());
  uint8_t constant = 1;
  for (size_t i = 2; i < rounds.size(); ++i) {
    const bool rotate = (i % 2 == 0);
    for (size_t j = 0; j < 4; ++j) {
      const uint8_t prev = rounds[i - 1][12 + (j + rotate) % 4];
      rounds[i][j] = rounds[i - 2][j] ^ Substitute(prev);
    }
    if (rotate) {
      rounds[i][0] ^= constant;
      constant = Xtime(constant);
    }
    for (size_t j = 4; j < 16; ++j)
      rounds[i][j] = rounds[i - 2][j] ^ rounds[i][j - 4];
  }
}

#if defined(Q4T_AES_ARM) && !defined(Q4T_TEST_PORTABLE_AES)
__attribute__((target("+crypto"), noinline)) Block
EncryptArm(const RoundKeys& keys, const Block& input) {
  auto block = vld1q_u8(input.data());
  for (size_t i = 0; i < 13; ++i)
    block = vaesmcq_u8(vaeseq_u8(block, vld1q_u8(keys[i].data())));
  block = vaeseq_u8(block, vld1q_u8(keys[13].data()));
  Block result;
  vst1q_u8(result.data(), veorq_u8(block, vld1q_u8(keys[14].data())));
  return result;
}
#endif

Block EncryptPortable(const RoundKeys& keys, const Block& input) {
  Block state = input, shifted{};
  for (size_t i = 0; i < 16; ++i) state[i] ^= keys[0][i];
  for (size_t round = 1; round <= 14; ++round) {
    for (size_t i = 0; i < 16; ++i)
      shifted[i] = Substitute(state[(i + 4 * (i % 4)) % 16]);
    for (size_t i = 0; i < 16; i += 4) {
      const auto* col = &shifted[i];
      const uint8_t sum = col[0] ^ col[1] ^ col[2] ^ col[3];
      for (size_t j = 0; j < 4; ++j) {
        uint8_t value = col[j];
        if (round != 14) value ^= sum ^ Xtime(col[j] ^ col[(j + 1) % 4]);
        state[i + j] = value ^ keys[round][i + j];
      }
    }
  }
  CryptoWipe(shifted);
  return state;
}

using Encrypt = Block (*)(const RoundKeys&, const Block&);
Encrypt BlockCipher() {
#if defined(Q4T_AES_ARM) && !defined(Q4T_TEST_PORTABLE_AES)
  if (getauxval(AT_HWCAP) & HWCAP_AES) return EncryptArm;
#endif
  return EncryptPortable;
}

uint64_t Load64(const uint8_t* bytes) {
  uint64_t value = 0;
  for (int i = 0; i < 8; ++i) value = (value << 8) | bytes[i];
  return value;
}

void Store64(uint8_t* bytes, uint64_t value) {
  for (int i = 7; i >= 0; --i) {
    bytes[i] = static_cast<uint8_t>(value);
    value >>= 8;
  }
}

// SP 800-38D algorithms 1 and 2. Two big-endian halves, 128 fixed steps.
// Neither branches nor memory addresses depend on the operands.
void GhashBlock(const Block& h, const Block& block, Block* state) {
  uint64_t hi = Load64(h.data()), lo = Load64(h.data() + 8);
  uint64_t x = 0, y = 0;
  for (size_t i = 0; i < 16; ++i) {
    const uint8_t byte = (*state)[i] ^ block[i];
    for (int bit = 7; bit >= 0; --bit) {
      const uint64_t mask = 0ULL - ((byte >> bit) & 1U);
      x ^= hi & mask;
      y ^= lo & mask;
      const uint64_t reduce = (0ULL - (lo & 1)) & 0xe100000000000000ULL;
      lo = (lo >> 1) | (hi << 63);
      hi = (hi >> 1) ^ reduce;
    }
  }
  Store64(state->data(), x);
  Store64(state->data() + 8, y);
}

void Ghash(const Block& h, std::string_view data, Block* state) {
  while (!data.empty()) {
    Block block{};
    const auto n = std::min(data.size(), block.size());
    std::memcpy(block.data(), data.data(), n);
    GhashBlock(h, block, state);
    data.remove_prefix(n);
  }
}

// The state format fixes 96-bit nonces and full tags. With the 4 MiB cap
// the counter cannot wrap. AAD and ciphertext are padded independently.
class Gcm {
 public:
  Gcm(const CryptoKey& key, const CryptoNonce& nonce, Encrypt encrypt)
      : encrypt_(encrypt) {
    Expand(key, &keys_);
    std::copy(nonce.begin(), nonce.end(), initial_.begin());
    initial_[15] = 1;
    h_ = encrypt_(keys_, {});
  }
  Gcm(const Gcm&) = delete;
  Gcm& operator=(const Gcm&) = delete;
  ~Gcm() {
    for (auto& block : keys_) CryptoWipe(block);
    CryptoWipe(h_);
  }

  CryptoTag Tag(std::string_view aad, std::string_view text) const {
    Block state{}, lengths{};
    Ghash(h_, aad, &state);
    Ghash(h_, text, &state);
    Store64(lengths.data(), aad.size() * 8);
    Store64(lengths.data() + 8, text.size() * 8);
    GhashBlock(h_, lengths, &state);
    Block tag = encrypt_(keys_, initial_);
    for (size_t i = 0; i < state.size(); ++i) tag[i] ^= state[i];
    CryptoWipe(state);
    return tag;
  }

  void Transform(std::string_view in, char* out) const {
    Block counter = initial_;
    uint32_t value = 1;
    while (!in.empty()) {
      ++value;
      for (int i = 0; i < 4; ++i)
        counter[15 - i] = static_cast<uint8_t>(value >> (8 * i));
      auto stream = encrypt_(keys_, counter);
      const size_t n = std::min(in.size(), stream.size());
      for (size_t i = 0; i < n; ++i) out[i] = in[i] ^ stream[i];
      CryptoWipe(stream);
      out += n;
      in.remove_prefix(n);
    }
  }

 private:
  Encrypt encrypt_;
  RoundKeys keys_{};
  Block initial_{}, h_{};
};

bool SelfCheck(Encrypt encrypt) {
  // AES-256-GCM, one all-zero block with a zero key and nonce.
  const Gcm gcm({}, {}, encrypt);
  const Block expected{0xce, 0xa7, 0x40, 0x3d, 0x4d, 0x60, 0x6b, 0x6e,
                       0x07, 0x4e, 0xc5, 0xd3, 0xba, 0xf3, 0x9d, 0x18};
  const Block tag{0xd0, 0xd1, 0xc8, 0xa7, 0x99, 0x99, 0x6b, 0xf0,
                  0x26, 0x5b, 0x98, 0xb5, 0xd4, 0x8a, 0xb9, 0x19};
  Block block{};
  auto* data = reinterpret_cast<char*>(block.data());
  gcm.Transform({data, block.size()}, data);
  return block == expected && gcm.Tag({}, {data, block.size()}) == tag;
}

bool Bounds(std::string_view aad, std::string_view text) {
  return aad.size() <= kCryptoAadLimit && text.size() <= kCryptoPlaintextLimit;
}
}  // namespace

void CryptoWipe(std::span<uint8_t> out) noexcept {
  // Volatile stores cannot be removed as dead writes by the optimizer.
  volatile uint8_t* bytes = out.data();
  for (size_t i = 0; i < out.size(); ++i) bytes[i] = 0;
}
void CryptoWipe(std::string* text) noexcept {
  if (text) {
    CryptoWipe({reinterpret_cast<uint8_t*>(text->data()), text->size()});
    text->clear();
  }
}
CryptoResult CryptoRandom(std::span<uint8_t> out) noexcept {
  if (out.empty() || out.size() > 256) {
    CryptoWipe(out);
    return CryptoResult::kInvalid;
  }
  size_t offset = 0;
  for (int attempts = 0; attempts < 8 && offset < out.size(); ++attempts) {
    const auto size =
        getrandom(out.data() + offset, out.size() - offset, GRND_NONBLOCK);
    if (size > 0)
      offset += size;
    else if (size < 0 && errno == EINTR)
      continue;
    else
      break;
  }
  if (offset == out.size()) return CryptoResult::kOk;
  CryptoWipe(out);
  return CryptoResult::kUnavailable;
}

CryptoResult CryptoAvailable() noexcept {
  static const bool validated = SelfCheck(BlockCipher());
  return Available() && validated ? CryptoResult::kOk
                                  : CryptoResult::kUnavailable;
}

CryptoResult CryptoSeal(const CryptoKey& key, const CryptoNonce& nonce,
                        std::string_view aad, std::string_view plaintext,
                        std::string* ciphertext, CryptoTag* tag) {
  if (!ciphertext || !tag || !Bounds(aad, plaintext))
    return CryptoResult::kInvalid;
  if (CryptoAvailable() != CryptoResult::kOk) return CryptoResult::kUnavailable;
  const Gcm gcm(key, nonce, BlockCipher());
  std::string result(plaintext.size(), '\0');
  gcm.Transform(plaintext, result.data());
  *tag = gcm.Tag(aad, result);
  *ciphertext = std::move(result);
  return CryptoResult::kOk;
}

CryptoResult CryptoOpen(const CryptoKey& key, const CryptoNonce& nonce,
                        std::string_view aad, std::string_view ciphertext,
                        const CryptoTag& tag, std::string* plaintext) {
  if (!plaintext || !Bounds(aad, ciphertext)) return CryptoResult::kInvalid;
  if (CryptoAvailable() != CryptoResult::kOk) return CryptoResult::kUnavailable;
  const Gcm gcm(key, nonce, BlockCipher());
  auto expected = gcm.Tag(aad, ciphertext);
  uint32_t diff = 0;
  for (size_t i = 0; i < tag.size(); ++i) diff |= tag[i] ^ expected[i];
  CryptoWipe(expected);
  if (diff) return CryptoResult::kAuthentication;

  // Authenticate first. Keep the input valid even when output aliases it.
  struct Scratch {
    std::string bytes;
    ~Scratch() { CryptoWipe(&bytes); }
  } result{std::string(ciphertext.size(), '\0')};
  gcm.Transform(ciphertext, result.bytes.data());
  plaintext->assign(result.bytes);
  return CryptoResult::kOk;
}

CryptoResult CryptoHmacSha256(std::string_view key, std::string_view message,
                              std::string* base64) {
  if (!base64 || key.empty() || key.size() > 4096 ||
      message.size() > kCryptoPlaintextLimit)
    return CryptoResult::kInvalid;
  if (!Available()) return CryptoResult::kUnavailable;
  auto digest = trace::HmacSha256(Bytes(key), Bytes(message));
  const std::string_view bytes(reinterpret_cast<const char*>(digest.data()),
                               digest.size());
  const auto ok = io::EncodeBase64(bytes, 44, base64).ok();
  CryptoWipe(digest);
  return ok ? CryptoResult::kOk : CryptoResult::kFailure;
}

// RFC 6455 section 4.2.2. The input to SHA-1 is exactly 60 public bytes.
// Keep this legacy digest private to the WebSocket handshake.
CryptoResult CryptoWebSocketAccept(std::string_view key, std::string* accept) {
  if (!accept || key.size() != 24 || key.substr(22) != "==")
    return CryptoResult::kInvalid;
  for (size_t i = 0; i < 22; ++i) {
    const auto value = io::kBase64Alphabet.find(key[i]);
    if (value == std::string_view::npos || (i == 21 && value % 16 != 0))
      return CryptoResult::kInvalid;
  }
  if (!Available()) return CryptoResult::kUnavailable;
  constexpr std::string_view guid = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
  std::array<uint8_t, 128> input{};
  std::copy(key.begin(), key.end(), input.begin());
  std::copy(guid.begin(), guid.end(), input.begin() + 24);
  input[60] = 0x80;
  Store64(input.data() + 120, 60 * 8);
  std::array<uint32_t, 5> hash{0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476,
                               0xc3d2e1f0};
  constexpr uint32_t constants[]{0x5a827999, 0x6ed9eba1, 0x8f1bbcdc,
                                 0xca62c1d6};
  for (int start : {0, 64}) {
    uint32_t w[80]{};
    for (int i = 0; i < 64; ++i) w[i / 4] = (w[i / 4] << 8) | input[start + i];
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
  }
  std::array<char, 20> digest{};
  for (size_t i = 0; i < digest.size(); ++i)
    digest[i] = static_cast<char>(hash[i / 4] >> (24 - 8 * (i % 4)));
  return io::EncodeBase64({digest.data(), digest.size()}, 28, accept).ok()
             ? CryptoResult::kOk
             : CryptoResult::kFailure;
}

// RFC 1321 multipart upload compatibility only. No security decisions.
struct CryptoMd5::State {
  void Compress(const uint8_t* input) {
    constexpr uint32_t constants[]{
        0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a,
        0xa8304613, 0xfd469501, 0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be,
        0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821, 0xf61e2562, 0xc040b340,
        0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
        0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8,
        0x676f02d9, 0x8d2a4c8a, 0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c,
        0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70, 0x289b7ec6, 0xeaa127fa,
        0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
        0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92,
        0xffeff47d, 0x85845dd1, 0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1,
        0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391};
    constexpr int shift[4][4]{
        {7, 12, 17, 22}, {5, 9, 14, 20}, {4, 11, 16, 23}, {6, 10, 15, 21}};
    uint32_t words[16]{};
    for (size_t i = 0; i < 64; ++i)
      words[i / 4] |= uint32_t{input[i]} << (8 * (i % 4));
    auto [a, b, c, d] = hash;
    for (int i = 0; i < 64; ++i) {
      uint32_t f;
      int index;
      if (i < 16) {
        f = (b & c) | (~b & d);
        index = i;
      } else if (i < 32) {
        f = (d & b) | (~d & c);
        index = (5 * i + 1) % 16;
      } else if (i < 48) {
        f = b ^ c ^ d;
        index = (3 * i + 5) % 16;
      } else {
        f = c ^ (b | ~d);
        index = (7 * i) % 16;
      }
      const auto sum = a + f + constants[i] + words[index];
      a = d;
      d = c;
      c = b;
      b += std::rotl(sum, shift[i / 16][i % 4]);
    }
    hash[0] += a;
    hash[1] += b;
    hash[2] += c;
    hash[3] += d;
  }

  std::array<uint32_t, 4> hash{0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476};
  std::array<uint8_t, 64> block{};
  uint64_t total = 0;
  bool ready = true;
};

CryptoMd5::CryptoMd5() = default;
CryptoMd5::~CryptoMd5() = default;
CryptoResult CryptoMd5::Begin() {
  if (state_) return CryptoResult::kInvalid;
  if (!Available()) return CryptoResult::kUnavailable;
  state_ = std::make_unique<State>();
  return CryptoResult::kOk;
}
CryptoResult CryptoMd5::Update(std::string_view bytes) {
  if (!state_ || !state_->ready || bytes.size() > kCryptoPlaintextLimit)
    return CryptoResult::kInvalid;
  auto input = Bytes(bytes);
  while (!input.empty()) {
    const size_t used = state_->total % 64;
    const size_t n = std::min(64 - used, input.size());
    if (n == 64) {
      state_->Compress(input.data());
    } else {
      std::memcpy(state_->block.data() + used, input.data(), n);
      if (used + n == 64) state_->Compress(state_->block.data());
    }
    state_->total += n;
    input = input.subspan(n);
  }
  return CryptoResult::kOk;
}
CryptoResult CryptoMd5::Finish(std::string* hex) {
  if (!state_ || !state_->ready || !hex) return CryptoResult::kInvalid;
  state_->ready = false;
  const size_t used = state_->total % 64;
  auto& block = state_->block;
  block[used] = 0x80;
  std::fill(block.begin() + used + 1, block.end(), 0);
  if (used >= 56) {
    state_->Compress(block.data());
    block.fill(0);
  }
  for (int i = 0; i < 8; ++i)
    block[56 + i] = static_cast<uint8_t>((state_->total * 8) >> (8 * i));
  state_->Compress(block.data());
  constexpr char digits[] = "0123456789abcdef";
  std::string result(32, '0');
  for (int i = 0; i < 16; ++i) {
    const uint8_t byte = state_->hash[i / 4] >> (8 * (i % 4));
    result[2 * i] = digits[byte >> 4];
    result[2 * i + 1] = digits[byte & 15];
  }
  *hex = std::move(result);
  return CryptoResult::kOk;
}
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
void SetCryptoUnavailableForTesting(bool value) { unavailable.store(value); }
#endif
}  // namespace q4t::server
