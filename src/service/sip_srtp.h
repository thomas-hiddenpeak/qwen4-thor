// SIP SDES media only. One key and direction for the life of a dialog.
#pragma once

#include <array>
#include <bitset>
#include <cstdint>
#include <map>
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
    Window media, control;
  };
  struct Keys {
    crypto::RoundKeys<11> rounds{};
    crypto::Block salt{};
    std::array<uint8_t, 20> auth{};
  };
  Keys media_, control_;
  // At most two authenticated peer sources (voice and telephone events).
  // Local RTP sessions can change SSRC after their first receiver reports.
  // Keep every local window until the dialog ends, even after a rotation.
  std::map<uint32_t, Source> sources_;
  uint64_t media_count_ = 0, control_count_ = 0;
  bool inbound_ = false, open_ = false;
};
}  // namespace q4t::service
