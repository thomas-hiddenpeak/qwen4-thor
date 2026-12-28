// RFC 3711 with the RFC 4568 AES_CM_128_HMAC_SHA1_80 defaults negotiated
// by sip_media_offer.cpp. KDR=0, no MKI, encryption and authentication
// required in both directions. No algorithm negotiation inside this layer.
#include "sip_srtp.h"

#include <algorithm>
#include <new>
#include <optional>

namespace q4t::service {
namespace {
using crypto::Block;
using Bytes = std::span<const uint8_t>;
using AuthKey = std::array<uint8_t, 20>;
using Tag = std::array<uint8_t, 10>;
using Rounds = crypto::RoundKeys<11>;
constexpr uint64_t kMediaLimit = 1ULL << 48;
constexpr uint64_t kControlLimit = 1ULL << 31;
constexpr size_t kMaxBytes = 8192;
constexpr uint32_t kEncrypted = 1U << 31;

uint32_t Load(const uint8_t* p) {
  return (uint32_t{p[0]} << 24) | (uint32_t{p[1]} << 16) |
         (uint32_t{p[2]} << 8) | p[3];
}
void Store(uint8_t* p, uint32_t value) {
  for (int i = 3; i >= 0; --i) {
    p[i] = value;
    value >>= 8;
  }
}

// RFC 3711 sections 4.1.1 and 4.3.3. Both key expansion and media use
// bounded buffers, so the last 16 bits cannot overflow into the index.
void Transform(const Rounds& keys, Block iv, std::span<uint8_t> data) {
  const auto encrypt = crypto::BlockCipher<11>();
  uint16_t counter = 0;
  while (!data.empty()) {
    iv[14] = counter >> 8;
    iv[15] = counter++;
    auto block = encrypt(keys, iv);
    const size_t n = std::min(data.size(), block.size());
    for (size_t i = 0; i < n; ++i) data[i] ^= block[i];
    explicit_bzero(block.data(), block.size());
    data = data.subspan(n);
  }
  explicit_bzero(iv.data(), iv.size());
}

void Derive(const Rounds& master, Bytes salt, uint8_t label,
            std::span<uint8_t> key) {
  Block iv{};
  std::copy(salt.begin(), salt.end(), iv.begin());
  iv[7] ^= label;
  std::fill(key.begin(), key.end(), 0);
  Transform(master, iv, key);
  explicit_bzero(iv.data(), iv.size());
}

// RFC 2104 and RFC 3711 section 4.2. The authentication key is always
// 160 bits. Only SRTP appends a ROC. SRTCP already includes its index.
Tag Authenticate(const AuthKey& key, Bytes packet,
                 std::optional<uint32_t> roc) {
  std::array<uint8_t, 64> pad{};
  std::array<uint8_t, 128> tail{};
  auto hash = crypto::kSha1Initial;
  pad.fill(0x36);
  for (size_t i = 0; i < key.size(); ++i) pad[i] ^= key[i];
  crypto::Sha1Compress(hash, pad.data());
  const size_t bytes = pad.size() + packet.size() + (roc ? 4 : 0);
  while (packet.size() >= 64) {
    crypto::Sha1Compress(hash, packet.data());
    packet = packet.subspan(64);
  }
  std::copy(packet.begin(), packet.end(), tail.begin());
  if (roc) Store(tail.data() + packet.size(), *roc);
  const size_t remaining = packet.size() + (roc ? 4 : 0);
  tail[remaining] = 0x80;
  const size_t padded = remaining < 56 ? 64 : 128;
  Store(tail.data() + padded - 4, bytes * 8);
  crypto::Sha1Compress(hash, tail.data());
  if (padded == 128) crypto::Sha1Compress(hash, tail.data() + 64);
  tail.fill(0);
  for (size_t i = 0; i < hash.size(); ++i) Store(tail.data() + 4 * i, hash[i]);
  tail[20] = 0x80;
  Store(tail.data() + 60, (64 + 20) * 8);
  for (auto& byte : pad) byte ^= 0x36 ^ 0x5c;
  hash = crypto::kSha1Initial;
  crypto::Sha1Compress(hash, pad.data());
  crypto::Sha1Compress(hash, tail.data());
  Tag result{};
  for (size_t i = 0; i < result.size(); ++i)
    result[i] = hash[i / 4] >> (24 - 8 * (i % 4));
  explicit_bzero(hash.data(), sizeof(hash));
  explicit_bzero(tail.data(), tail.size());
  explicit_bzero(pad.data(), pad.size());
  return result;
}

bool Match(const Tag& expected, const uint8_t* tag) {
  uint32_t difference = 0;
  for (size_t i = 0; i < expected.size(); ++i)
    difference |= expected[i] ^ tag[i];
  return difference == 0;
}

bool SelfCheck() {
  // RFC 3711 B.3 and RFC 2202 test case 1. Check the selected backend
  // before accepting real session material.
  const Block master{0xe1, 0xf9, 0x7a, 0x0d, 0x3e, 0x01, 0x8b, 0xe0,
                     0xd6, 0x4f, 0xa3, 0x2c, 0x06, 0xde, 0x41, 0x39};
  const std::array<uint8_t, 14> salt{0x0e, 0xc6, 0x75, 0xad, 0x49, 0x8a, 0xfe,
                                     0xeb, 0xb6, 0x96, 0x0b, 0x3a, 0xab, 0xe6};
  Rounds keys{};
  crypto::Expand(master, &keys);
  Block cipher{};
  AuthKey auth{};
  std::array<uint8_t, 14> derived{};
  Derive(keys, salt, 0, cipher);
  Derive(keys, salt, 1, auth);
  Derive(keys, salt, 2, derived);
  const Block c{0xc6, 0x1e, 0x7a, 0x93, 0x74, 0x4f, 0x39, 0xee,
                0x10, 0x73, 0x4a, 0xfe, 0x3f, 0xf7, 0xa0, 0x87};
  const AuthKey a{0xce, 0xbe, 0x32, 0x1f, 0x6f, 0xf7, 0x71, 0x6b, 0x6f, 0xd4,
                  0xab, 0x49, 0xaf, 0x25, 0x6a, 0x15, 0x6d, 0x38, 0xba, 0xa4};
  const std::array<uint8_t, 14> s{0x30, 0xcb, 0xbc, 0x08, 0x86, 0x3d, 0x8c,
                                  0x85, 0xd4, 0x9d, 0xb3, 0x4a, 0x9a, 0xe1};
  if (cipher != c || auth != a || derived != s) return false;
  auth.fill(0x0b);
  constexpr uint8_t text[]{'H', 'i', ' ', 'T', 'h', 'e', 'r', 'e'};
  const Tag tag{0xb6, 0x17, 0x31, 0x86, 0x55, 0x05, 0x72, 0x64, 0xe2, 0x8b};
  return Authenticate(auth, text, std::nullopt) == tag;
}

// RTP's fixed header, CSRC list and optional extension are authenticated
// in the clear. The padding count is part of the encrypted payload.
size_t Header(Bytes data) {
  size_t size = 12 + 4 * (data[0] & 15);
  if (size > data.size()) return 0;
  if (data[0] & 0x10) {
    if (data.size() < size + 4) return 0;
    size += 4 + 4 * ((data[size + 2] << 8) | data[size + 3]);
  }
  return size <= data.size() ? size : 0;
}
}  // namespace

SipSrtp::~SipSrtp() {
  explicit_bzero(&media_, sizeof(media_));
  explicit_bzero(&control_, sizeof(control_));
}

bool SipSrtp::Open(bool inbound, const std::array<uint8_t, 30>& master) {
  static const bool checked = SelfCheck();
  if (!checked || open_) return false;
  Block key{};
  Rounds rounds{};
  std::copy_n(master.begin(), key.size(), key.begin());
  crypto::Expand(key, &rounds);
  const auto salt = Bytes(master).subspan(16);
  auto derive = [&](uint8_t label, Keys& keys) {
    Derive(rounds, salt, label, key);
    crypto::Expand(key, &keys.rounds);
    Derive(rounds, salt, label + 1, keys.auth);
    Derive(rounds, salt, label + 2, std::span(keys.salt).first(14));
  };
  derive(0, media_);
  derive(3, control_);
  explicit_bzero(key.data(), key.size());
  explicit_bzero(rounds.data(), sizeof(rounds));
  inbound_ = inbound;
  open_ = true;
  return true;
}

bool SipSrtp::Window::Fresh(uint64_t index) const {
  return index > highest ||
         (highest - index < seen.size() && !seen[highest - index]);
}
void SipSrtp::Window::Record(uint64_t index) {
  if (index > highest) {
    seen <<= index - highest;
    highest = index;
  }
  seen[highest - index] = true;
}
uint64_t SipSrtp::Window::Estimate(uint16_t seq) const {
  if (seen.none()) return seq;
  const int delta = int(seq) - int(highest & 0xffff);
  // RFC 3711 Appendix A. The limit check rejects a negative estimate
  // at ROC zero and prevents wraparound at the end of the key lifetime.
  const int adjustment = delta > 32768 ? -65536 : delta < -32768 ? 65536 : 0;
  const int64_t candidate = int64_t(highest) + delta + adjustment;
  return candidate < 0 ? kMediaLimit : uint64_t(candidate);
}

bool SipSrtp::Process(bool control, std::span<uint8_t> buffer, int& length) {
  if (!open_ || length < 0 || media_count_ >= kMediaLimit ||
      control_count_ >= kControlLimit)
    return false;
  constexpr size_t tag = Tag{}.size();
  const size_t extra = control ? kTrailer : tag;
  const size_t n = size_t(length);
  if (n > buffer.size() || (inbound_ && n < extra)) return false;
  const size_t payload = inbound_ ? n - extra : n;
  if (payload < (control ? 8u : 12u) || payload > kMaxBytes ||
      payload + extra > buffer.size() || (buffer[0] >> 6) != 2)
    return false;
  const auto packet = buffer.first(payload);
  const size_t header = control ? 8 : Header(packet);
  if (!header) return false;
  const uint32_t id = Load(packet.data() + (control ? 4 : 8));
  auto found = sources_.find(id);
  const bool known = found != sources_.end();
  if (inbound_ && !known && sources_.size() >= 2) return false;
  const Source empty;
  const auto& source = known ? found->second : empty;
  const auto& window = control ? source.control : source.media;
  uint64_t index;
  std::optional<uint32_t> roc;
  if (control) {
    if (inbound_) {
      const auto word = Load(buffer.data() + payload);
      if (!(word & kEncrypted)) return false;
      index = word & ~kEncrypted;
    } else {
      // As in the previous worker, start at 1 and never reuse an index.
      index = window.highest + 1;
      if (index >= kControlLimit) return false;
    }
  } else {
    index = window.Estimate((packet[2] << 8) | packet[3]);
    if (index >= kMediaLimit) return false;
    roc = index >> 16;
  }
  if (!window.Fresh(index)) return false;
  const auto& keys = control ? control_ : media_;
  const auto authenticated = buffer.first(payload + extra - tag);
  auto* mac = buffer.data() + authenticated.size();
  if (inbound_ && !Match(Authenticate(keys.auth, authenticated, roc), mac))
    return false;
  // Allocate only for a verified peer or our own local sender. A failed
  // allocation must leave the packet and existing histories untouched.
  if (!known) {
    try {
      found = sources_.try_emplace(id).first;
    } catch (const std::bad_alloc&) {
      return false;
    }
  }
  Block iv = keys.salt;
  for (int i = 0; i < 4; ++i) iv[7 - i] ^= id >> (8 * i);
  for (int i = 0; i < 6; ++i) iv[13 - i] ^= index >> (8 * i);
  Transform(keys.rounds, iv, packet.subspan(header));
  explicit_bzero(iv.data(), iv.size());
  if (!inbound_) {
    if (control) Store(buffer.data() + payload, kEncrypted | uint32_t(index));
    const auto signature = Authenticate(keys.auth, authenticated, roc);
    std::copy(signature.begin(), signature.end(), mac);
  }
  (control ? found->second.control : found->second.media).Record(index);
  ++(control ? control_count_ : media_count_);
  length = inbound_ ? payload : payload + extra;
  return true;
}
}  // namespace q4t::service
