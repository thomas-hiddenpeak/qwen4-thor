#include "q4t/server/sip_service.h"

#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <string.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <charconv>
#include <condition_variable>
#include <cstdio>
#include <filesystem>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <thread>

#include "object_protocol.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/http_framing.h"
#include "q4t/server/http_response.h"
#include "q4t/server/live_worker.h"
#include "q4t/server/mcp_policy.h"
#include "q4t/server/native_crypto.h"
#include "q4t/server/server_options.h"
#include "sip_child.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using Clock = std::chrono::steady_clock;
struct Config {
  Config() = default;
  Config(Config&&) = default;
  ~Config() { CryptoWipe(&webhook); }
  std::string scope, ip, certs, subject, port, webhook;
  std::string media_local, media_peer;
  bool live = false, realtime = false;
};
bool Name(std::string_view text) {
  return !text.empty() && text.size() <= 128 &&
         text.find_first_not_of(
             "0123456789abcdefghijklmnopqrstuvwxyz"
             "ABCDEFGHIJKLMNOPQRSTUVWXYZ-_.") == text.npos;
}
bool MediaAddress(const std::string& ip, int* family) {
  in_addr v4{};
  in6_addr v6{};
  if (ip.find('\0') != ip.npos) return false;
  if (inet_pton(AF_INET, ip.c_str(), &v4) == 1) {
    const auto value = ntohl(v4.s_addr);
    *family = AF_INET;
    return value && value != INADDR_BROADCAST && !IN_MULTICAST(value);
  }
  *family = AF_INET6;
  return inet_pton(AF_INET6, ip.c_str(), &v6) == 1 &&
         !IN6_IS_ADDR_UNSPECIFIED(&v6) && !IN6_IS_ADDR_MULTICAST(&v6) &&
         !IN6_IS_ADDR_V4MAPPED(&v6);
}

bool Load(const std::string& file, std::string_view expected,
          std::vector<Config>* configs, std::string* observed = nullptr) {
  std::string raw;
  if (!ReadMcpPrivateConfig(file, &raw)) return false;
  const auto digest = Digest(raw);
  if (!expected.empty() && expected != digest) {
    CryptoWipe(&raw);
    return false;
  }
  if (observed) *observed = digest;
  Json j;
  const bool parsed =
      io::ParseJson(raw, &j, false, {12, 4000, 262144, true}).ok();
  CryptoWipe(&raw);
  if (!parsed || !j.IsObject() || j.object.size() != 1) return false;
  auto* list = j.GetArray("trunks");
  if (!list || list->array.empty() || list->array.size() > kMaxSipTrunks)
    return false;
  std::set<std::pair<std::string, int>> listeners;
  for (const auto& row : list->array) {
    Config c;
    c.scope = row.GetString("client_id");
    c.certs = row.GetString("certificate_dir");
    c.subject = row.GetString("peer_subject");
    c.ip = row.GetString("listen_ip");
    const auto port = row.GetInt("port", -1);
    auto* webhook = row.Find("webhook");
    const auto* media = row.Find("media");
    if (row.object.size() != 5u + bool(webhook) + bool(media) ||
        !Name(c.scope) || !Name(c.subject) || c.certs.empty() ||
        c.certs.front() != '/' || c.certs.size() > 4096 ||
        c.certs.find('\0') != c.certs.npos || c.ip.find('\0') != c.ip.npos ||
        port < 1 || port > 65535 || !listeners.emplace(c.ip, port).second)
      return false;
    in6_addr address{};
    if (inet_pton(AF_INET, c.ip.c_str(), &address) != 1 &&
        inet_pton(AF_INET6, c.ip.c_str(), &address) != 1)
      return false;
    c.media_local = c.ip;
    if (media) {
      if (!media->IsObject() || media->object.size() != 2) return false;
      c.media_local = media->GetString("local_ip");
      c.media_peer = media->GetString("peer_ip");
      int local_family, peer_family;
      if (!MediaAddress(c.media_local, &local_family) ||
          !MediaAddress(c.media_peer, &peer_family) ||
          local_family != peer_family)
        return false;
    }
    c.port = std::to_string(port);
    if (webhook) {
      if (!webhook->IsObject() || webhook->Has("scope")) return false;
      auto subscription = *webhook;
      if (const auto* events = webhook->Find("event_types")) {
        if (!events->IsArray() || events->array.empty() ||
            events->array.size() > 2)
          return false;
        for (const auto& type : events->array) {
          if (type.str == "live.transport.incoming" && !c.live)
            c.live = true;
          else if (type.str == "realtime.call.incoming" && !c.realtime)
            c.realtime = true;
          else
            return false;
        }
        std::erase_if(subscription.object,
                      [](const auto& p) { return p.first == "event_types"; });
      } else {
        c.live = true;
      }
      Set(&subscription, "scope", String(c.scope));
      c.webhook = OutputJson(subscription);
      if (c.webhook.size() > 32768) return false;
    }
    configs->push_back(std::move(c));
  }
  return true;
}
ObjectReply Unknown() {
  return Error(504, "sip_outcome_unknown",
               "Carrier receipt unavailable before the call deadline");
}
}  // namespace

int RunLiveTransportCheck(int argc, char** argv) {
  if ((argc != 3 && argc != 4) || !ValidLiveWebRtcAddress(argv[2])) return 2;
  std::vector<Config> configs;
  std::string digest;
  const bool ok = argc == 3 || Load(argv[3], {}, &configs, &digest);
  for (auto& config : configs) CryptoWipe(&config.webhook);
  if (!ok) return 1;
  // Both interpolated fields have fixed alphabets after native validation.
  std::printf("{\"profile\":\"q4t-live-transport-v1\","
              "\"webrtc_address\":\"%s\",\"sip_trunks_sha256\":\"%s\"}\n",
              argv[2], digest.c_str());
  return 0;
}

SipInvitation::~SipInvitation() { CryptoWipe(&offer); }

class SipService::Trunk : public std::enable_shared_from_this<Trunk> {
  struct ReferRequest {
    std::string id;
    int wire = -1;
    std::string failure;
  };
  struct Call {
    ~Call() { CryptoWipe(&offer); }
    std::string id, realtime_id, offer, peer;
    int requested = 0, final = 0, ack = 0, bye_status = 0;
    bool invalid_answer = false;
    bool submitted = false, conflict = false, done = false;
    bool reserved = false, media_pending = false, media_ready = false;
    bool abandoned = false, hanging_up = false, retired = false;
    std::atomic<bool> ended{false}, lost{false};
    std::shared_ptr<ReferRequest> refer;
  };

  class Invitation final : public SipInvitation {
   public:
    Invitation(std::shared_ptr<Trunk> trunk, std::shared_ptr<Call> call)
        : trunk_(std::move(trunk)), call_(std::move(call)) {}
    ~Invitation() override { trunk_->Release(*call_); }
    bool Lost() const override { return call_->lost.load(); }
    bool Ended() const override { return call_->ended.load(); }
    ObjectReply Answer(std::string_view sdp,
                       Clock::time_point deadline) override {
      return trunk_->Answer(*call_, sdp, deadline);
    }

   private:
    std::shared_ptr<Trunk> trunk_;
    std::shared_ptr<Call> call_;
  };

 public:
  Trunk(const Config& c, std::function<bool(std::string_view)> current_scope)
      : scope_(c.scope),
        media_local_(c.media_local),
        media_peer_(c.media_peer),
        current_scope_(std::move(current_scope)),
        live_(c.live),
        realtime_(c.realtime) {}

  ~Trunk() { Close(); }

  // Only the activation owner starts or retires children. Finish the reader
  // and invalidate the old calls before reusing either channel.
  bool Close() {
    reader_.request_stop();
    if (reader_.joinable()) reader_.join();
    if (signal_.Fd() >= 0) signal_.Send("STOP");
    const bool signal_closed = signal_.Stop();
    const bool publisher_closed = publisher_.Stop();
    return signal_closed && publisher_closed;
  }

  bool Start(Config* c, const std::filesystem::path& engine,
             const std::string& worker_sha256, std::stop_token stop,
             const std::shared_ptr<OptionalMemoryBudget>& memory) {
    if (stop.stop_requested() || !current_scope_(scope_) ||
        worker_sha256 == "none")
      return false;
    LiveWorkerReservation reservation;
    if (memory) {
      const auto bytes = kSipSignalingAddressSpace +
                         (c->webhook.empty() ? 0 : kSipWebhookAddressSpace);
      reservation = OptionalMemoryLease::ReserveWorkers(memory, bytes);
      if (!reservation) return false;
    }
    std::vector<std::string> args{"3",      c->ip,      c->port,
                                  c->certs, c->subject, scope_};
    if (!c->webhook.empty()) {
      if (!publisher_.Start(engine,
                            {"--sip-webhook-worker", std::to_string(getpid()),
                             std::to_string(kSipWebhookAddressSpace)},
                            -1, SipChild::Role::kListener, reservation) ||
          !publisher_.Send(c->webhook) ||
          !publisher_.Ready("READY " + scope_, stop))
        return false;
      args.push_back("4");
    }
    CryptoWipe(&c->webhook);
    auto program = engine.parent_path() / "q4t-live-sip";
    if (!worker_sha256.empty()) {
      program = engine;
      args.insert(args.begin(), {"--live-worker-exec", "q4t-live-sip",
                                 worker_sha256});
    }
    if (stop.stop_requested() ||
        !signal_.Start(program, std::move(args), publisher_.Fd(),
                       SipChild::Role::kListener, reservation))
      return false;
    publisher_.CloseChannel();
    if (!signal_.Ready("READY " + c->port, stop) || stop.stop_requested() ||
        !current_scope_(scope_))
      return false;
    draining_ = false;
    finished_ = false;
    reader_ = std::jthread([this](std::stop_token token) { Run(token); });
    return true;
  }

  bool Online() const { return online_ && !draining_; }
  bool Failed() {
    if (finished_) return true;
    // A publisher serves both event types over one private channel. On
    // process loss, drain existing dialogs before replacing the pair.
    if (!(live_ || realtime_) || !publisher_.Exited()) return false;
    const std::lock_guard lock(mutex_);
    draining_ = true;
    return calls_.empty();
  }
  void RecordLoss() { ++losses_; }
  void RecordRetry() { ++retries_; }
  uint64_t Losses() const { return losses_.load(); }
  uint64_t Retries() const { return retries_.load(); }
  uint64_t WebhookFailures() const { return webhook_failures_.load(); }
  uint64_t Delivered() const { return delivered_.load(); }
  uint64_t TransfersAnswered() const { return transfers_answered_.load(); }
  uint64_t TransfersFailed() const { return transfers_failed_.load(); }
  uint64_t TransfersUnknown() const { return transfers_unknown_.load(); }

  std::optional<ObjectReply> Reserve(std::string_view scope,
                                     std::string_view id,
                                     std::unique_ptr<SipInvitation>* out) {
    if (!online_ || scope != scope_) return {};
    // Allocate and fill a ticket before arming its release callback.
    std::unique_lock lock(mutex_);
    const auto it = FindCall(id);
    if (it == calls_.end()) return {};
    const auto call = it->second;
    if (call->reserved || call->requested || call->final)
      return Error(409, "sip_call_conflict",
                   "Call has a disposition in progress");
    int family;
    if (!MediaAddress(media_local_, &family))
      return Error(503, "sip_media_address_required",
                   "Configure an advertised unicast address for this trunk");
    call->reserved = true;
    if (!call->media_ready && !call->media_pending) {
      call->media_pending =
          signal_.Send("MEDIA m-" + call->id + " " + scope_ + " " + call->id);
    }
    updated_.wait_for(lock, std::chrono::seconds(2), [&] {
      return !call->media_pending || call->final || call->ended.load();
    });
    if (!call->media_ready || call->final || call->ended) {
      call->reserved = false;
      if (call->final || call->ended)
        return Error(409, "sip_call_conflict", "Call ended during negotiation");
      return Error(503, "sip_control_unavailable", "Carrier offer unavailable");
    }
    const auto& peer = media_peer_.empty() ? call->peer : media_peer_;
    int peer_family;
    if (!MediaAddress(peer, &peer_family) || family != peer_family) {
      call->reserved = false;
      return Error(503, "sip_media_address_required",
                   "Configure the trunk media address pair");
    }
    try {
      auto offer = call->offer, local = media_local_, remote = peer;
      auto ticket = std::make_unique<Invitation>(shared_from_this(), call);
      ticket->offer.swap(offer);
      ticket->local_address.swap(local);
      ticket->peer_address.swap(remote);
      *out = std::move(ticket);
    } catch (...) {
      call->reserved = false;
      throw;
    }
    return ObjectReply{};
  }

  std::optional<ObjectReply> Hangup(std::string_view scope, std::string_view id,
                                    Clock::time_point deadline) {
    if (!online_ || scope != scope_) return {};
    std::unique_lock lock(mutex_);
    const auto it = FindCall(id);
    if (it == calls_.end()) return {};
    const auto call = it->second;
    if (call->ack != 200 || call->hanging_up)
      return Error(409, "sip_call_conflict",
                   "Call is not available for hangup");
    if (!SendHangup(*call))
      return Error(503, "sip_control_unavailable", "Call control unavailable");
    if (!updated_.wait_until(lock, deadline, [&] {
          return call->bye_status || !call->hanging_up || call->retired;
        }))
      return Unknown();
    if (call->bye_status >= 200 && call->bye_status < 300) return ObjectReply{};
    if (call->bye_status >= 300)
      return Error(502, "sip_hangup_rejected",
                   "Carrier returned SIP " + std::to_string(call->bye_status));
    return Unknown();
  }

  std::optional<ObjectReply> Refer(std::string_view scope, std::string_view id,
                                   std::string_view target,
                                   Clock::time_point deadline) {
    if (!online_ || scope != scope_) return {};
    std::unique_lock lock(mutex_);
    const auto it = FindCall(id);
    if (it == calls_.end()) return {};
    const auto call = it->second;
    if (call->ack != 200 || call->hanging_up || call->ended || call->refer)
      return Error(409, "sip_call_conflict", "Call unavailable for transfer");
    auto op = std::make_shared<ReferRequest>();
    op->id = detail::NewRequestId("r-");
    if (!signal_.Send("REFER " + op->id + " " + scope_ + " " + call->id + "\n" +
                      std::string(target)))
      return Error(503, "sip_control_unavailable", "Call control unavailable");
    call->refer = op;
    // A late receipt releases its own operation, even after HTTP timed out.
    updated_.wait_until(lock, deadline, [&] {
      return op->wire >= 0 || !op->failure.empty() || call->retired;
    });
    if (op->failure == "conflict" || op->failure == "not_found")
      return Error(409, "sip_call_conflict", "Call unavailable for transfer");
    if (!op->failure.empty())
      return Error(503, "sip_control_unavailable", "Carrier unavailable");
    if (op->wire >= 300)
      return Error(502, "sip_refer_rejected",
                   "Carrier returned SIP " + std::to_string(op->wire));
    if (op->wire >= 200) return ObjectReply{};
    return Unknown();
  }

  std::optional<ObjectReply> Reject(std::string_view scope, std::string_view id,
                                    int status, Clock::time_point deadline) {
    if (!online_.load() || scope != scope_) return {};
    std::unique_lock lock(mutex_);
    auto it = FindCall(id);
    if (it == calls_.end()) return {};
    auto call = it->second;
    if (call->reserved || call->requested || call->final)
      return Error(409, "sip_call_conflict", "Call has a final disposition");
    call->done = call->conflict = call->submitted = false;
    call->requested = status;
    if (!signal_.Send("REJECT " + it->first + " " + scope_ + " " + it->first +
                      " " + std::to_string(status))) {
      call->requested = 0;  // No packet committed to the local channel.
      return Error(503, "sip_control_unavailable", "Call control unavailable");
    }
    if (!updated_.wait_until(lock, deadline, [&] { return call->done; }))
      return Unknown();
    if (call->conflict)
      return Error(409, "sip_call_conflict",
                   "Another disposition won the call");
    if (!call->submitted || call->ack != status) return Unknown();
    return ObjectReply{};
  }

 private:
  using Calls = std::map<std::string, std::shared_ptr<Call>, std::less<>>;
  Calls::iterator FindCall(std::string_view id) {
    auto it = calls_.find(id);
    if (id.starts_with("rtc_"))
      it = std::find_if(calls_.begin(), calls_.end(), [&](const auto& entry) {
        return entry.second->realtime_id == id;
      });
    return it;
  }

  bool SendHangup(Call& call) {
    call.hanging_up =
        signal_.Send("HANGUP h-" + call.id + " " + scope_ + " " + call.id);
    return call.hanging_up;
  }

  void Release(Call& call) {
    std::lock_guard lock(mutex_);
    call.reserved = false;
    if (call.requested != 200 || call.ended) return;
    call.abandoned = true;
    if (call.ack == 200 && !call.hanging_up) SendHangup(call);
  }

  ObjectReply Answer(Call& call, std::string_view sdp,
                     Clock::time_point deadline) {
    std::unique_lock lock(mutex_);
    if (!online_ || !current_scope_(scope_) || !call.reserved || call.final ||
        call.requested || call.ended)
      return Error(409, "sip_call_conflict", "Call is no longer available");
    std::string message =
        "ACCEPT " + call.id + " " + scope_ + " " + call.id + "\n";
    message.append(sdp);
    const bool sent = signal_.Send(message);
    CryptoWipe(&message);
    if (!sent)
      return Error(503, "sip_control_unavailable", "Call control unavailable");
    call.invalid_answer = false;
    call.requested = 200;
    call.done = false;
    call.conflict = false;
    if (!updated_.wait_until(lock, deadline, [&] { return call.done; }))
      return Unknown();
    if (call.invalid_answer)
      return Error(400, "sip_invalid_dialog",
                   "The incoming dialog cannot receive this answer");
    if (call.conflict)
      return Error(409, "sip_call_conflict",
                   "Another disposition won the call");
    if (!call.submitted || call.ack != 200 || call.ended) return Unknown();
    return {};
  }
  void Event(std::string_view packet) {
    const auto lf = packet.find('\n');
    auto head = packet.substr(0, lf);
    std::array<std::string_view, 4> word{};
    for (auto& part : word) {
      auto space = head.find(' ');
      part = head.substr(0, space);
      if (space == head.npos) break;
      head.remove_prefix(space + 1);
    }
    if ((word[0] == "MEDIA" || word[0] == "RESULT") &&
        word[1].starts_with("m-")) {
      const auto it = calls_.find(word[1].substr(2));
      if (it == calls_.end() || !it->second->media_pending) return;
      auto& call = *it->second;
      call.media_pending = false;
      if (word[0] == "MEDIA" && lf != packet.npos) {
        call.offer = packet.substr(lf + 1);
        call.peer = word[2];
        call.media_ready = true;
      }
      updated_.notify_all();
      return;
    }
    if (word[0] == "RESULT" && word[1].starts_with("h-")) {
      const auto it = calls_.find(word[1].substr(2));
      if (it != calls_.end() && word[2] != "submitted") {
        it->second->hanging_up = false;
        updated_.notify_all();
      }
      return;
    }
    if (word[0] == "RESULT" && word[1] == "hook") {
      if (word[2] != "submitted") ++webhook_failures_;
      return;
    }
    if (word[1].starts_with("r-") &&
        (word[0] == "RESULT" || word[0] == "REFER_RESPONSE")) {
      if (word[2] == "submitted") return;
      for (auto& [_, call] : calls_) {
        if (!call->refer || call->refer->id != word[1]) continue;
        if (word[0] == "RESULT") {
          call->refer->failure = word[2];
        } else {
          int code = 0;
          auto [end, ec] =
              std::from_chars(word[2].begin(), word[2].end(), code);
          call->refer->wire =
              ec == std::errc{} && end == word[2].end() ? code : 0;
        }
        call->refer.reset();
        updated_.notify_all();
        break;
      }
      return;
    }
    if (word[0] == "RESULT") {
      auto it = calls_.find(word[1]);
      if (it == calls_.end() || !it->second->requested) return;
      auto& call = *it->second;
      if (word[2] == "submitted")
        call.submitted = true;
      else {
        call.conflict = word[2] == "conflict" || word[2] == "not_found";
        if (call.requested == 200 && !call.final) {
          call.invalid_answer =
              word[2] == "invalid_answer" || word[2] == "invalid_dialog";
          call.requested = 0;
        }
        call.done = true;
        updated_.notify_all();
      }
      return;
    }
    if (word[1] != scope_) return;
    if (word[0] == "WEBHOOK") {
      if (word[3] == "delivered")
        ++delivered_;
      else
        ++webhook_failures_;
      return;
    }
    if (!word[2].starts_with("live_") || word[2].size() != 37) return;
    std::string id(word[2]);
    if (word[0] == "INCOMING") {
      if (lf == packet.npos || draining_ || calls_.size() >= 64 ||
          !current_scope_(scope_)) {
        signal_.Send("REJECT denied " + scope_ + " " + id + " 480");
        return;
      }
      auto call = std::make_shared<Call>();
      call->id = id;
      if (realtime_) call->realtime_id = detail::NewRequestId("rtc_");
      if (!calls_.emplace(id, call).second) return;
      const auto publish = "PUBLISH hook " + scope_ + " " + id;
      if (live_ && !signal_.Send(publish)) ++webhook_failures_;
      if (realtime_ && !signal_.Send(publish + " " + call->realtime_id))
        ++webhook_failures_;
      return;
    }
    if (word[0] == "TRANSFER") {
      int code = 0;
      auto [end, ec] = std::from_chars(word[3].begin(), word[3].end(), code);
      if (ec != std::errc{} || end != word[3].end() || code < 200)
        ++transfers_unknown_;
      else if (code < 300)
        ++transfers_answered_;
      else
        ++transfers_failed_;
      return;
    }
    auto it = calls_.find(id);
    if (it == calls_.end()) return;
    auto& call = *it->second;
    if (word[0] == "BYE_RESPONSE") {
      int code;
      auto [last, error] =
          std::from_chars(word[3].begin(), word[3].end(), code);
      if (error == std::errc{} && last == word[3].end()) call.bye_status = code;
      updated_.notify_all();
      return;
    }
    if (word[0] == "ENDING") {
      call.ended = true;
      return;
    }
    if (word[0] == "FINAL") {
      call.final = 1;
      CryptoWipe(&call.offer);
      updated_.notify_all();
    } else if (word[0] == "ENDED" || word[0] == "ACK" || word[0] == "LOST" ||
               word[0] == "FAILED") {
      if (word[0] == "ACK") {
        const auto [end, ec] = std::from_chars(
            word[3].data(), word[3].data() + word[3].size(), call.ack);
        if (ec != std::errc{} || end != word[3].data() + word[3].size())
          call.ack = 0;
      }
      if (word[0] == "ACK" && call.requested && !call.submitted)
        call.conflict = true;
      call.done = true;
      if (call.ack == 200 && word[0] == "ACK" && call.requested == 200) {
        if (call.abandoned && !call.hanging_up) SendHangup(call);
      } else {
        call.lost = word[0] == "LOST" || word[0] == "FAILED";
        call.retired = true;
        call.ended = true;
        calls_.erase(it);
      }
      updated_.notify_all();
    }
  }
  void Pump(std::stop_token stop) {
    std::array<char, 66560> buffer;
    auto next_retry = Clock::now();
    while (!stop.stop_requested()) {
      pollfd event{signal_.Fd(), POLLIN, 0};
      const int result = poll(&event, 1, 100);
      if (result < 0 && errno == EINTR) continue;
      if (result < 0) break;
      if (Clock::now() >= next_retry) {
        std::lock_guard lock(mutex_);
        for (const auto& [id, call] : calls_)
          if (call->abandoned && call->ack == 200 && !call->ended &&
              !call->hanging_up)
            SendHangup(*call);
        next_retry = Clock::now() + std::chrono::milliseconds(100);
      }
      if (!result) continue;
      const auto size = recv(signal_.Fd(), buffer.data(), buffer.size(),
                             MSG_TRUNC | MSG_DONTWAIT);
      if (size < 0 && (errno == EINTR || errno == EAGAIN)) continue;
      if (size <= 0 || size_t(size) > buffer.size()) break;
      std::lock_guard lock(mutex_);
      Event({buffer.data(), size_t(size)});
      explicit_bzero(buffer.data(), size);
    }
  }

  void Run(std::stop_token stop) {
    // A worker handshake alone is insufficient. In particular, EAGAIN from
    // creating this thread must never publish a ready trunk.
    online_ = true;
    try {
      Pump(stop);
    } catch (...) {
      // Allocation or identity generation failure belongs to this trunk.
      signal_.Send("STOP");
    }
    std::lock_guard lock(mutex_);
    online_ = false;
    for (const auto& [_, call] : calls_) {
      call->done = true;
      call->lost = true;
      call->ended = true;
      call->retired = true;
    }
    calls_.clear();
    updated_.notify_all();
    finished_ = true;
  }

  std::string scope_, media_local_, media_peer_;
  std::function<bool(std::string_view)> current_scope_;
  SipChild publisher_, signal_;
  std::mutex mutex_;
  std::condition_variable updated_;
  Calls calls_;
  std::atomic<bool> online_{false}, draining_{false}, finished_{false};
  std::atomic<uint64_t> losses_{0}, retries_{0};
  std::atomic<uint64_t> webhook_failures_{0}, delivered_{0};
  std::atomic<uint64_t> transfers_answered_{0}, transfers_failed_{0},
      transfers_unknown_{0};
  bool live_ = false, realtime_ = false;
  std::jthread reader_;
};

SipService::SipService() = default;
SipService::~SipService() { Stop(); }

void SipService::Stop() {
  owner_.request_stop();
  if (owner_.joinable()) owner_.join();
  std::vector<std::shared_ptr<Trunk>> trunks;
  {
    std::lock_guard lock(mutex_);
    trunks.swap(trunks_);
  }
}

void SipService::Start(const std::string& config,
                       std::function<bool(std::string_view)> current_scope,
                       const std::string& expected_sha256,
                       const std::string& worker_sha256,
                       std::shared_ptr<OptionalMemoryBudget> memory) {
  if (config.empty()) return;
  auto run = [this, config, expected_sha256, worker_sha256, memory,
              current_scope = std::move(current_scope)](std::stop_token stop) {
    using namespace std::chrono_literals;
    // Each entry has its own budget. Never replay a call, disposition or
    // webhook. Only an unchanged, still-authorized listener can be rearmed.
    struct Entry {
      std::shared_ptr<Trunk> trunk;
      Clock::time_point next{}, started{};
      size_t retries = 0;
      bool running = false;
    };
    constexpr std::array delays{1s, 4s};
    std::array<Entry, kMaxSipTrunks> entries;
    try {
      std::error_code ec;
      const auto engine = std::filesystem::read_symlink("/proc/self/exe", ec);
      std::vector<Config> configs;
      std::string digest;
      if (ec || !engine.is_absolute() ||
          !Load(config, expected_sha256, &configs, &digest)) {
        ++activation_failures_;
        return;
      }
      configured_ = configs.size();
      enum class Activation { kStarted, kTransient, kDisabled };
      const auto activate = [&](size_t i, Entry& entry) {
        const bool initial = entry.next == Clock::time_point{};
        auto* c = &configs[i];
        std::vector<Config> fresh;
        if (!initial) {
          ++entry.retries;
          if (!Load(config, digest, &fresh) || fresh.size() != configs.size())
            return Activation::kDisabled;
          c = &fresh[i];
        }
        if (worker_sha256 == "none" || !current_scope(c->scope))
          return Activation::kDisabled;
        if (!entry.trunk) {
          // Publish the registry entry before the first incoming event.
          // Only the running reader can set its ready flag.
          auto pending = std::make_shared<Trunk>(*c, current_scope);
          const std::lock_guard lock(mutex_);
          trunks_.push_back(pending);
          entry.trunk = std::move(pending);
        }
        if (!initial) entry.trunk->RecordRetry();
        return entry.trunk->Start(c, engine, worker_sha256, stop, memory)
                   ? Activation::kStarted
                   : Activation::kTransient;
      };
      while (!stop.stop_requested()) {
        for (size_t i = 0; i < configs.size() && !stop.stop_requested(); ++i) {
          auto& entry = entries[i];
          const auto now = Clock::now();
          if (entry.running) {
            if (!entry.trunk->Failed()) continue;
            entry.trunk->RecordLoss();
            if (now - entry.started >= 5min) entry.retries = 0;
          } else {
            if (now < entry.next) continue;
            auto result = Activation::kTransient;
            try {
              result = activate(i, entry);
            } catch (...) {
              // A failed reader allocation must not skip other trunks.
            }
            CryptoWipe(&configs[i].webhook);
            if (result == Activation::kStarted) {
              entry.started = Clock::now();
              entry.running = true;
              continue;
            }
            ++activation_failures_;
            if (result == Activation::kDisabled) {
              entry.next = Clock::time_point::max();
              continue;
            }
          }
          entry.running = false;
          const bool closed = !entry.trunk || entry.trunk->Close();
          entry.next = closed && entry.retries < delays.size()
                           ? Clock::now() + delays[entry.retries]
                           : Clock::time_point::max();
        }
        // Linux sends PDEATHSIG to the publisher on exit of its spawning
        // thread. Keep one owner for the whole lifetime, including backoff.
        if (!stop.stop_requested()) std::this_thread::sleep_for(100ms);
      }
    } catch (...) {
      ++activation_failures_;
    }
    for (auto& entry : entries)
      if (entry.trunk) entry.trunk->Close();
  };
  try {
    owner_ = std::jthread(std::move(run));
  } catch (...) {
    ++activation_failures_;
  }
}

std::string SipService::HealthJson() const {
  std::lock_guard lock(mutex_);
  int ready = 0;
  uint64_t failures = 0, delivered = 0, losses = 0, retries = 0;
  uint64_t answered = 0, failed = 0, unknown = 0;
  for (const auto& trunk : trunks_) {
    ready += trunk->Online();
    losses += trunk->Losses();
    retries += trunk->Retries();
    failures += trunk->WebhookFailures();
    delivered += trunk->Delivered();
    answered += trunk->TransfersAnswered();
    failed += trunk->TransfersFailed();
    unknown += trunk->TransfersUnknown();
  }
  return OutputJson(
      Object({{"configured", Number(configured_)},
              {"ready", Number(ready)},
              {"activation_failures", Number(activation_failures_)},
              {"worker_losses", Number(losses)},
              {"recovery_attempts", Number(retries)},
              {"webhooks_delivered", Number(delivered)},
              {"transfers_answered", Number(answered)},
              {"transfers_failed", Number(failed)},
              {"transfers_unknown", Number(unknown)},
              {"webhook_failures", Number(failures)}}));
}

ObjectReply SipService::Reserve(std::string_view scope, std::string_view id,
                                std::unique_ptr<SipInvitation>* invitation) {
  if (!invitation || *invitation)
    return Error(500, "sip_control_unavailable", "Missing media owner");
  std::vector<std::shared_ptr<Trunk>> trunks;
  {
    std::lock_guard lock(mutex_);
    trunks = trunks_;
  }
  for (const auto& trunk : trunks)
    if (auto reply = trunk->Reserve(scope, id, invitation)) return *reply;
  return Error(404, "not_found", "Call not found");
}

ObjectReply SipService::Hangup(std::string_view scope, std::string_view id,
                               Clock::time_point deadline) {
  std::vector<std::shared_ptr<Trunk>> trunks;
  {
    std::lock_guard lock(mutex_);
    trunks = trunks_;
  }
  for (const auto& trunk : trunks)
    if (auto reply = trunk->Hangup(scope, id, deadline)) return *reply;
  return Error(404, "not_found", "Call not found");
}

ObjectReply SipService::Refer(std::string_view scope, std::string_view id,
                              std::string_view target,
                              Clock::time_point deadline) {
  std::vector<std::shared_ptr<Trunk>> trunks;
  {
    std::lock_guard lock(mutex_);
    trunks = trunks_;
  }
  for (const auto& trunk : trunks)
    if (auto reply = trunk->Refer(scope, id, target, deadline)) return *reply;
  return Error(404, "not_found", "Call not found");
}

ObjectReply SipService::Reject(std::string_view scope, std::string_view id,
                               int status, Clock::time_point deadline) {
  std::vector<std::shared_ptr<Trunk>> trunks;
  {
    std::lock_guard lock(mutex_);
    trunks = trunks_;
  }
  for (const auto& trunk : trunks)
    if (auto reply = trunk->Reject(scope, id, status, deadline)) return *reply;
  return Error(404, "not_found", "Call not found");
}
}  // namespace q4t::server
