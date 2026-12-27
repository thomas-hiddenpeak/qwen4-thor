// No GPU, network, plugins or Opus library. Native negotiation and RTP clocks.
#include "sip_media_offer.h"
#include "sip_rtp.h"

#include <cassert>
#include <chrono>
#include <string>

int main() {
  using namespace q4t::service;
  using namespace std::chrono_literals;
  const auto formats = SipLocalFormats::Installed();
  assert(formats.codecs.size() == 2 && formats.events.size() == 1);
  SipMediaKey key{};
  std::string peer = "127.0.0.1";
  auto valid = SipMediaProposal(formats, peer, 4000, 4001, key, 4);
  assert(!valid.contains("OPUS") && valid.contains("PCMA") &&
         valid.contains("PCMU") && valid.contains("telephone-event"));
  const auto accepted = [&](const std::string& wire) {
    SipMediaOffer offer;
    return ParseSipMediaOffer(wire, peer, &offer, &formats);
  };
  assert(accepted(valid));
  for (const char* duplicate :
       {"a=rtpmap:0 PCMU/8000", "a=sendonly", "a=rtcp:4001",
        "c=IN IP4 127.0.0.2", "a=rtpmap:1000 PCMU/8000"})
    assert(!accepted(valid + duplicate + "\r\n"));
  assert(!accepted(valid + std::string(1, '\0')));
  assert(!accepted(valid + std::string(65536, 'x')));
  auto bad = valid;
  bad.replace(bad.find(" 0 8 "), 5, " 0 0 ");
  assert(!accepted(bad));
  bad = valid;
  bad.replace(bad.find("4000"), 4, "65536");
  assert(!accepted(bad));

  SipRtp rtp;
  auto now = SipClock::now();
  SipPlayout clock;
  assert(clock.Due(1, 0xffffff60u, 8000, now) == now + 60ms);
  assert(clock.Due(3, 160, 8000, now + 40ms) == now + 100ms);
  assert(clock.Due(2, 0, 8000, now + 55ms) == now + 80ms);
  assert(clock.Due(4, 320, 8000, now + 67ms) == now + 120ms);
  assert(clock.Due(5, 1234, 48000, now + 80ms) == now + 140ms);
  assert(clock.Due(6, 2194, 48000, now + 117ms) == now + 160ms);
  assert(clock.Due(7, 0x7fffffff, 48000, now + 120ms) == now + 180ms);
  assert(rtp.Start(48000, 8000, now));
  assert(rtp.Stamp(true, now + 1s) - rtp.Stamp(true, now) == 8000);
  assert(rtp.Stamp(false, now + 1s) - rtp.Stamp(false, now) == 48000);
  SipPacket payload{5, 10, 0, 160};
  SipPacket keypress = rtp.Packet(true, 101, true, 12, payload);
  auto first = SipRtpHeader::Parse(keypress);
  assert(first && first->stamp == 12 && first->payload.size() == 4);
  keypress[0] |= 0x20;
  keypress.push_back(0);
  assert(!SipRtpHeader::Parse(keypress));
  keypress.back() = 1;
  assert(SipRtpHeader::Parse(keypress)->payload.size() == 4);
  keypress[0] |= 0x10;
  assert(!SipRtpHeader::Parse(keypress));
  assert(rtp.Received({1, 0, 65534, {}}, 8000, now) == 65534);
  assert(rtp.Received({1, 320, 0, {}}, 8000, now + 40ms) == 65536);
  assert(rtp.Received({1, 160, 65535, {}}, 8000, now + 50ms) == 65535);
  SipPacket malformed(28);
  malformed[0] = 128;
  malformed[1] = 200;
  malformed[3] = 8;
  malformed[7] = 1;
  malformed[10] = 37;
  rtp.Feedback(malformed, now);
  auto rr = rtp.Report(0, now + 1s, false);
  assert(rr[0] == 129 && rr[1] == 201 && rr[15] == 0 && rr[17] == 1 && !rr[24]);
  malformed[3] = 6;
  rtp.Feedback(malformed, now);
  auto sr = rtp.Report(1, now + 1s, true);
  assert(sr[0] == 129 && sr[1] == 200 && sr[23] == 1 && sr[27] == 4 &&
         sr[44] == 37 && sr[49] == 1 && sr[53] == 202 &&
         sr[sr.size() - 7] == 203);
}
