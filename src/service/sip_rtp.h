// RFC 3550 state for one authenticated peer and at most two RTP clocks.
#pragma once

#include <array>
#include <chrono>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <vector>

namespace q4t::service {
using SipPacket = std::vector<uint8_t>;
using SipBytes = std::span<const uint8_t>;
using SipClock = std::chrono::steady_clock;
using SipTime = SipClock::time_point;

struct SipRtpHeader {
  uint32_t ssrc, stamp;
  uint16_t sequence;
  SipBytes payload;
  static std::optional<SipRtpHeader> Parse(SipBytes data);
};

// Reordering affects packet availability, never the remote sample rate.
class SipPlayout {
 public:
  SipTime Due(int64_t seq, uint32_t stamp, int rate, SipTime now);

 private:
  int64_t high_ = -1;
  uint32_t stamp_ = 0;
  int rate_ = 0;
  SipTime due_{};
};

class SipRtp {
 public:
  bool Start(int voice_rate, int event_rate, SipTime now);
  uint32_t Stamp(bool event, SipTime now) const;
  SipPacket Packet(bool event, int payload, bool marker, uint32_t stamp,
                   SipBytes bytes);
  int64_t Received(const SipRtpHeader& header, int rate, SipTime now);
  void Feedback(SipBytes data, SipTime now);
  SipPacket Report(size_t i, SipTime now, bool finish);

 private:
  struct Sender {
    uint32_t id = 0, initial = 0, packets = 0, bytes = 0;
    uint16_t sequence = 0;
    int rate = 0;
  };
  struct Peer {
    uint32_t id = 0, last_sr = 0;
    SipTime sr_time{};
    int64_t first = 0, highest = 0, received = 0, prior = 0, lost = 0;
    uint32_t transit = 0;
    double jitter = 0;
    int rate = 0;
  };
  Peer* Source(uint32_t id);
  std::array<Sender, 2> senders_{};
  std::array<Peer, 2> peers_{};
  size_t last_ = 0, peer_count_ = 0;
  SipTime start_{};
  std::string cname_;
};
}  // namespace q4t::service
