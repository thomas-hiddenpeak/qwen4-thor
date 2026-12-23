#include "chat_server_internal.h"

#include <poll.h>

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <future>

#include "object_protocol.h"
#include "sip_outbound_call.h"
#include "q4t/server/sip_call_limits.h"
#include "realtime_media_call.h"
#include "translation_media_call.h"
#include "realtime_webrtc_request.h"
#include "q4t/server/realtime_chat_plan.h"
#include "q4t/server/live_media_call.h"
#include "q4t/server/native_crypto.h"
#include "q4t/server/live_media_process.h"
#include "q4t/server/live_worker.h"
#include "q4t/server/live_recording_store.h"
#include "q4t/server/live_responses_settings.h"
#include "q4t/server/realtime_shape.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;

struct ConnectionSlot {
  std::atomic<int>* counter = nullptr;
  ~ConnectionSlot() {
    if (counter) counter->fetch_sub(1);
  }
};

struct MediaOwner {
  MediaOwner(HttpBodyBudget& budget, const LiveWorkerReservation& workers)
      : memory(budget), process(workers) {}
  ConnectionSlot slot;
  ClientLease permit;
  HttpBodyLease memory;
  std::unique_ptr<SipInvitation> invitation;
  LiveMediaProcess process;
  std::shared_ptr<OutboundSipCall> outbound;
  std::string id, rtp_pin, failure_code;
  bool offered = false, media_ready = false, hangup_sent = false;
  Clock::time_point ring_deadline;
  std::optional<Clock::time_point> connected_at;
  std::shared_ptr<LiveSideband> sideband;
  std::unique_ptr<IMediaCall> call;
  ~MediaOwner() {
    if (outbound) outbound->Finish();
    if (sideband) sideband->Finish(false);
  }

  bool Signal(std::stop_token stop, const std::atomic<bool>& hangup,
              const std::function<ClientIdentity()>& current, bool* closing) {
    using Event = OutboundSipCall::Event;
    OutboundSipCall::Update update;
    const auto failed = [&](std::string_view code) {
      failure_code = code;
      return false;
    };
    // DNS lookup runs inside the dial worker. Enforce the ringing deadline
    // here as well so even an unresponsive resolver releases the media slot.
    if (!media_ready && Clock::now() >= ring_deadline) {
      outbound->Hangup();
      return failed("sip_call_timeout");
    }
    if (hangup && !hangup_sent) {
      if (!outbound->Hangup()) return failed("sip_connection_lost");
      hangup_sent = true;
    }
    const auto cancelled = [&] {
      return stop.stop_requested() || !current().Allowed();
    };
    const auto event = outbound->Read(&update);
    switch (event) {
      case Event::kRinging:
        outbound->Progress(*sideband, id, "ringing");
        return true;
      case Event::kLocalOffer: {
        std::string offer;
        const auto reply =
            process.OfferSip(update.local, cancelled, &offer, rtp_pin);
        const bool sent = reply.ok() && outbound->SendDescription(true, offer);
        CryptoWipe(&offer);
        return sent || failed("sip_media_negotiation_failed");
      }
      case Event::kRemoteAnswer:
      case Event::kOffer: {
        const bool remote_offer = event == Event::kOffer;
        std::string answer;
        const auto reply = process.CompleteSip(
            update.peer, update.sdp, remote_offer, cancelled, &answer);
        offered = reply.ok() &&
                  (remote_offer ? outbound->SendDescription(false, answer)
                                : outbound->MediaReady());
        CryptoWipe(&answer);
        if (!offered) {
          outbound->Hangup();
          return failed("sip_media_negotiation_failed");
        }
        return true;
      }
      case Event::kAnswered:
        if (!offered || !process.ActivateSip([&] {
              return stop.stop_requested() || !current().Allowed();
            }) ||
            !call->Receive('V', {}))
          return failed("sip_media_negotiation_failed");
        connected_at = Clock::now();
        media_ready = true;
        outbound->Confirm();
        outbound->Progress(*sideband, id, "answered");
        return true;
      case Event::kFailed:
        return failed(update.code);
      case Event::kEnded:
        if (!call->EndTransport() || (media_ready && !process.Drain(stop)))
          return failed("sip_hangup_failed");
        *closing = true;
        return true;
      case Event::kPending:
        return true;
    }
    return false;
  }

  bool Run(std::stop_token stop, const std::atomic<bool>& hangup,
           const std::function<ClientIdentity()>& current) {
    bool closing = false;
    media_ready = !outbound;
    ring_deadline = Clock::now() + kSipRingTimeout;
    if (outbound && !outbound->Start()) {
      failure_code = "sip_signaling_failed";
      return false;
    }
    while (!stop.stop_requested()) {
      const auto client = current();
      if (!client.Allowed()) return false;
      if (outbound && !closing && !Signal(stop, hangup, current, &closing))
        return false;
      if (!outbound && !closing &&
          (hangup.load() || (invitation && invitation->Ended()))) {
        if ((invitation && invitation->Lost()) || !call->EndTransport() || !process.Drain(stop))
          return false;
        closing = true;
      }
      for (int i = 0; media_ready && !closing && i < 16; ++i) {
        char type;
        std::string_view payload;
        const auto read = process.Receive(&type, &payload);
        if (read == LiveMediaProcess::Read::kPending) break;
        if (read == LiveMediaProcess::Read::kClosed) return false;
        if (type == 'D' && client.Scoped() &&
            payload.size() > client.Limits()->max_body_bytes) {
          call->CloseDataChannel();
          continue;
        }
        if (!call->Receive(type, payload)) return false;
      }
      if (!call->Tick(Clock::now())) return false;
      if (call->Finished()) {
        if (outbound && !closing) {
          if (!hangup_sent && !outbound->Hangup()) return false;
          hangup_sent = true;
        } else {
          const bool drained =
              (closing || process.Drain(stop)) && call->Succeeded();
          if (sideband) sideband->Finish(drained);
          return drained;
        }
      }
      pollfd event{process.Fd(), POLLIN, 0};
      // After BYE the media child has drained. Only the backend terminal and
      // sideband remain; a closed child socket would wake immediately.
      if (poll(&event, media_ready && !closing ? 1 : 0, 5) < 0 &&
          errno != EINTR)
        return false;
    }
    return false;
  }
};
}  // namespace

void ChatServer::HandleSipReject(int fd, std::string_view id,
                                     const std::string& body) {
  const auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Scoped() || !clients_.OwnsIdentity(http->Client())) {
    detail::SendError(fd, 404, "Call not found", {}, "not_found");
    return;
  }
  Json request;
  const bool realtime = id.starts_with("rtc_");
  if (!(realtime && body.empty()) &&
      !io::ParseJson(body, &request, true, {8, 32, 4096, true})) {
    detail::SendError(fd, 400, "Invalid SIP rejection JSON", {}, "invalid_request");
    return;
  }
  ChatPlanError error;
  const auto status = realtime
      ? ValidateRealtimeWireShape(request, RealtimeShape::kCallReject, &error, "body")
      : ValidateLiveWireShape(request, LiveShape::kSessionReject, &error);
  if (!status) {
    detail::SendError(fd, error.http_status, status.message(), {}, error.code, error.param);
    return;
  }
  const auto reply = sip_service_.Reject(http->Client().Id(), id,
      request.GetInt("status_code", 603), Clock::now() + 5s);
  if (!reply.ok()) {
    detail::SendError(fd, reply.http_status, reply.ClientMessage(), {}, reply.ClientCode());
    return;
  }
  detail::SendSimple(fd, 200, "OK", "", "application/json");
}

void ChatServer::HandleSipControl(int fd, std::string_view id,
                                  const std::string& body, bool transfer) {
  const auto* http = detail::HttpResponseContext::Current(fd);
  if (http && !transfer && clients_.OwnsIdentity(http->Client())) {
    Json empty;
    const bool valid = body.empty() ||
        (io::ParseJson(body, &empty, true, {8, 32, 4096, true}) &&
         empty.IsObject() && empty.object.empty());
    bool closing = false;
    bool outbound_sip = false;
    std::shared_future<bool> completion;
    {
      std::lock_guard lock(live_media_mu_);
      for (auto& slot : live_media_threads_) {
        if ((!slot.webrtc_call && slot.outbound.expired()) ||
            slot.finished.load() || slot.session != id ||
            slot.client != http->Client().Id())
          continue;
        if (valid) closing = slot.hangup.exchange(true);
        outbound_sip = !slot.webrtc_call;
        completion = slot.completion;
        break;
      }
    }
    if (completion.valid()) {
      if (!valid) {
        detail::SendError(fd, 400, "Hangup accepts no parameters", {}, "invalid_request");
        return;
      }
      if (closing) {
        detail::SendError(fd, 409, "Call is already closing", {}, "call_closing");
        return;
      }
      // Finalizing a voiced call can still be transcribing its last samples
      // and committing the recording after the carrier acknowledged BYE.
      const auto until = Clock::now() + MediaHangupTimeout(
          outbound_sip, std::chrono::milliseconds(request_deadline_ms_));
      while (completion.wait_until(std::min(until, Clock::now() + 100ms)) !=
             std::future_status::ready) {
        if (detail::ClientConnectionFailed(fd)) return;
        if (stop_requested_.load()) {
          detail::SendError(fd, 503, "Server is stopping", {}, "server_stopping");
          return;
        }
        if (Clock::now() >= until) {
          detail::SendError(fd, 504, "Call close timed out", {}, "call_close_timeout");
          return;
        }
      }
      if (!completion.get())
        detail::SendError(fd, 502, "Media drain was not confirmed", {}, "call_close_failed");
      else
        detail::SendSimple(fd, 200, "OK", "", "application/json");
      return;
    }
  }
  if (!http || !http->Client().Scoped() || !clients_.OwnsIdentity(http->Client())) {
    detail::SendError(fd, 404, "Call not found", {}, "not_found");
    return;
  }
  Json request;
  if ((!body.empty() || transfer) &&
      !io::ParseJson(body, &request, true, {8, 32, 65536, true})) {
    detail::SendError(fd, 400, "Invalid call control JSON", {}, "invalid_request");
    return;
  }
  if (transfer) {
    ChatPlanError error;
    const auto status = id.starts_with("rtc_")
        ? ValidateRealtimeWireShape(request, RealtimeShape::kCallRefer, &error, "body")
        : ValidateLiveWireShape(request, LiveShape::kSessionRefer, &error);
    if (!status) {
      detail::SendError(fd, error.http_status, status.message(), {}, error.code, error.param);
      return;
    }
  } else if (!body.empty() && (!request.IsObject() || !request.object.empty())) {
    detail::SendError(fd, 400, "Hangup accepts no parameters", {}, "invalid_request");
    return;
  }
  const auto deadline = Clock::now() + 5s;
  std::shared_ptr<OutboundSipCall> dial;
  if (transfer) {
    std::lock_guard lock(live_media_mu_);
    for (const auto& slot : live_media_threads_)
      if (slot.client == http->Client().Id() && slot.session == id &&
          !slot.finished.load()) {
        dial = slot.outbound.lock();
        break;
      }
  }
  const auto reply =
      dial       ? dial->Refer(request.GetString("target_uri"), deadline)
      : transfer ? sip_service_.Refer(http->Client().Id(), id,
                                      request.GetString("target_uri"), deadline)
                 : sip_service_.Hangup(http->Client().Id(), id, deadline);
  if (!reply.ok()) {
    detail::SendError(fd, reply.http_status, reply.ClientMessage(), {}, reply.ClientCode());
    return;
  }
  detail::SendSimple(fd, 200, "OK", "", "application/json");
}

void ChatServer::HandleLiveMediaCreate(int fd, std::string_view source,
                                       const std::string& body,
                                       std::atomic<int>*& admission,
                                       std::string_view sip_id,
                                       std::optional<std::string_view> offer_type,
                                       bool translation) {
  auto* http = detail::HttpResponseContext::Current(fd);
  if (!http || !http->Client().Allowed()) return;
  const auto client = http->Client();
  const bool sip = !sip_id.empty();
  const bool realtime = offer_type || sip_id.starts_with("rtc_");
  if (sip && (!client.Scoped() || !clients_.OwnsIdentity(client))) {
    detail::SendError(fd, 404, "Call not found", {}, "not_found");
    return;
  }
  const size_t message_bytes =
      client.Scoped() ? std::min<size_t>(kWebSocketMessageLimit,
                                         client.Limits()->max_body_bytes)
                      : kWebSocketMessageLimit;
  Json request;
  if (body.size() > message_bytes) {
    detail::SendError(fd, 413, "Live request exceeds its byte limit", {},
                      "client_body_limit_exceeded");
    return;
  }
  RealtimeWebRtcOffer offer;
  if (offer_type) {
    const auto reply = ParseRealtimeWebRtcOffer(*offer_type, body, &offer, translation);
    if (!reply.ok()) {
      detail::SendError(fd, reply.http_status, reply.ClientMessage(), {}, reply.ClientCode(),
                        reply.value.GetString("param"));
      return;
    }
    request = std::move(offer.session);
    if (const auto* grant = http->RealtimeStartup()) {
      if (!translation && offer.explicit_session &&
          grant->GetString("type") != request.GetString("type")) {
        detail::SendError(fd, 400, "Call and credential session types differ", {},
                          "realtime_session_type_invalid", "session.type");
        return;
      }
      request = offer.explicit_session ? MergeRealtimeStartup(*grant, request) : *grant;
    }
  } else if (!io::ParseJson(body, &request, true,
                     {.max_depth = 64,
                      .max_values = 65536,
                      .max_string_bytes = message_bytes,
                      .reject_duplicate_keys = true})) {
    detail::SendError(fd, 400, "Invalid Live request JSON", {},
                      "invalid_request");
    return;
  }
  ChatPlanError error;
  if (auto status = offer_type ? Status{} : realtime
          ? ValidateRealtimeWireShape(request, RealtimeShape::kCallAccept, &error,
                                      "body")
          : ValidateLiveWireShape(request,
          sip ? LiveShape::kSessionAccept :
          source.empty() ? LiveShape::kMediaCreate : LiveShape::kSessionFork,
          &error);
      !status) {
    detail::SendError(fd, error.http_status, status.message(), {}, error.code,
                      error.param);
    return;
  }
  const auto failed = [fd](const ObjectReply& reply) {
    detail::SendError(fd, reply.http_status, reply.ClientMessage(), {},
                      reply.ClientCode(), reply.value.GetString("param"));
  };
  const bool outbound = !sip && !offer_type && source.empty() &&
                        request.Find("transport")->GetString("type") == "sip";
  const bool telephone_call = sip || outbound;
  if (outbound && (!client.Scoped() || !clients_.OwnsIdentity(client))) {
    detail::SendError(fd, 403, "Outbound calling requires a scoped client", {},
                      "client_scope_required");
    return;
  }
  std::unique_ptr<SipInvitation> invitation;
  if (sip) {
    const auto reply = sip_service_.Reserve(client.Id(), sip_id, &invitation);
    if (!reply.ok()) { failed(reply); return; }
  }
  const bool transcription = offer_type && request.GetString("type") == "transcription";
  if (asr_model_dir_.empty() || (!transcription && tts_model_dir_.empty() &&
                                 tts_base_model_dir_.empty())) {
    detail::SendError(fd, 503, transcription ? "Native transcription requires ASR assets" : "Native Live requires ASR and speech assets", {},
                      "live_processor_unavailable");
    return;
  }
  if (RejectUnhealthy(fd) ||
      !CheckMemoryAdmission(fd, MemoryCheckpoint::kPrepare))
    return;
  // A dial can connect before its RTP worker launches. Reserve both before
  // the first side effect and keep the claim until the last confirmed exit.
  const auto worker_bytes = kLiveMediaAddressSpace +
                            (outbound ? kSipSignalingAddressSpace : 0);
  const auto workers =
      OptionalMemoryLease::ReserveWorkers(optional_memory_, worker_bytes);
  if (!workers) {
    detail::SendError(fd, 503, "Live worker memory unavailable", {},
                      "memory_pressure");
    return;
  }
  auto owner = std::make_shared<MediaOwner>(realtime_host_budget_, workers);
  const size_t host_bytes =
      (transcription ? kRealtimeSessionHostBytes :
       kRealtimeConversationHostBytes + kRealtimeConversationInputHostBytes) +
      (16ULL << 20) + (source.empty() ? 0 : 3 * kLiveForkStateBytes);
  if (!owner->memory.Acquire(host_bytes)) {
    detail::SendError(fd, 503, "Live host memory unavailable", {},
                      "memory_pressure");
    return;
  }
  owner->invitation = std::move(invitation);
  const auto id = sip ? std::string(sip_id) : detail::NewRequestId(realtime ? "rtc_" : "live_");
  const auto cancelled = [&] {
    return stop_requested_.load() || !clients_.OwnsIdentity(client) ||
           detail::ClientConnectionFailed(fd) ||
           (owner->invitation && owner->invitation->Ended());
  };
  std::shared_ptr<const Json> state;
  if (auto reply = LoadLiveFork(fd, client, source, &state); !reply.ok()) {
    failed(reply);
    return;
  }
  std::string answer;
  auto* telephone = owner->invitation.get();
  const auto negotiated =
      outbound ? ObjectReply{}
      : telephone
          ? owner->process.Negotiate(
                telephone->offer, telephone->local_address, cancelled, &answer,
                &telephone->peer_address, live_worker_pins_.rtp)
          : owner->process.Negotiate(
                offer_type ? offer.sdp
                           : request.Find("transport")->GetString("sdp"),
                live_webrtc_address_, cancelled, &answer, nullptr,
                live_worker_pins_.webrtc);
  struct WipeAnswer {
    std::string& value;
    ~WipeAnswer() { CryptoWipe(&value); }
  } wipe{answer};
  if (telephone) CryptoWipe(&telephone->offer);
  if (!negotiated.ok()) { failed(negotiated); return; }
  LiveSessionLimits limits;
  limits.message_bytes = message_bytes;
  limits.outbound_sip = outbound;
  limits.lifetime = outbound ? kSipConnectedLifetime + kSipRingTimeout : 3540s;
  limits.drain = kLiveMediaBackendDrain;
  const auto expires = std::chrono::duration_cast<std::chrono::seconds>(
                           (std::chrono::system_clock::now() + limits.lifetime)
                               .time_since_epoch())
                           .count();
  constexpr auto journal_budget =
      LiveSideband::kReplayBytes + LiveSideband::kCommandBytes + (8ULL << 20);
  if (client.Scoped() && !translation) {
    try {
      auto memory = std::make_unique<HttpBodyLease>(realtime_host_budget_);
      if (memory->Acquire(journal_budget + (realtime ? 2 * kWebSocketMessageLimit : 0)))
        owner->sideband = std::make_shared<LiveSideband>(std::move(memory));
    } catch (const std::bad_alloc&) {
      // Only attaching a sideband requires a replay owner.
    }
  }
  if (client.Scoped() && (realtime || outbound) && !translation &&
      !owner->sideband) {
    detail::SendError(fd, 503, "Call control memory unavailable", {}, "memory_pressure");
    return;
  }
  const auto output = [process = &owner->process](char type, auto data) {
    return process->Send(type, data);
  };
  const auto* startup = realtime ? &request : request.Find("session");
  const bool data_channel =
      !telephone_call && answer.find("\nm=application ") != answer.npos;
  if (translation) {
    owner->call = std::make_unique<TranslationMediaCall>(
        MakeRealtimeTranslationNative(client), asr_limits_.max_audio_seconds,
        message_bytes, output, data_channel);
  } else if (transcription) {
    owner->call = std::make_unique<RealtimeMediaCall>(
        PrepareRealtimeInput(client), asr_limits_.max_audio_seconds, message_bytes,
        output, owner->sideband, data_channel);
  } else if (realtime) {
    auto defaults = DefaultRealtimeChatSettings(PlanningConfig(fd),
                                                request.GetString("model"));
    Set(&defaults, "output_modalities", Array({String("audio")}));
    Set(&Field(defaults, "audio"), "input",
        Object({{"format", Object({{"type", String("audio/pcm")},
                                   {"rate", Number(24000)}})},
                {"transcription", Json()},
                {"turn_detection", Object({{"type", String("server_vad")}})}}));
    if (http->RealtimeStartup())
      defaults = RealtimeClientDefaults(fd, request.GetString("model"));
    owner->call = std::make_unique<RealtimeMediaCall>(
        std::move(defaults), MakeRealtimeCallbacks(client, http->RealtimeTemperature()), message_bytes,
        output, owner->sideband, sip ? RealtimeCarrier::kSip : data_channel ? RealtimeCarrier::kWebRtcData : RealtimeCarrier::kWebRtcAudio);
  } else {
    std::function<Clock::duration()> connected_elapsed;
    if (outbound) {
      // The media owner outlives the frontend. Both run on the same owner
      // thread.
      connected_elapsed = [media = owner.get()] {
        return media->connected_at ? Clock::now() - *media->connected_at
                                   : Clock::duration::zero();
      };
    }
    auto callbacks = MakeLiveCallbacks(
        client, id, message_bytes,
        telephone_call ? LiveTransport::kSip : LiveTransport::kWebRtc,
        owner->sideband, std::move(state), std::move(connected_elapsed));
    if (telephone_call) {
      callbacks.send_dtmf = [process = &owner->process](char key) {
        return process->Send('K', {&key, 1});
      };
    }
    owner->call = std::make_unique<LiveMediaCall>(
        id, expires, data_channel,
        std::move(callbacks), limits,
        output,
        owner->sideband);
  }
  if (const auto reply = owner->call->Start(startup ? *startup : Object());
      !reply.ok()) {
    failed(reply);
    return;
  }
  if (outbound) {
    OutboundSipRequest dial;
    auto status =
        ParseOutboundSipTransport(*request.Find("transport"), &dial, &error);
    if (!status) {
      detail::SendError(fd, error.http_status, status.message(), {}, error.code,
                        error.param);
      return;
    }
    owner->outbound = std::make_shared<OutboundSipCall>();
    owner->id = id;
    owner->rtp_pin = live_worker_pins_.rtp;
    if (const auto reply =
            owner->outbound->Prepare(dial, live_worker_pins_.sip, workers);
        !reply.ok()) {
      failed(reply);
      return;
    }
  }
  std::string result;
  if (!sip && !offer_type) {
    auto transport = Object({{"type", String(outbound ? "sip" : "webrtc")}});
    if (!outbound) Set(&transport, "sdp", String(std::move(answer)));
    result = OutputJson(Object({{"session", Object({{"id", String(id)}})},
                                {"transport", std::move(transport)}}));
  }
  std::promise<bool> published;
  decltype(live_media_threads_)::iterator reserved_slot;
  {
    std::lock_guard lock(live_media_mu_);
    const auto slot = std::ranges::find_if(
        live_media_threads_, [](auto& entry) { return entry.finished.load(); });
    if (stop_requested_.load() || slot == live_media_threads_.end() ||
        admission != &realtime_conns_ ||
        !http->TransferClientLease(owner->permit)) {
      detail::SendError(fd, 503, "Live media owner unavailable", {},
                        "live_media_unavailable");
      return;
    }
    reserved_slot = slot;
    owner->slot.counter = std::exchange(admission, nullptr);
    if (slot->worker.joinable()) slot->worker.join();
    if (slot->outbound_terminal) {
      // Keep only the compact transport events when a media slot is reused.
      if (ended_sip_calls_.size() == 64) ended_sip_calls_.pop_front();
      ended_sip_calls_.push_back({std::move(slot->client),
                                  std::move(slot->session),
                                  std::move(slot->outbound_terminal)});
    }
    slot->client = client.Id();
    slot->session = id;
    slot->webrtc_call = offer_type.has_value();
    slot->hangup.store(false);
    std::promise<bool> completion;
    slot->completion = completion.get_future().share();
    slot->attachable.store(!sip && !translation);
    slot->sideband = owner->sideband;
    slot->outbound = owner->outbound;
    slot->outbound_terminal = outbound ? owner->outbound->Journal() : nullptr;
    slot->finished.store(false);
    try {
      slot->worker = std::jthread([this, slot, owner,
                                   gate = published.get_future(),
                                   client, completion = std::move(completion)](std::stop_token stop) mutable {
        bool drained = false;
        try {
          if (gate.get())
            drained = owner->Run(stop, slot->hangup, [this, &client] {
              if (stop_requested_.load() || !clients_.OwnsIdentity(client))
                return ClientIdentity{};
              return clients_.RecoveryIdentity(client.Index());
            });
        } catch (...) {
          std::fputs("[live] media owner interrupted\n", stderr);
        }
        auto failure = std::move(owner->failure_code);
        auto failed_call = failure.empty() ? nullptr : std::move(owner->outbound);
        auto progress = failed_call ? std::move(owner->sideband) : nullptr;
        auto id = std::move(owner->id);
        // Subscribers can submit the next call immediately after a terminal
        // event. Release the worker and both admission slots before publishing.
        owner.reset();
        slot->finished.store(true);
        if (failed_call && progress) {
          try {
            failed_call->Progress(*progress, id, "failed", failure);
          } catch (...) {
            std::fputs("[live] carrier terminal event unavailable\n", stderr);
          }
          progress->Finish(true);
          failed_call->Finish();
        }
        completion.set_value(drained);
      });
    } catch (...) {
      slot->finished.store(true);
      throw;
    }
  }
  if (sip) {
    const auto reply = cancelled()
        ? object_detail::Error(409, "sip_call_conflict", "Call cancelled")
        : telephone->Answer(answer, Clock::now() + 5s);
    if (!reply.ok() || !owner->process.ActivateSip(cancelled) ||
        !owner->call->Receive('V', {})) {
      published.set_value(false);
      if (!reply.ok()) failed(reply);
      else detail::SendError(fd, 503, "Media activation failed", {}, "live_media_unavailable");
      return;
    }
    reserved_slot->attachable.store(true);
    published.set_value(true);
    detail::SendSimple(fd, 200, "OK", "", "application/json");
    return;
  }
  if (offer_type) {
    published.set_value(detail::SendSimple(
        fd, 201, "Created", answer, "application/sdp", {Clock::now() + 5s},
        {}, "/v1/realtime/calls/" + id));
    return;
  }
  // Once the gate opens the media thread has exclusive lifetime ownership.
  owner.reset();
  published.set_value(detail::SendSimple(
      fd, 201, "Created", result, "application/json", {Clock::now() + 5s}));
}

void ChatServer::JoinLiveMedia() {
  std::lock_guard lock(live_media_mu_);
  for (auto& entry : live_media_threads_) entry.worker.request_stop();
  for (auto& entry : live_media_threads_)
    if (entry.worker.joinable()) entry.worker.join();
}
}  // namespace q4t::server
