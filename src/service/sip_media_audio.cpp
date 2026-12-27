#include "sip_media_audio.h"

#include <algorithm>
#include <array>
#include <cmath>

#include "q4t/server/realtime_audio_export.h"
#include "q4t/server/realtime_pcm.h"

namespace q4t::service {
namespace {
using namespace std::chrono_literals;
constexpr size_t kMaxBytes = 131072;
int16_t Linear(float f) {
  return std::clamp(std::lround(f * 32768.), -32768L, 32767L);
}
void Append(SipPacket& pcm, int16_t sample) {
  pcm.push_back(uint16_t(sample) & 255);
  pcm.push_back(uint16_t(sample) >> 8);
}
}  // namespace

bool SipMediaAudio::Prepare(const LiveRtpCodec& codec,
                            const SipDtmfFormat& dtmf, bool transmit,
                            std::span<const LiveRtpCodec> formats) {
  codec_ = codec;
  dtmf_ = dtmf;
  transmit_ = transmit;
  split_ = dtmf.payload >= 0 && dtmf.rate != codec.rate;
  receive_codecs_.assign(formats.begin(), formats.end());
  if (receive_codecs_.empty()) receive_codecs_.push_back(codec);
  for (const auto& fmt : receive_codecs_) {
    if (fmt.rate == 48000) return opus_.Open(transmit && codec.rate == 48000);
  }
  return true;
}

bool SipMediaAudio::Start() {
  const auto now = SipClock::now();
  report_ = now + 1s;
  return rtp_.Start(codec_.rate, dtmf_.rate, now);
}

bool SipMediaAudio::Tone(unsigned number, bool start) {
  if (!transmit_ || !dtmf_.Allows(number)) return false;
  if (!start) {
    if (events_.empty() || events_.back().number != number) return false;
    events_.back().ends = 3;
    return true;
  }
  if (events_.size() >= 2) return false;
  const auto now = SipClock::now();
  events_.push_back({rtp_.Stamp(true, now), uint8_t(number), now, now});
  return true;
}

SipPacket SipMediaAudio::Event(SipTime now) {
  // End reports have fresh sequence numbers and identical timestamps and
  // durations. A new key may start after the first confirmed end.
  for (auto it = events_.begin(); it != events_.end(); ++it) {
    if (now < it->next) continue;
    const auto elapsed =
        std::chrono::duration_cast<std::chrono::milliseconds>(now - it->begin)
            .count();
    const auto ms = it->ends ? 120 : std::min<int64_t>(120, elapsed + 20);
    const int duration = std::max<int>(1, dtmf_.rate * ms / 1000);
    const std::array<uint8_t, 4> payload{
        it->number, uint8_t(10 | (it->ends ? 128 : 0)), uint8_t(duration >> 8),
        uint8_t(duration)};
    auto result =
        rtp_.Packet(true, dtmf_.payload, it->first, it->stamp, payload);
    it->first = false;
    it->next = now + 20ms;
    if (it->ends && !--it->ends) events_.erase(it);
    return result;
  }
  return {};
}

bool SipMediaAudio::QueueVoice(SipBytes pcm) {
  const bool opus = codec_.rate == 48000;
  if (!transmit_ || draining_ || pcm.size() % 2 ||
      voice_.size() * (opus ? 2 : 6) + pcm.size() > kMaxBytes)
    return false;
  voice_end_ = SipClock::now() + 60ms;
  if (!opus && !down_)
    down_.emplace(24000, 24000 * audio::AudioSessionSeconds(kMax), 8000, true,
                  kMax);
  std::array<float, 480> input;
  std::array<float, 200> output;
  while (!pcm.empty()) {
    const size_t count = std::min(input.size(), pcm.size() / 2);
    for (size_t i = 0; i < count; ++i) {
      const int16_t sample = int16_t(pcm[2 * i] | (pcm[2 * i + 1] << 8));
      if (opus)
        voice_.push_back(sample);
      else
        input[i] = float(sample) / 32768.f;
    }
    if (!opus) {
      audio::ResampleProgress progress;
      if (!down_->Process(std::span(input).first(count), output, &progress) ||
          progress.consumed != count)
        return false;
      for (float f : std::span(output).first(progress.produced))
        voice_.push_back(Linear(f));
    }
    pcm = pcm.subspan(2 * count);
  }
  return true;
}

void SipMediaAudio::EndAudio() {
  draining_ = true;
  jitter_.clear();
  queued_ = 0;
  if (!events_.empty() && !events_.back().ends) events_.back().ends = 3;
  FlushVoice();
}

// A short final burst can be followed by silence without a hangup.
// Drain the resampler and the Opus lookahead before the next talkspurt.
void SipMediaAudio::FlushVoice() {
  if (!voice_end_) return;
  voice_end_.reset();
  if (codec_.rate == 48000) {
    voice_.insert(voice_.end(), opus_.Delay(), 0);
    while (voice_.size() % 480) voice_.push_back(0);
    return;
  }
  std::array<float, 64> tail;
  size_t n = 0;
  healthy_ = down_->Finish(tail, &n) && down_->Drained();
  down_.reset();
  for (float f : std::span(tail).first(n)) voice_.push_back(Linear(f));
}

SipPacket SipMediaAudio::Voice(SipTime now) {
  const bool opus = codec_.rate == 48000;
  const size_t frame = opus ? 480 : 160;
  if (voice_end_ && now >= *voice_end_) FlushVoice();
  if (!healthy_ || voice_.empty() ||
      (!draining_ && ((voice_end_ && voice_.size() < frame) || now < next_)))
    return {};
  const size_t count = std::min(frame, voice_.size());
  std::array<int16_t, 480> linear{};
  std::copy_n(voice_.begin(), count, linear.begin());
  voice_.erase(voice_.begin(), voice_.begin() + count);
  std::array<uint8_t, 1500> bytes;
  int n = count;
  if (opus) {
    n = opus_.Encode(linear, bytes);
    if (n <= 0) {
      healthy_ = false;
      return {};
    }
  } else {
    bool mu = std::string_view(codec_.name) == "PCMU";
    for (size_t i = 0; i < count; ++i)
      bytes[i] = server::EncodeRealtimeG711(linear[i], mu);
  }
  const bool marker = !sent_ || now > next_ + 60ms;
  if (marker) {
    next_ = now;
    stamp_ = rtp_.Stamp(false, now);
  }
  auto data = rtp_.Packet(false, codec_.payload, marker, stamp_,
                          std::span(bytes).first(n));
  stamp_ += codec_.rate / 50;
  next_ += 20ms;
  sent_ = true;
  return data;
}

bool SipMediaAudio::Push(int lane, SipBytes data) {
  if (data.empty() || data.size() > 65535) return false;
  if (lane == kPcm) return QueueVoice(data);
  const auto now = SipClock::now();
  if (lane == kRtcp) {
    rtp_.Feedback(data, now);
    return true;
  }
  const auto header = SipRtpHeader::Parse(data);
  if (!header) return true;
  if (lane == kEvent) {
    rtp_.Received(*header, dtmf_.rate, now);
    return true;
  }
  auto it =
      std::ranges::find(receive_codecs_, data[1] & 127, &LiveRtpCodec::payload);
  if (it == receive_codecs_.end()) return true;
  const auto seq = rtp_.Received(*header, it->rate, now);
  if (seq <= delivered_ || jitter_.contains(seq)) return true;
  // Keep the authenticated replay window and the old appsrc byte limit.
  auto payload = header->payload;
  auto due = playout_.Due(seq, header->stamp, it->rate, now);
  jitter_.emplace(seq, Frame{{payload.begin(), payload.end()}, *it, due});
  queued_ += payload.size();
  while (queued_ > kMaxBytes || jitter_.size() > 128) {
    queued_ -= jitter_.begin()->second.bytes.size();
    delivered_ = jitter_.begin()->first;
    jitter_.erase(jitter_.begin());
  }
  return true;
}

SipPacket SipMediaAudio::FlushInput() {
  std::array<float, 160> tail;
  size_t n = 0;
  healthy_ = up_->Finish(tail, &n) && up_->Drained();
  up_.reset();
  input_end_.reset();
  SipPacket pcm;
  for (float f : std::span(tail).first(n)) Append(pcm, Linear(f));
  return pcm;
}

SipPacket SipMediaAudio::Decode(SipTime now) {
  if (draining_) return {};
  if (input_end_ && now >= *input_end_ && jitter_.empty()) return FlushInput();
  while (!jitter_.empty()) {
    const auto first = jitter_.begin();
    if (now < first->second.due) return {};
    if (up_ && first->second.codec.rate == 48000) return FlushInput();
    delivered_ = first->first;
    auto frame = std::move(first->second);
    jitter_.erase(first);
    queued_ -= frame.bytes.size();
    SipPacket pcm;
    if (frame.codec.rate == 48000) {
      std::array<int16_t, 2880> linear;
      const int n = opus_.Decode(frame.bytes, linear);
      if (n <= 0) continue;
      for (int i = 0; i < n; ++i) Append(pcm, linear[i]);
    } else {
      if (!up_)
        up_.emplace(8000, 8000 * audio::AudioSessionSeconds(kMax), 24000, true,
                    kMax);
      input_end_ = now + 60ms;
      using server::RealtimeAudioEncoding;
      const auto encoding = std::string_view(frame.codec.name) == "PCMU"
                                ? RealtimeAudioEncoding::kMuLaw
                                : RealtimeAudioEncoding::kALaw;
      std::array<float, 160> input;
      std::array<float, 512> output;
      SipBytes data = frame.bytes;
      while (!data.empty()) {
        const size_t count = std::min(data.size(), input.size());
        for (size_t i = 0; i < count; ++i)
          input[i] = server::DecodeRealtimeSample(encoding, data[i]);
        audio::ResampleProgress progress;
        if (!up_->Process(std::span(input).first(count), output, &progress) ||
            progress.consumed != count) {
          healthy_ = false;
          return {};
        }
        for (float f : std::span(output).first(progress.produced))
          Append(pcm, Linear(f));
        data = data.subspan(count);
      }
    }
    if (!pcm.empty()) return pcm;
  }
  return {};
}

SipPacket SipMediaAudio::Pull(int lane) {
  const auto now = SipClock::now();
  if (!healthy_ || ended_) return {};
  if (lane == kPcm) return Decode(now);
  if (lane == kRtp) {
    auto event = Event(now);
    if (!event.empty()) return event;
    return Voice(now);
  }
  const bool finish = draining_ && voice_.empty() && events_.empty();
  if (!finish && now < report_) return {};
  auto packet = rtp_.Report(report_index_, now, finish);
  if (report_index_++ == size_t(split_)) {
    report_index_ = 0;
    report_ = now + 1s;
    ended_ = finish;
  }
  return packet;
}

int SipMediaAudio::Timeout() const {
  const auto now = SipClock::now();
  auto due = std::min(now + 250ms, report_);
  if (!jitter_.empty()) due = std::min(due, jitter_.begin()->second.due);
  if (draining_ && !voice_.empty()) return 0;
  if (input_end_ && jitter_.empty() && !draining_)
    due = std::min(due, *input_end_);
  if (voice_end_) due = std::min(due, *voice_end_);
  if ((!voice_end_ && !voice_.empty()) ||
      voice_.size() >= (codec_.rate == 48000 ? 480u : 160u))
    due = std::min(due, next_);
  for (const auto& key : events_) due = std::min(due, key.next);
  if (due <= now) return 0;
  return std::chrono::ceil<std::chrono::milliseconds>(due - now).count();
}
}  // namespace q4t::service
