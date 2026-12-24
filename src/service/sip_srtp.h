// SIP SDES media only. One key and direction for the life of a dialog.
#pragma once

#include <array>
#include <bitset>
#include <cstdint>
#include <span>

#include "../server/crypto_blocks.h"

namespace q4t::service {
class SipSrtp {
 public:
  static constexpr size_t kTrailer = 14;
  SipSrtp() = default;
  SipSrtp(const SipSrtp&) = delete;
  SipSrtp& operator=(const SipSrtp&) = delete;
  ~SipSrtp();

  bool Open(bool inbound, const std::array<uint8_t, 30>& master);
  // The complete buffer includes any room for the tag and SRTCP index.
  // A rejection neither changes the datagram nor advances either window.
  bool Process(bool control, std::span<uint8_t> buffer, int& length);

 private:
  struct Window {
    std::bitset<128> seen;
    uint64_t highest = 0;
    bool Fresh(uint64_t index) const;
    void Record(uint64_t index);
    uint64_t Estimate(uint16_t seq) const;
  };
  struct Source {
    bool used = false;
    uint32_t id = 0;
    Window media, control;
  };
  struct Keys {
    crypto::RoundKeys<11> rounds{};
    crypto::Block salt{};
    std::array<uint8_t, 20> auth{};
  };
  Keys media_, control_;
  // Voice and a separately clocked telephone event stream. The carrier
  // applies the negotiated source and payload restrictions on top.
  std::array<Source, 2> sources_{};
  uint64_t media_count_ = 0, control_count_ = 0;
  bool inbound_ = false, open_ = false;
};
}  // namespace q4t::service
