#include "sip_outbound_call.h"

#include <string.h>
#include <sys/socket.h>

#include <array>
#include <cerrno>
#include <filesystem>

#include "object_protocol.h"
#include "q4t/server/http_response.h"
#include "q4t/server/live_worker.h"
#include "q4t/server/native_crypto.h"
#include "q4t/server/sip_refer_target.h"
#include "q4t/service/public_address.h"

namespace q4t::server {
using namespace object_detail;
OutboundSipCall::OutboundSipCall()
    : journal_(std::make_shared<LiveSideband>(nullptr, true)) {}
OutboundSipCall::Update::~Update() { CryptoWipe(&sdp); }
OutboundSipCall::~OutboundSipCall() {
  Finish();
  CryptoWipe(&settings_);
}
ObjectReply OutboundSipCall::Prepare(const OutboundSipRequest& r,
                                     const std::string& pin,
                                     const LiveWorkerReservation& reservation) {
  std::error_code ec;
  const auto engine = std::filesystem::read_symlink("/proc/self/exe", ec);
  auto program = engine.parent_path() / "q4t-live-sip";
  std::vector<std::string> args{"--dial", "3"};
  if (!pin.empty()) {
    if (!ValidWorkerDigest(pin))
      return Error(503, "sip_worker_unavailable",
                   "Outbound SIP worker unavailable");
    args.insert(args.begin(), {"--live-worker-exec", "q4t-live-sip", pin});
    program = engine;
  }
  if (ec ||
      !child_.Start(program, std::move(args), -1, SipChild::Role::kOutbound,
                    reservation) ||
      !child_.Ready("DIAL/2"))
    return Error(503, "sip_worker_unavailable",
                 "Outbound SIP worker unavailable");
  settings_.reserve(8192);
  settings_ = "D" + r.host + "\n" + std::to_string(r.port);
  for (auto value : {r.destination, r.caller_number, r.username, r.password}) {
    settings_ += '\n';
    settings_ += value;
  }
  return {};
}
bool OutboundSipCall::Start() {
  const bool started = !settings_.empty() && child_.Send(settings_);
  CryptoWipe(&settings_);
  return started;
}
OutboundSipCall::Event OutboundSipCall::Read(Update* update) {
  std::array<char, 65536> bytes;
  auto n =
      recv(child_.Fd(), bytes.data(), bytes.size(), MSG_TRUNC | MSG_DONTWAIT);
  if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK))
    return Event::kPending;
  update->code = "sip_connection_lost";
  if (n <= 0 || n > static_cast<ssize_t>(bytes.size())) return Event::kFailed;
  std::string_view input(bytes.data() + 1, n - 1);
  using service::ingress::Address;
  if (bytes[0] == 'L') {
    update->local.assign(input);
    if (!input.contains('\0') &&
        Address::Parse(update->local).family != AF_UNSPEC)
      return Event::kLocalOffer;
    return Event::kFailed;
  }
  if (bytes[0] == 'O' || bytes[0] == 'N') {
    const bool remote_offer = bytes[0] == 'O';
    auto next = input.find('\n');
    if (next != input.npos) {
      update->local.assign(input.substr(0, next));
      input.remove_prefix(next + 1);
      next = input.find('\n');
      if (next != input.npos) {
        update->peer.assign(input.substr(0, next));
        update->sdp.assign(input.substr(next + 1));
      }
    }
    explicit_bzero(bytes.data(), n);
    if (!update->sdp.empty() && !update->sdp.contains('\0') &&
        Address::Parse(update->local).family != AF_UNSPEC &&
        service::PublicNetworkAddress(Address::Parse(update->peer)))
      return remote_offer ? Event::kOffer : Event::kRemoteAnswer;
    update->code = "sip_media_negotiation_failed";
    return Event::kFailed;
  }
  if (bytes[0] == 'T' && (input == "0" || input == "1")) {
    std::lock_guard lock(mutex_);
    if (transfer_ == Transfer::kPending)
      transfer_ = input == "1" ? Transfer::kAccepted : Transfer::kFailed;
    else if (transfer_ == Transfer::kTimedOut)
      transfer_ = Transfer::kIdle;
    changed_.notify_all();
    return Event::kPending;
  }
  if (bytes[0] == 'F') {
    for (auto code : {"sip_provider_unreachable", "sip_signaling_failed",
                      "sip_call_rejected", "sip_authentication_failed",
                      "sip_busy", "sip_call_timeout",
                      "sip_destination_unavailable", "sip_invalid_response",
                      "sip_hangup_failed", "sip_media_negotiation_failed"}) {
      if (input == code) {
        update->code = code;
        break;
      }
    }
    return Event::kFailed;
  }
  if (input.empty() && bytes[0] == 'R') return Event::kRinging;
  if (input.empty() && bytes[0] == 'V') return Event::kAnswered;
  if (input.empty() && bytes[0] == 'B') return Event::kEnded;
  return Event::kFailed;
}
bool OutboundSipCall::SendDescription(bool local_offer, std::string_view sdp) {
  std::string answer(1, local_offer ? 'P' : 'A');
  answer.reserve(1 + sdp.size());
  answer += sdp;
  const bool accepted = child_.Send(answer);
  CryptoWipe(&answer);
  return accepted;
}
bool OutboundSipCall::MediaReady() { return child_.Send("C"); }
bool OutboundSipCall::Hangup() { return child_.Send("H"); }
void OutboundSipCall::Confirm() {
  std::lock_guard lock(mutex_);
  confirmed_ = true;
}
ObjectReply OutboundSipCall::Refer(std::string_view uri,
                                   Clock::time_point deadline) {
  if (!ValidReferTarget(uri))
    return Error(400, "invalid_request", "Invalid transfer URI");
  std::unique_lock lock(mutex_);
  if (!confirmed_ || finished_ || transfer_ != Transfer::kIdle)
    return Error(409, "sip_call_conflict",
                 "Call is not available for transfer");
  transfer_ = Transfer::kPending;
  if (!child_.Send("T" + std::string(uri))) {
    transfer_ = Transfer::kIdle;
    return Error(502, "sip_connection_lost", "Carrier connection unavailable");
  }
  if (!changed_.wait_until(lock, deadline, [&] {
        return finished_ || transfer_ != Transfer::kPending;
      })) {
    transfer_ = Transfer::kTimedOut;
    return Error(504, "sip_outcome_unknown",
                 "Carrier transfer outcome is pending");
  }
  const bool accepted = transfer_ == Transfer::kAccepted;
  transfer_ = Transfer::kIdle;
  return accepted
             ? ObjectReply{}
             : Error(502, "sip_transfer_failed", "Carrier transfer failed");
}
void OutboundSipCall::Finish() {
  std::lock_guard lock(mutex_);
  if (finished_) return;
  finished_ = true;
  journal_->Finish(true);
  changed_.notify_all();
}
void OutboundSipCall::Progress(LiveSideband& active, const std::string& id,
                               std::string_view type, std::string_view code) {
  auto event = Object({{"type", String("transport." + std::string(type))},
                       {"event_id", String(detail::NewRequestId("event_"))},
                       {"session_id", String(id)}});
  if (!code.empty())
    Set(&event, "error",
        Object({{"type", String("call_error")},
                {"code", String(std::string(code))},
                {"message", String("Carrier call failed")}}));
  const auto wire = OutputJson(event);
  const auto now = Clock::now();
  active.Publish(wire, now);
  journal_->Publish(wire, now);
}
}  // namespace q4t::server
