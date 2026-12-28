#pragma once

#include <chrono>
#include <condition_variable>
#include <memory>
#include <mutex>

#include "q4t/server/live_sideband.h"
#include "sip_child.h"
#include "sip_outbound_request.h"

namespace q4t::server {
class OutboundSipCall {
 public:
  using Clock = std::chrono::steady_clock;
  enum class Event {
    kPending,
    kRinging,
    kLocalOffer,
    kOffer,
    kRemoteAnswer,
    kAnswered,
    kEnded,
    kFailed
  };
  struct Update {
    std::string local, peer, sdp, code;
    ~Update();
  };
  OutboundSipCall();
  ~OutboundSipCall();
  ObjectReply Prepare(const OutboundSipRequest& request,
                      const std::string& pin,
                      const LiveWorkerReservation& reservation);
  bool Start();
  Event Read(Update* update);
  bool SendDescription(bool local_offer, std::string_view sdp);
  bool MediaReady();
  bool Hangup();
  ObjectReply Refer(std::string_view uri, Clock::time_point deadline);
  void Confirm();
  void Finish();
  void Progress(LiveSideband& active, const std::string& id,
                std::string_view type, std::string_view code = {});
  std::shared_ptr<LiveSideband> Journal() const { return journal_; }

 private:
  SipChild child_;
  std::string settings_;
  std::shared_ptr<LiveSideband> journal_;
  std::mutex mutex_;
  std::condition_variable changed_;
  bool confirmed_ = false, finished_ = false;
  enum class Transfer { kIdle, kPending, kAccepted, kFailed, kTimedOut };
  Transfer transfer_ = Transfer::kIdle;
};
}  // namespace q4t::server
