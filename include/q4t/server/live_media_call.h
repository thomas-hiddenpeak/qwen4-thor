// One owner maps a negotiated WebRTC carrier to the native Live session.
#pragma once

#include <chrono>

#include "q4t/server/live_media_policy.h"
#include "q4t/server/live_session.h"
#include "q4t/server/live_sideband.h"

namespace q4t::server {
inline constexpr auto kLiveMediaBackendDrain = std::chrono::seconds(45);
std::chrono::milliseconds MediaHangupTimeout(
    bool outbound_sip, std::chrono::milliseconds request_timeout);

class IMediaCall {
 public:
  using Clock = std::chrono::steady_clock;
  using Send = std::function<bool(char, std::string_view)>;
  virtual ~IMediaCall() = default;
  virtual ObjectReply Start(const io::Json& configuration) = 0;
  virtual bool Receive(char type, std::string_view payload) = 0;
  virtual void CloseDataChannel() = 0;
  virtual bool Tick(Clock::time_point now) = 0;
  virtual bool Finished() const = 0;
  virtual bool EndTransport() = 0;
  virtual bool Succeeded() const { return true; }
};

// Ordered, bounded SCTP messages shared by both application protocols. Losing
// the optional data channel leaves audio and the server-side observer usable.
class MediaDataChannel {
 public:
  explicit MediaDataChannel(bool expected) : expected_(expected) {}
  void Queue(std::string_view wire);
  bool Receive(char type, std::string_view payload,
               const std::function<bool(std::string_view)>& deliver);
  bool Flush(IMediaCall::Clock::time_point now, const IMediaCall::Send& send);
  bool Empty() const { return data_.empty(); }
  void Disconnect();

 private:
  bool expected_, opened_ = false, closed_ = false, close_pending_ = false;
  size_t queued_data_ = 0;
  std::deque<std::string> data_;
  IMediaCall::Clock::time_point waiting_data_{};
};

// One negotiated mono, 24 kHz PCM16 output track. A blocked carrier never
// causes a burst of old packets after it becomes writable again.
class MediaPcmPlayout {
 public:
  static constexpr size_t kMaxBytes = 4ULL << 20;
  bool Enqueue(std::string&& pcm);
  bool Flush(IMediaCall::Clock::time_point now, const IMediaCall::Send& send);
  bool Empty() const { return media_.empty(); }
  void Clear();

 private:
  size_t pcm_offset_ = 0, queued_pcm_ = 0;
  std::deque<std::string> media_;
  IMediaCall::Clock::time_point next_audio_{};
};

class LiveMediaCall final : public IMediaCall {
 public:
  LiveMediaCall(std::string id, uint64_t expires_at, bool expect_channel,
                LiveSessionCallbacks callbacks, LiveSessionLimits limits,
                Send send, std::shared_ptr<LiveSideband> sideband = {});
  LiveMediaCall(const LiveMediaCall&) = delete;
  LiveMediaCall& operator=(const LiveMediaCall&) = delete;
  ObjectReply Start(const io::Json& configuration) override;
  bool Receive(char type, std::string_view payload) override;
  void CloseDataChannel() override { channel_.Disconnect(); }
  bool Tick(Clock::time_point now) override;
  bool Finished() const override;
  bool EndTransport() override;

 private:
  bool Publish(std::string_view wire);
  bool transport_ended_ = false;
  LiveMediaPolicy frontend_;
  const Send send_;
  std::shared_ptr<LiveSideband> sideband_;
  MediaDataChannel channel_;
  const bool outbound_sip_;
  bool verified_ = false;
  bool failed_ = false;
  MediaPcmPlayout playout_;
  Clock::time_point blocked_since_{};
  // Destroy the backend while the channel, media queues and callbacks exist.
  LiveSession session_;
};
}  // namespace q4t::server
