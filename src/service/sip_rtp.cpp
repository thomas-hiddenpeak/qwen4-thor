#include "sip_rtp.h"

#include <sys/random.h>

#include <algorithm>
#include <cmath>

namespace q4t::service {
namespace {
uint32_t Word(SipBytes data, size_t offset) {
  return (uint32_t(data[offset]) << 24) | (uint32_t(data[offset + 1]) << 16) |
         (uint32_t(data[offset + 2]) << 8) | data[offset + 3];
}
void Write(SipPacket& data, uint32_t word) {
  for (int shift : {24, 16, 8, 0}) data.push_back(word >> shift);
}
uint32_t Ticks(SipClock::duration duration, int rate) {
  return std::chrono::duration_cast<std::chrono::microseconds>(duration)
             .count() *
         rate / 1000000;
}
}  // namespace

std::optional<SipRtpHeader> SipRtpHeader::Parse(SipBytes data) {
  if (data.size() < 12 || data[0] >> 6 != 2) return {};
  size_t offset = 12 + 4 * (data[0] & 15);
  if (data[0] & 16) {
    if (data.size() < offset + 4) return {};
    offset += 4 + (Word(data, offset) & 65535) * 4;
  }
  if (data[0] & 32) {
    const auto padding = data.back();
    if (!padding || padding > data.size()) return {};
    data = data.first(data.size() - padding);
  }
  if (offset >= data.size()) return {};
  return SipRtpHeader{Word(data, 8), Word(data, 4), uint16_t(Word(data, 0)),
                      data.subspan(offset)};
}

SipTime SipPlayout::Due(int64_t seq, uint32_t stamp, int rate, SipTime now) {
  using namespace std::chrono_literals;
  auto due = now + 60ms;
  if (rate > 0 && rate == rate_) {
    const int64_t delta = int32_t(stamp - stamp_);
    const auto sample =
        due_ + std::chrono::nanoseconds(delta * 1000000000 / rate);
    // Restart on clock discontinuity or idle. Never let a timestamp hold
    // the head of the queue indefinitely or retime an already late packet.
    if (sample >= now - 60ms && sample <= now + 120ms)
      due = std::max(now, sample);
    else if (seq < high_)
      due = now;
  }
  if (seq > high_) {
    high_ = seq;
    rate_ = rate;
    stamp_ = stamp;
    due_ = due;
  }
  return due;
}

bool SipRtp::Start(int voice_rate, int event_rate, SipTime now) {
  std::array<uint32_t, 9> seeds;
  if (getrandom(seeds.data(), sizeof(seeds), 0) != ssize_t(sizeof(seeds)) ||
      seeds[0] == seeds[3])
    return false;
  start_ = now;
  if (event_rate && event_rate != voice_rate) last_ = 1;
  for (size_t i = 0; i <= last_; ++i) {
    auto& s = senders_[i];
    s.id = seeds[i * 3];
    s.initial = seeds[i * 3 + 1];
    s.sequence = seeds[i * 3 + 2];
    s.rate = i ? event_rate : voice_rate;
  }
  // A per-dialog opaque CNAME binds the two clocks without host information.
  for (int i = 6; i < 9; ++i) cname_ += std::to_string(seeds[i]) + ".";
  return true;
}

uint32_t SipRtp::Stamp(bool event, SipTime now) const {
  const auto& s = senders_[event ? last_ : 0];
  return s.initial + Ticks(now - start_, s.rate);
}

SipPacket SipRtp::Packet(bool event, int payload, bool marker, uint32_t stamp,
                         SipBytes bytes) {
  auto& s = senders_[event ? last_ : 0];
  SipPacket packet;
  packet.reserve(12 + bytes.size());
  Write(packet, 0x80000000u | (uint32_t(marker) << 23) | (payload << 16) |
                    s.sequence++);
  Write(packet, stamp);
  Write(packet, s.id);
  packet.insert(packet.end(), bytes.begin(), bytes.end());
  s.packets++;
  s.bytes += bytes.size();
  return packet;
}

SipRtp::Peer* SipRtp::Source(uint32_t id) {
  for (size_t i = 0; i < peer_count_; ++i)
    if (peers_[i].id == id) return &peers_[i];
  if (peer_count_ == peers_.size()) return nullptr;
  auto& peer = peers_[peer_count_++];
  peer.id = id;
  return &peer;
}

int64_t SipRtp::Received(const SipRtpHeader& header, int rate, SipTime now) {
  Peer* p = Source(header.ssrc);
  if (!p) return -1;
  if (!p->received) p->first = p->highest = header.sequence;
  const auto sequence =
      p->highest + int16_t(header.sequence - uint16_t(p->highest));
  p->highest = std::max(p->highest, sequence);
  p->first = std::min(p->first, sequence);
  ++p->received;
  const auto transit = Ticks(now - start_, rate) - header.stamp;
  if (rate == p->rate)
    p->jitter +=
        (std::abs(double(int32_t(transit - p->transit))) - p->jitter) / 16.;
  else
    p->jitter = 0;
  p->transit = transit;
  p->rate = rate;
  return sequence;
}

void SipRtp::Feedback(SipBytes data, SipTime now) {
  // Accept the LSR reference only from the authenticated leading SR.
  if (data.size() < 28 || data[1] != 200) return;
  auto rest = data;
  while (!rest.empty()) {
    if (rest.size() < 4 || rest[0] >> 6 != 2) return;
    const size_t n = 4 + 4 * (Word(rest, 0) & 65535);
    if (n > rest.size()) return;
    size_t usable = n;
    if (rest[0] & 32) {
      if (n != rest.size() || !rest[n - 1] || rest[n - 1] > n - 4) return;
      usable -= rest[n - 1];
    }
    if ((rest[1] == 200 || rest[1] == 201) &&
        usable < (rest[1] == 200 ? 28u : 8u) + 24 * (rest[0] & 31))
      return;
    rest = rest.subspan(n);
  }
  if (auto* peer = Source(Word(data, 4))) {
    peer->last_sr = Word(data, 10);
    peer->sr_time = now;
  }
}

SipPacket SipRtp::Report(size_t i, SipTime now, bool finish) {
  // Send one compound datagram per local SSRC, each with its own SRTCP
  // index. The same receiver statistics must cover both reports.
  if (i > last_) return {};
  SipPacket result;
  const auto& s = senders_[i];
  Write(result, s.packets ? 0x80c80006 : 0x80c90001);
  Write(result, s.id);
  if (s.packets) {
    using namespace std::chrono;
    const auto ns =
        duration_cast<nanoseconds>(system_clock::now().time_since_epoch())
            .count();
    Write(result, ns / 1000000000 + 2208988800u);
    Write(result, (uint64_t(ns % 1000000000) << 32) / 1000000000);
    Write(result, Stamp(i != 0, now));
    Write(result, s.packets);
    Write(result, s.bytes);
  }
  for (size_t j = 0; j < peer_count_; ++j) {
    auto& peer = peers_[j];
    if (!peer.received) continue;
    ++result[0];
    result[3] += 6;
    const auto expected = peer.highest - peer.first + 1;
    const auto lost = expected - peer.received;
    const auto delta = lost - peer.lost;
    const auto interval = expected - peer.prior;
    const auto fraction = delta > 0 && interval > 0
                              ? std::min<int64_t>(255, (delta << 8) / interval)
                              : 0;
    Write(result, peer.id);
    Write(result, uint32_t(fraction << 24) |
                      (uint32_t(std::clamp<int64_t>(lost, -8388608, 8388607)) &
                       0xffffff));
    Write(result, peer.highest);
    Write(result, peer.jitter);
    Write(result, peer.last_sr);
    Write(result, peer.last_sr ? Ticks(now - peer.sr_time, 65536) : 0);
    if (i == last_) {
      peer.prior = expected;
      peer.lost = lost;
    }
  }
  const size_t words = (7 + cname_.size() + 3) / 4;
  Write(result, 0x81ca0000 | words);
  Write(result, s.id);
  result.push_back(1);
  result.push_back(cname_.size());
  result.insert(result.end(), cname_.begin(), cname_.end());
  result.push_back(0);
  while (result.size() % 4) result.push_back(0);
  if (finish) {
    Write(result, 0x81cb0001);
    Write(result, s.id);
  }
  return result;
}
}  // namespace q4t::service
