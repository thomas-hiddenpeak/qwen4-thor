// Fixed synthetic wire data produced by the libSRTP 2 peer, using
// bytes 0..29 as the test key and salt. No reference library is needed.
#include "sip_srtp.h"

#include <algorithm>
#include <array>
#include <cstdlib>
#include <string_view>

namespace {
using Packet = std::array<uint8_t, 64>;
void Require(bool ok) {
  if (!ok) std::abort();
}
int Decode(std::string_view hex, Packet& buffer) {
  constexpr std::string_view digits = "0123456789abcdef";
  Require(hex.size() % 2 == 0 && hex.size() <= 2 * buffer.size());
  int n = 0;
  while (!hex.empty()) {
    const auto a = digits.find(hex[0]), b = digits.find(hex[1]);
    Require(a < 16 && b < 16);
    buffer[n++] = a * 16 + b;
    hex.remove_prefix(2);
  }
  return n;
}
}  // namespace

int main() {
  q4t::service::SipSrtp send, reports, events;
  std::array<uint8_t, 30> key{};
  for (size_t i = 0; i < key.size(); ++i) key[i] = i;
  Require(send.Open(false, key) && reports.Open(true, key) &&
          events.Open(true, key));
  auto check = [&](bool control, std::string_view clear,
                   std::string_view wire) {
    Packet packet{}, expected{};
    int n = Decode(clear, packet);
    const int size = n, encrypted = Decode(wire, expected);
    const auto original = packet;
    Require(send.Process(control, packet, n));
    Require(n == encrypted && packet == expected);
    auto& receiver = control ? reports : events;
    auto bad = packet;
    bad[n - 1] ^= 1;
    Require(!receiver.Process(control, bad, n) && n == encrypted);
    Require(receiver.Process(control, packet, n));
    Require(n == size &&
            std::equal(packet.begin(), packet.begin() + n, original.begin()));
    n = encrypted;
    Require(!receiver.Process(control, expected, n) && n == encrypted);
    if (!control) {
      Require(!reports.Process(false, expected, n));
      auto duplicate = original;
      n = size;
      Require(!send.Process(false, duplicate, n) && duplicate == original);
    }
  };
  // Receiver reports first. Independently clocked events then change
  // sender, roll over and return to a previously used source.
  check(true, "80c9000100000001",
        "80c9000100000001800000012271a197fa87aea77f8b");
  check(true, "80c9000100000002",
        "80c9000100000002800000018fa186db4f66819c0c43");
  check(false, "8065fffe0000010000000003040a00a0",
        "8065fffe0000010000000003e14afb348d01ee9ce7ad3671dce6");
  check(false, "8065ffff0000010000000003048a00a0",
        "8065ffff0000010000000003fb0756b1033b3c0226394d4c00bd");
  check(false, "806500000000010000000003048a00a0",
        "8065000000000100000000039afc1fcac1e42d730ad70da79dd8");
  check(false, "806500010000010000000003048a00a0",
        "8065000100000100000000037ce3819549550951c768b72da349");
  check(false, "8065000e0000010000000004040a00a0",
        "8065000e0000010000000004f8b66f912cf4be54123f55d5166d");
  check(false, "806500020000010000000003048a00a0",
        "806500020000010000000003a927d58efcc1ba4065c26d5b1853");
}
