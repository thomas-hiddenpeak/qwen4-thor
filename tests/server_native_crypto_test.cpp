#include "q4t/server/native_crypto.h"

#include <algorithm>
#include <stdexcept>
#include <utility>

#include "q4t/test.h"

namespace {
using namespace q4t::server;
std::string Unhex(std::string_view text) {
  std::string bytes;
  for (size_t i = 0; i < text.size(); i += 2)
    bytes.push_back(static_cast<char>(
        std::stoul(std::string(text.substr(i, 2)), nullptr, 16)));
  return bytes;
}
template <size_t Size>
std::array<uint8_t, Size> Fixed(std::string_view text) {
  const auto bytes = Unhex(text);
  if (bytes.size() != Size) throw std::runtime_error("crypto fixture size");
  std::array<uint8_t, Size> result{};
  std::copy(bytes.begin(), bytes.end(), result.begin());
  return result;
}
}  // namespace

Q4T_TEST(native_crypto_nist_aes256gcm_known_answer) {
  // NIST public test vector, as published in OpenSSL's AES-GCM demo:
  // https://github.com/openssl/openssl/blob/openssl-3.0.13/demos/cipher/aesgcm.c
  // Only numerical vector data is reused; the implementation is independent.
  const auto key = Fixed<32>(
      "eebc1f57487f51921c0465665f8ae6d1658bb26de6f8a069a3520293a572078f");
  const auto nonce = Fixed<12>("99aa3e68ed8173a0eed06684");
  const auto aad = Unhex("4d23c3cec334b49bdb370c437fec78de");
  const auto plain = Unhex("f56e87055bc32d0eeb31b2eacc2bf2a5");
  const auto expected = Unhex("f7264413a84c0e7cd536867eb9f21736");
  const auto expected_tag = Fixed<16>("67ba0510262ae487d737ee6298f77e0c");
  std::string encrypted, decrypted;
  CryptoTag tag{};
  Q4T_CHECK(CryptoAvailable() == CryptoResult::kOk);
  Q4T_CHECK(CryptoSeal(key, nonce, aad, plain, &encrypted, &tag) ==
            CryptoResult::kOk);
  Q4T_CHECK(encrypted == expected && tag == expected_tag);
  Q4T_CHECK(CryptoOpen(key, nonce, aad, expected, expected_tag, &decrypted) ==
            CryptoResult::kOk);
  Q4T_CHECK(decrypted == plain);
  return true;
}

Q4T_TEST(native_crypto_empty_binary_and_utf8_roundtrip) {
  CryptoKey key{};
  CryptoNonce nonce{};
  Q4T_CHECK(CryptoRandom(key) == CryptoResult::kOk);
  const std::string samples[] = {"", std::string("a\0b\xff", 4),
                                 "真实推理：资料与运行记录✅"};
  for (const auto& plain : samples) {
    Q4T_CHECK(CryptoRandom(nonce) == CryptoResult::kOk);
    CryptoTag tag{};
    std::string encrypted, decrypted = "unchanged";
    Q4T_CHECK(CryptoSeal(key, nonce, "client:a", plain, &encrypted, &tag) ==
              CryptoResult::kOk);
    Q4T_CHECK(CryptoOpen(key, nonce, "client:a", encrypted, tag, &decrypted) ==
              CryptoResult::kOk);
    Q4T_CHECK(decrypted == plain && encrypted.size() == plain.size());
  }
  return true;
}

Q4T_TEST(native_crypto_rejects_every_authenticated_component_without_output) {
  CryptoKey key{};
  CryptoNonce nonce{};
  CryptoTag tag{};
  std::string encrypted;
  Q4T_CHECK(CryptoSeal(key, nonce, "aad", "private reasoning", &encrypted,
                       &tag) == CryptoResult::kOk);
  for (int part = 0; part < 6; ++part) {
    auto wrong_key = key;
    auto wrong_nonce = nonce;
    auto wrong_tag = tag;
    auto wrong_cipher = encrypted;
    std::string wrong_aad = "aad", output = "unchanged";
    if (part == 0) wrong_key[0] ^= 1;
    if (part == 1) wrong_nonce[11] ^= 1;
    if (part == 2) wrong_tag[15] ^= 1;
    if (part == 3) wrong_cipher[2] ^= 1;
    if (part == 4) wrong_aad += 'x';
    if (part == 5) wrong_cipher.pop_back();
    Q4T_CHECK(CryptoOpen(wrong_key, wrong_nonce, wrong_aad, wrong_cipher,
                         wrong_tag, &output) == CryptoResult::kAuthentication);
    Q4T_CHECK(output == "unchanged");
  }
  return true;
}

Q4T_TEST(native_crypto_limits_are_transactional) {
  const CryptoKey key{};
  const CryptoNonce nonce{};
  CryptoTag tag{};
  std::string output = "unchanged", plain(kCryptoPlaintextLimit + 1, 'x');
  Q4T_CHECK(CryptoSeal(key, nonce, "", plain, &output, &tag) ==
            CryptoResult::kInvalid);
  Q4T_CHECK(output == "unchanged");
  Q4T_CHECK(CryptoOpen(key, nonce, "", plain, tag, &output) ==
            CryptoResult::kInvalid);
  plain = "input";
  const std::string aad(kCryptoAadLimit + 1, 'a');
  Q4T_CHECK(CryptoSeal(key, nonce, aad, plain, &output, &tag) ==
            CryptoResult::kInvalid);
  Q4T_CHECK(CryptoOpen(key, nonce, aad, plain, tag, &output) ==
            CryptoResult::kInvalid);
  Q4T_CHECK(output == "unchanged");
  return true;
}

Q4T_TEST(native_crypto_random_and_wipe) {
  CryptoKey a{}, b{};
  Q4T_CHECK(CryptoRandom(a) == CryptoResult::kOk &&
            CryptoRandom(b) == CryptoResult::kOk && a != b);
  CryptoWipe(a);
  Q4T_CHECK(
      std::all_of(a.begin(), a.end(), [](uint8_t byte) { return !byte; }));
  std::string secret = "secret";
  CryptoWipe(&secret);
  Q4T_CHECK(secret.empty());
  std::array<uint8_t, 257> too_large;
  too_large.fill(1);
  Q4T_CHECK(CryptoRandom(too_large) == CryptoResult::kInvalid);
  Q4T_CHECK(std::all_of(too_large.begin(), too_large.end(),
                        [](uint8_t byte) { return !byte; }));
  return true;
}

#ifdef Q4T_GRAMMAR_PROCESS_TESTS
Q4T_TEST(native_crypto_dependency_failure_is_request_local_and_recoverable) {
  struct Reset {
    ~Reset() { SetCryptoUnavailableForTesting(false); }
  } reset;
  SetCryptoUnavailableForTesting(true);
  std::string output = "unchanged";
  CryptoTag tag{};
  Q4T_CHECK(CryptoAvailable() == CryptoResult::kUnavailable);
  Q4T_CHECK(CryptoSeal({}, {}, "a", "p", &output, &tag) ==
            CryptoResult::kUnavailable);
  Q4T_CHECK(CryptoOpen({}, {}, "a", "p", tag, &output) ==
            CryptoResult::kUnavailable);
  Q4T_CHECK(output == "unchanged");
  SetCryptoUnavailableForTesting(false);
  Q4T_CHECK(CryptoSeal({}, {}, "a", "p", &output, &tag) == CryptoResult::kOk);
  return true;
}
#endif

Q4T_TEST(native_crypto_partial_blocks_are_compatible_and_allow_aliasing) {
  // AESGCM from Python cryptography 41.0.7. Both input tails need padding.
  CryptoKey key{};
  CryptoNonce nonce{};
  std::string aad, text;
  for (size_t i = 0; i < key.size(); ++i) {
    key[i] = i;
    if (i < nonce.size()) nonce[i] = i;
    if (i < 17) aad += static_cast<char>(i);
    if (i < 31) text += static_cast<char>(i);
  }
  const auto original = text;
  const auto expected =
      Unhex("4703d418c1e0c41c85489d80bde4766293c79527e46e496b207eff9e01741e");
  const auto expected_tag = Fixed<16>("434dc8e3a32af6465b403a1d306aa0d5");
  CryptoTag tag{};
  Q4T_CHECK(CryptoSeal(key, nonce, aad, text, &text, &tag) ==
            CryptoResult::kOk);
  Q4T_CHECK(text == expected && tag == expected_tag);
  for (size_t i = 0; i < tag.size(); ++i) {
    auto changed = tag;
    changed[i] ^= 1;
    Q4T_CHECK(CryptoOpen(key, nonce, aad, text, changed, &text) ==
              CryptoResult::kAuthentication);
    Q4T_CHECK(text == expected);
  }
  Q4T_CHECK(CryptoOpen(key, nonce, aad, text, tag, &text) == CryptoResult::kOk);
  Q4T_CHECK(text == original);
  return true;
}

Q4T_TEST(native_crypto_hmac_sha256_short_long_and_limit_keys) {
  // RFC 4231 cases 1 and 6, followed by a boundary case from Python hmac.
  std::string out;
  Q4T_CHECK(CryptoHmacSha256(std::string(20, '\x0b'), "Hi There", &out) ==
            CryptoResult::kOk);
  Q4T_CHECK(out == "sDRMYdjbOFNcqK/OrwvxK4gdwgDJgz2nJuk3bC4yz/c=");
  Q4T_CHECK(
      CryptoHmacSha256(std::string(131, '\xaa'),
                       "Test Using Larger Than Block-Size Key - Hash Key First",
                       &out) == CryptoResult::kOk);
  Q4T_CHECK(out == "YOQxWR7gtn8Niiaqy/W3f44LxiE3KMUUBUYEDw7jf1Q=");
  Q4T_CHECK(CryptoHmacSha256(std::string(4096, 'x'), "", &out) ==
            CryptoResult::kOk);
  Q4T_CHECK(CryptoHmacSha256(std::string(4097, 'x'), "", &out) ==
            CryptoResult::kInvalid);
  Q4T_CHECK(CryptoHmacSha256("", "data", &out) == CryptoResult::kInvalid);
  Q4T_CHECK(out == "GjKL+DdXLOazsfogEudV+B2wfHCFrPUlEu6z6d6UaO4=");
  return true;
}

Q4T_TEST(native_crypto_upload_checksum_crosses_padding_boundary) {
  constexpr std::pair<size_t, std::string_view> cases[]{
      {55, "04364420e25c512fd958a70738aa8f72"},
      {56, "668a72d5ba17f08e62dabcafad6db14b"},
      {63, "7dc2ca208106a2f703567bdff99d8981"},
      {64, "c1bb4f81d892b2d57947682aeb252456"},
      {65, "1bc932052302d074bdec39795fe00cf6"},
      {119, "ab347a5f68c8a443cfcddc633f12c24f"},
      {120, "fb98667f98096de92620b64f46e1c5b5"}};
  for (auto [size, expected] : cases) {
    const std::string bytes(size, 'x');
    const std::string_view input(bytes);
    for (size_t split = 0; split <= size; ++split) {
      CryptoMd5 md;
      std::string out;
      Q4T_CHECK(md.Begin() == CryptoResult::kOk);
      Q4T_CHECK(md.Update(input.substr(0, split)) == CryptoResult::kOk);
      Q4T_CHECK(md.Update(input.substr(split)) == CryptoResult::kOk);
      Q4T_CHECK(md.Finish(&out) == CryptoResult::kOk && out == expected);
      Q4T_CHECK(md.Update("") == CryptoResult::kInvalid);
    }
  }
  return true;
}
