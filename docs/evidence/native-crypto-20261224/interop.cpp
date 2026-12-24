// Synthetic interoperability vectors for the standalone check in README.md.
// This executable emits a one-way digest of the ciphertext plus tag, the
// HMAC, the multipart checksum and the WebSocket response for each case.
#ifdef NDEBUG
#error "The interoperability check requires assertions"
#endif
#include "q4t/server/native_crypto.h"
#include "q4t/io/base64.h"
#include "q4t/trace/sha256.h"
#include <cassert>
#include <iostream>
#include <algorithm>
using namespace q4t::server;
std::string Data(size_t n, unsigned seed) {
  std::string s(n, '\0');
  for (size_t i = 0; i < n; ++i) s[i] = char((i * 37 + (i >> 8) + seed) & 255);
  return s;
}
int main() {
  assert(CryptoAvailable() == CryptoResult::kOk);
  for (size_t t = 0; t <= 260; ++t) {
    size_t n = t < 256    ? t
               : t == 256 ? 4095
               : t == 257 ? 65535
               : t == 258 ? 65536
               : t == 259 ? 262147
                          : kCryptoPlaintextLimit;
    std::string aad = Data(t == 260 ? kCryptoAadLimit : (17 * t) % 139, t + 1);
    auto msg = Data(n, t + 7);
    auto keystr = Data(32, t + 31), iv = Data(12, t + 3);
    iv[0] = char(t >> 8);
    CryptoKey key{};
    CryptoNonce nonce{};
    std::copy_n(keystr.begin(), 32, key.begin());
    std::copy_n(iv.begin(), 12, nonce.begin());
    CryptoTag tag{};
    std::string cipher = msg;
    assert(CryptoSeal(key, nonce, aad, cipher, &cipher, &tag) ==
           CryptoResult::kOk);
    std::string rec = cipher;
    assert(CryptoOpen(key, nonce, aad, rec, tag, &rec) == CryptoResult::kOk &&
           rec == msg);
    if (t < 256) {
      tag[t % 16] ^= 1;
      assert(CryptoOpen(key, nonce, aad, cipher, tag, &rec) ==
                 CryptoResult::kAuthentication &&
             rec == msg);
      tag[t % 16] ^= 1;
    }
    std::string mac, check, ws, accept;
    assert(CryptoHmacSha256(Data(t == 260 ? 4096 : t + 1, t + 5), msg, &mac) ==
           CryptoResult::kOk);
    CryptoMd5 md;
    assert(md.Begin() == CryptoResult::kOk);
    for (size_t pos = 0; pos < n; pos += 1 + t % 91)
      assert(md.Update(std::string_view(msg).substr(pos, 1 + t % 91)) ==
             CryptoResult::kOk);
    assert(md.Finish(&check) == CryptoResult::kOk);
    assert(q4t::io::EncodeBase64(Data(16, t + 8), 24, &ws).ok());
    assert(CryptoWebSocketAccept(ws, &accept) == CryptoResult::kOk);
    cipher.append(reinterpret_cast<const char*>(tag.data()), tag.size());
    auto h = q4t::trace::Sha256(
        {reinterpret_cast<const uint8_t*>(cipher.data()), cipher.size()});
    std::cout << n << ' ' << q4t::trace::HexDigest(h) << ' ' << mac << ' '
              << check << ' ' << accept << '\n';
  }
}
