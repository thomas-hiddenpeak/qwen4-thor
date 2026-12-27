#pragma once

#include <deque>
#include <map>

#include "q4t/audio/stream_resample.h"
#include "sip_media_dtmf.h"
#include "sip_opus.h"
#include "sip_rtp.h"

namespace q4t::service {
// Single-owner session. Only authenticated packets reach the media clocks.
class SipMediaAudio {
 public:
  bool Prepare(const LiveRtpCodec& codec, const SipDtmfFormat& dtmf,
               bool transmit, std::span<const LiveRtpCodec> receive_codecs);
  bool Tone(unsigned number, bool start);
  bool Start();
  bool Push(int lane, SipBytes data);
  SipPacket Pull(int lane);
  bool Healthy() const { return healthy_; }
  void EndAudio();
  bool OutputEnded() const { return ended_ && healthy_; }
  int Timeout() const;
  enum { kPcm, kRtp, kRtcp, kEvent };

 private:
  bool QueueVoice(SipBytes pcm);
  void FlushVoice();
  SipPacket FlushInput();
  SipPacket Voice(SipTime now);
  SipPacket Event(SipTime now);
  SipPacket Decode(SipTime now);
  struct Frame {
    SipPacket bytes;
    LiveRtpCodec codec;
    SipTime due;
  };
  struct Key {
    uint32_t stamp;
    uint8_t number;
    SipTime begin, next;
    int ends = 0;
    bool first = true;
  };
  LiveRtpCodec codec_;
  SipDtmfFormat dtmf_;
  std::vector<LiveRtpCodec> receive_codecs_;
  SipRtp rtp_;
  SipPlayout playout_;
  SipOpus opus_;
  static constexpr auto kMax = audio::AudioSessionDuration::kOutboundSip;
  std::optional<audio::AsrStreamResampler> down_, up_;
  std::optional<SipTime> voice_end_, input_end_;
  std::deque<int16_t> voice_;
  std::deque<Key> events_;
  std::map<int64_t, Frame> jitter_;
  int64_t delivered_ = -1;
  size_t queued_ = 0;
  bool transmit_ = false, sent_ = false, healthy_ = true;
  bool draining_ = false, ended_ = false, split_ = false;
  SipTime report_{}, next_{};
  size_t report_index_ = 0;
  uint32_t stamp_ = 0;
};
}  // namespace q4t::service
