// Development-only differential peer for the SIP worker. No production
// target includes or links libSRTP. Use synthetic datagrams and keys only.
#include <srtp2/srtp.h>

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <span>

#include "sip_srtp.h"

namespace {
using q4t::service::SipSrtp;
using Key = std::array<uint8_t, 30>;
using Packet = std::array<uint8_t, 8192 + SRTP_MAX_TRAILER_LEN + 4>;
size_t checks = 0, compared = 0;

void Check(bool condition, int line) {
  if (!condition) {
    std::fprintf(stderr, "failed at line %d after %zu comparisons\n", line,
                 compared);
    std::abort();
  }
  ++checks;
}
#define EXPECT(x) Check((x), __LINE__)

struct Reference {
  Reference(Key& key, bool receive) {
    srtp_policy_t p{};
    srtp_crypto_policy_set_aes_cm_128_hmac_sha1_80(&p.rtp);
    srtp_crypto_policy_set_aes_cm_128_hmac_sha1_80(&p.rtcp);
    p.ssrc.type = receive ? ssrc_any_inbound : ssrc_any_outbound;
    p.key = key.data();
    p.window_size = 128;
    EXPECT(srtp_create(&session, &p) == srtp_err_status_ok);
  }
  ~Reference() { EXPECT(srtp_dealloc(session) == srtp_err_status_ok); }
  srtp_t session{};
};

Packet Plain(bool control, uint16_t seq, uint8_t source, int size, bool ext) {
  Packet data{};
  for (int i = 0; i < size; ++i) data[i] = seq + 13 * i + source;
  data[0] = ext ? 0x92 : 0x80;
  data[1] = control ? 201 : 111;
  const int field = control ? size / 4 - 1 : seq;
  data[2] = field >> 8;
  data[3] = field;
  const auto pos = control ? 4 : 8;
  data[pos] = source;
  data[pos + 1] = 0x46;
  data[pos + 2] = 0x90;
  data[pos + 3] = 0x14;
  if (ext) {
    data[20] = 0xbe;
    data[21] = 0xde;
    data[22] = 0;
    data[23] = 2;
    std::fill_n(data.data() + 24, 8, 0);
  }
  return data;
}

void Reject(SipSrtp& native, bool control, const Packet& data, int size,
            size_t capacity = Packet{}.size()) {
  auto copy = data;
  int n = size;
  EXPECT(!native.Process(control, std::span(copy).first(capacity), n));
  EXPECT(n == size && copy == data);
}

void Compare(Key key) {
  Reference sender(key, false), peer(key, true);
  SipSrtp outgoing, incoming;
  EXPECT(outgoing.Open(false, key));
  EXPECT(incoming.Open(true, key));
  EXPECT(!outgoing.Open(true, key));
  EXPECT(!incoming.Open(false, key));
  auto check = [&](uint16_t seq, uint8_t source, bool control, int bytes,
                   bool ext) {
    const auto raw = Plain(control, seq, source, bytes, ext);
    alignas(4) auto expected = raw;
    auto data = raw;
    int n = bytes, m = bytes;
    auto status = control
                      ? srtp_protect_rtcp(sender.session, expected.data(), &m)
                      : srtp_protect(sender.session, expected.data(), &m);
    EXPECT(status == srtp_err_status_ok);
    EXPECT(outgoing.Process(control, data, n));
    EXPECT(n == m &&
           std::equal(data.begin(), data.begin() + n, expected.begin()));
    ++compared;
    if (!control) Reject(outgoing, false, raw, bytes);
    for (int i : {1, bytes - 1, n - 1}) {
      auto wrong = data;
      wrong[i] ^= 1;
      Reject(incoming, control, wrong, n);
    }
    if (control) {
      auto wrong = data;
      wrong[bytes] ^= 0x80;
      Reject(incoming, true, wrong, n);
      wrong = data;
      wrong[bytes + 3] ^= 1;
      Reject(incoming, true, wrong, n);
    }
    alignas(4) auto sent = data;
    EXPECT(incoming.Process(control, expected, m));
    EXPECT(m == bytes &&
           std::equal(raw.begin(), raw.begin() + m, expected.begin()));
    status = control ? srtp_unprotect_rtcp(peer.session, sent.data(), &n)
                     : srtp_unprotect(peer.session, sent.data(), &n);
    EXPECT(status == srtp_err_status_ok);
    EXPECT(n == bytes &&
           std::equal(raw.begin(), raw.begin() + n, sent.begin()));
    Reject(incoming, control, data, n + (control ? 14 : 10));
  };
  // The first packet of one SSRC is SRTCP. Cross a rollover with an
  // out-of-order packet in the old ROC and an independent media stream.
  check(1, 4, true, 8, false);
  for (uint16_t seq : {65533, 65535, 0, 65534, 1, 2})
    check(seq, 4, false, 160, false);
  for (int i = 0; i < 160; ++i) {
    check(i + 3, 4, false, i + 12, false);
    check(i, 7, false, i + 32, true);
    check(i + 2, 4, true, 8 + 4 * (i % 32), false);
    check(i, 7, true, 12 + 4 * (i % 31), false);
  }
  check(200, 4, false, 8192, true);
  check(200, 7, true, 8192, false);
}

void Rotate(Key key) {
  // Receiver reports may precede the first local speech or key packet.
  // The old worker bounded peer sources only. The trusted sender can
  // change its own SSRCs without discarding any earlier replay history.
  Reference sender(key, false), peer(key, true);
  SipSrtp outgoing, incoming;
  EXPECT(outgoing.Open(false, key));
  EXPECT(incoming.Open(true, key));
  for (int id = 1; id <= 34; ++id) {
    const bool control = id <= 2;
    const auto plain = Plain(control, 31, id, 64, false);
    alignas(4) auto expected = plain;
    alignas(4) auto data = plain;
    int n = 64, m = 64;
    auto status = control
                      ? srtp_protect_rtcp(sender.session, expected.data(), &m)
                      : srtp_protect(sender.session, expected.data(), &m);
    EXPECT(status == srtp_err_status_ok);
    EXPECT(outgoing.Process(control, data, n));
    EXPECT(n == m &&
           std::equal(data.begin(), data.begin() + n, expected.begin()));
    ++compared;
    if (control) {
      EXPECT(incoming.Process(true, expected, m));
      EXPECT(m == 64 &&
             std::equal(plain.begin(), plain.begin() + m, expected.begin()));
    } else {
      Reject(incoming, false, expected, m);
    }
    status = control ? srtp_unprotect_rtcp(peer.session, data.data(), &n)
                     : srtp_unprotect(peer.session, data.data(), &n);
    EXPECT(status == srtp_err_status_ok);
    EXPECT(n == 64 &&
           std::equal(plain.begin(), plain.begin() + n, data.begin()));
  }
  Reject(outgoing, false, Plain(false, 31, 3, 64, false), 64);
}

void Bounds(Key key) {
  SipSrtp sender, receiver;
  auto plain = Plain(false, 100, 1, 64, false);
  Reject(sender, false, plain, 64);
  EXPECT(sender.Open(false, key));
  EXPECT(receiver.Open(true, key));
  Reject(sender, false, plain, 64, 73);
  Reject(sender, false, plain, -1);
  Reject(sender, false, plain, 8193);
  Reject(sender, false, plain, 64, 63);
  for (int i = 0; i < 12; ++i) Reject(sender, false, plain, i);
  for (int i = 0; i < 22; ++i) {
    Reject(receiver, false, plain, i);
    Reject(receiver, true, plain, i);
  }
  auto malformed = plain;
  for (auto flag : {0x40, 0x8f, 0x90, 0x9a}) {
    malformed[0] = flag;
    Reject(sender, false, malformed, 32);
  }
  auto ext = Plain(false, 101, 1, 64, true);
  ext[22] = ext[23] = 0xff;
  Reject(sender, false, ext, 64);
  // Invalid packets cannot take an SSRC slot or advance the replay window.
  for (int id : {3, 4, 5})
    Reject(receiver, false, Plain(false, 200, id, 64, false), 64);
  Packet saved[2]{};
  for (int seq : {100, 101, 102, 103, 229}) {
    auto p = Plain(false, seq, 1, 64, false);
    int n = 64;
    EXPECT(sender.Process(false, p, n));
    if (seq == 101 || seq == 102)
      saved[seq - 101] = p;
    else
      EXPECT(receiver.Process(false, p, n));
  }
  Reject(receiver, false, saved[0], 74);
  int n = 74;
  EXPECT(receiver.Process(false, saved[1], n));
  EXPECT(n == 64);
  Reject(sender, false, plain, 64);
}
}  // namespace

int main() {
  EXPECT(srtp_init() == srtp_err_status_ok);
  Key key{};
  Bounds(key);
  Rotate(key);
  for (int i = 0; i < 4; ++i) {
    for (size_t j = 0; j < key.size(); ++j) key[j] = 91 * i + 31 * j;
    Compare(key);
  }
  EXPECT(srtp_shutdown() == srtp_err_status_ok);
  std::printf("PASS %zu packets, %zu checks\n", compared, checks);
}
