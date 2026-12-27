// Remaining system codec used by the old Opus plugin. Explicit release blocker.
#pragma once

#include <cstdint>
#include <span>

struct OpusEncoder;
struct OpusDecoder;

namespace q4t::service {
class SipOpus {
 public:
  SipOpus() = default;
  SipOpus(const SipOpus&) = delete;
  SipOpus& operator=(const SipOpus&) = delete;
  ~SipOpus();
  static bool Available();
  bool Open(bool send);
  int Delay() const { return delay_; }
  int Encode(std::span<const int16_t> pcm, std::span<uint8_t> payload);
  int Decode(std::span<const uint8_t> payload, std::span<int16_t> pcm);

 private:
  OpusEncoder* encoder_ = nullptr;
  OpusDecoder* decoder_ = nullptr;
  int delay_ = 0;
};
}  // namespace q4t::service
