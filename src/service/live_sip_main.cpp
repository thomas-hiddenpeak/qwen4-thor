// One incoming TLS trunk per process and client scope. The private owner
// socket is inherited, never a listener. SIP addressing is caller metadata.
#include "live_sip_transport.h"
#include "live_sip_invite.h"
#include "live_sip_dial.h"
#include "live_worker_limits.h"
#include "q4t/server/sip_refer_target.h"

#include <arpa/inet.h>
#include <cstring>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cstddef>
#include <cstdlib>
#include <deque>
#include <cstdio>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <string_view>

namespace {
using q4t::service::SipListener;
using q4t::service::SipMessage;
using Clock = std::chrono::steady_clock;
constexpr size_t kMaxCalls = 64;
constexpr auto kAnswerTime = std::chrono::seconds(30);
constexpr auto kAckTime = std::chrono::seconds(33);

int Decimal(std::string_view value) {
  int result = -1;
  const auto [end, error] =
      std::from_chars(value.data(), value.data() + value.size(), result);
  return error == std::errc{} && end == value.data() + value.size() ? result
                                                                    : -1;
}

bool Token(std::string_view value) {
  return !value.empty() && value.size() <= 128 &&
         value.find_first_not_of(
             "abcdefghijklmnopqrstuvwxyz"
             "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
             "0123456789-_.") == value.npos;
}

std::string SessionId() {
  std::array<unsigned char, 16> random{};
  if (getrandom(random.data(), random.size(), 0) != ssize_t(random.size()))
    return {};
  std::string id = "live_";
  constexpr char hex[] = "0123456789abcdef";
  for (auto byte : random) {
    id += hex[byte >> 4];
    id += hex[byte & 15];
  }
  return id;
}

// Inbound signaling may write only on accepted connections.
bool DisableConnect() {
  sock_filter rules[] = {
      BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, nr)),
      BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_connect, 0, 1),
      BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EACCES),
      BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)};
  sock_fprog program{4, rules};
  return prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0 &&
         syscall(SYS_seccomp, SECCOMP_SET_MODE_FILTER,
                 SECCOMP_FILTER_FLAG_TSYNC, &program) == 0;
}

bool LocalPackets(int fd) {
  int type = 0, family = 0;
  socklen_t length = sizeof(int);
  return fd >= 0 && !getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &length) &&
         type == SOCK_SEQPACKET &&
         !getsockopt(fd, SOL_SOCKET, SO_DOMAIN, &family, &length) &&
         family == AF_UNIX;
}

struct Call {
  std::string id, tag;
  uint64_t carrier = 0;
  SipMessage invite;
  Clock::time_point deadline;
  std::string offer, webhook, response;
  bool delivered = false;
  int final_status = 0;
  std::string realtime_id;
  bool realtime_delivered = false;
  bool established = false, remote_bye = false;
  std::string target, routes;
  uint32_t remote_cseq = 0, local_cseq = 0;
  std::string bye, refer, operation;
  uint32_t subscription = 0, refer_seq = 0;
  bool had_refer = false, require_event_id = false;
  Clock::time_point notify_deadline, refer_deadline, resend;
  std::chrono::milliseconds interval{500};
  ~Call() {
    explicit_bzero(offer.data(), offer.size());
    explicit_bzero(response.data(), response.size());
  }
};
}  // namespace

class SipTrunk final : private SipListener::Owner {
 public:
  SipTrunk(int fd, std::string scope, int webhook_fd)
      : fd_(fd), scope_(std::move(scope)), webhook_fd_(webhook_fd) {}

  bool Run(const std::string& ip, int port, const std::string& directory,
           const std::string& peer) {
    const int bound = listener_.Start(ip, port, directory, peer);
    if (bound <= 0 || !DisableConnect()) return false;
    local_ =
        (ip.contains(':') ? "[" + ip + "]" : ip) + ":" + std::to_string(bound);
    Notify("READY " + std::to_string(bound));
    while (running_) {
      pollfd control{fd_, POLLIN, 0}, webhook{webhook_fd_, POLLIN, 0};
      if (!outbox_.empty()) control.events |= POLLOUT;
      if (!listener_.Step(*this, control, webhook)) return false;
      if (control.revents & POLLOUT) Drain();
      if (control.revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) Command();
      if (webhook_fd_ >= 0 && webhook.revents) WebhookReceipt();
      Expire();
    }
    for (const auto& [_, call] : calls_)
      if (!call.final_status)
        listener_.Send(call.carrier, call.invite.Reply(503, call.tag));
    listener_.Flush();
    return orderly_;
  }

 private:
  void DisableWebhook() {
    if (webhook_fd_ >= 0) close(webhook_fd_);
    webhook_fd_ = -1;
    for (const auto& id : publishing_)
      Notify("WEBHOOK " + scope_ + " " + id + " unknown");
    publishing_.clear();
  }

  std::string Publish(Call& call, std::string_view realtime_id) {
    if (!realtime_id.empty()) {
      if (realtime_id.size() != 36 || !realtime_id.starts_with("rtc_") ||
          realtime_id.substr(4).find_first_not_of("0123456789abcdef") !=
              realtime_id.npos)
        return "invalid_id";
      if (!call.realtime_id.empty() && call.realtime_id != realtime_id)
        return "conflict";
      call.realtime_id = realtime_id;
    }
    const bool realtime = !realtime_id.empty();
    const auto& id = realtime ? call.realtime_id : call.id;
    if (realtime ? call.realtime_delivered : call.delivered) return "delivered";
    if (publishing_.contains(id)) return "in_flight";
    if (webhook_fd_ < 0) return "unavailable";
    if (publishing_.size() >= kMaxCalls * 2) return "busy";
    const std::string packet =
        "EVENT " + scope_ + " " + id + " " + call.webhook;
    ssize_t n;
    do {
      n = send(webhook_fd_, packet.data(), packet.size(),
               MSG_NOSIGNAL | MSG_DONTWAIT);
    } while (n < 0 && errno == EINTR);
    if (n < 0 && (errno == EAGAIN || errno == ENOBUFS)) return "busy";
    if (n != static_cast<ssize_t>(packet.size())) {
      DisableWebhook();
      return "unavailable";
    }
    publishing_.insert(id);
    return "submitted";
  }

  void WebhookReceipt() {
    std::array<char, 256> bytes;
    auto n =
        recv(webhook_fd_, bytes.data(), bytes.size(), MSG_DONTWAIT | MSG_TRUNC);
    if (n < 0 && (errno == EAGAIN || errno == EINTR)) return;
    const std::string prefix = "WEBHOOK " + scope_ + " ";
    if (n <= 0 || size_t(n) > bytes.size() ||
        !std::string_view(bytes.data(), n).starts_with(prefix)) {
      DisableWebhook();
      return;
    }
    std::string packet(bytes.data(), n);
    const auto end = packet.find(' ', prefix.size());
    const auto id = packet.substr(prefix.size(), end - prefix.size());
    if (end == packet.npos || !publishing_.contains(id)) {
      DisableWebhook();
      return;
    }
    const auto state = std::string_view(packet).substr(end + 1);
    const bool delivered = state.starts_with("delivered ") &&
                           state.size() == 13 &&
                           Decimal(state.substr(10)) / 100 == 2;
    const bool rejected =
        state.starts_with("rejected ") && state.size() == 12 &&
        Decimal(state.substr(9)) >= 300 && Decimal(state.substr(9)) <= 599;
    if (!delivered && !rejected && state != "unknown" &&
        state != "unavailable" && state != "invalid") {
      DisableWebhook();
      return;
    }
    publishing_.erase(id);
    if (delivered) {
      for (auto& entry : calls_) {
        if (entry.second.id == id) entry.second.delivered = true;
        if (entry.second.realtime_id == id)
          entry.second.realtime_delivered = true;
      }
    }
    Notify(packet);
  }

  // Keep room for the final dispositions of already admitted calls even if
  // the owner is busy delivering incoming events. The listener never waits
  // on a local socket write.
  static constexpr size_t kQueueBytes = 512 * 1024;
  static constexpr size_t kQueuePackets = 512;
  bool SendPacket(const std::string& packet) {
    ssize_t sent;
    do {
      sent =
          send(fd_, packet.data(), packet.size(), MSG_NOSIGNAL | MSG_DONTWAIT);
    } while (sent < 0 && errno == EINTR);
    if (sent == static_cast<ssize_t>(packet.size())) return true;
    if (sent >= 0 || errno != EAGAIN) running_ = false;
    return false;
  }

  bool Notify(std::string packet) {
    if (outbox_.empty() && SendPacket(packet)) return true;
    if (!running_ || packet.size() > kQueueBytes - queued_bytes_ ||
        outbox_.size() >= kQueuePackets) {
      running_ = false;
      return false;
    }
    queued_bytes_ += packet.size();
    outbox_.push_back(std::move(packet));
    return running_;
  }

  void Drain() {
    while (!outbox_.empty() && SendPacket(outbox_.front())) {
      queued_bytes_ -= outbox_.front().size();
      outbox_.pop_front();
    }
  }

  using Calls = std::map<std::string, Call, std::less<>>;
  bool Active(uint64_t id) const override {
    return std::ranges::any_of(
        calls_, [id](const auto& item) { return item.second.carrier == id; });
  }
  void ByeWritten(const std::string& id) override {
    const auto it = calls_.find(id);
    if (it != calls_.end() && it->second.remote_bye) End(it, true);
  }
  void Closed(uint64_t id) override {
    for (auto it = calls_.begin(); it != calls_.end();) {
      auto current = it++;
      if (current->second.carrier == id) End(current, false);
    }
  }
  void End(Calls::iterator it, bool ended) {
    auto& call = it->second;
    if (!call.refer.empty()) Notify("REFER_RESPONSE " + call.operation + " 0");
    if (call.subscription) Notify("TRANSFER " + scope_ + " " + call.id + " 0");
    Notify(std::string(ended ? "ENDED " : "LOST ") + scope_ + " " + call.id);
    calls_.erase(it);
  }

  void Invite(uint64_t carrier, SipMessage sip) {
    auto reject = [&](int status) {
      listener_.Send(carrier, sip.Reply(status, SessionId()));
    };
    if (sip.from_tag.empty()) return reject(400);
    if (calls_.size() >= kMaxCalls || queued_bytes_ >= kQueueBytes / 2 ||
        outbox_.size() >= kQueuePackets / 2)
      return reject(503);
    auto offer = q4t::service::SipInviteOffer(sip);
    if (!offer) return reject(415);
    const auto id = SessionId(), tag = SessionId();
    if (id.empty() || tag.empty() || calls_.contains(id)) return reject(500);
    auto response = sip.Reply(180, tag, local_);
    if (!listener_.Send(carrier, response)) return;
    Call& call = calls_[id];
    call.id = id;
    call.tag = tag;
    call.carrier = carrier;
    call.remote_cseq = sip.cseq;
    call.response = std::move(response);
    call.offer = std::move(*offer);
    call.deadline = Clock::now() + kAnswerTime;
    if (webhook_fd_ >= 0) {
      auto now = std::chrono::system_clock::now().time_since_epoch();
      call.webhook =
          std::to_string(
              std::chrono::duration_cast<std::chrono::seconds>(now).count()) +
          "\n" + sip.headers;
    }
    Notify("INCOMING " + scope_ + " " + id + "\n" + sip.headers);
    sip.headers.clear();
    sip.body = {};
    call.invite = std::move(sip);
  }

  bool Final(Call& call, int status, std::string_view answer = {}) {
    call.deadline = Clock::now() + kAckTime;
    call.response = call.invite.Reply(status, call.tag, local_, answer);
    if (!listener_.Send(call.carrier, call.response)) {
      call.final_status = -1;
      Notify("FAILED " + scope_ + " " + call.id);
      return false;
    }
    call.final_status = status;
    call.resend = Clock::now() + call.interval;
    Notify("FINAL " + scope_ + " " + call.id + " " + std::to_string(status));
    return true;
  }

  std::string Accept(Call& call, std::string_view answer) {
    if (call.final_status) return "conflict";
    if (call.offer.empty() || answer.size() > 65534 ||
        !answer.starts_with("v=0\r\n") || !answer.ends_with("\r\n") ||
        answer.contains('\0'))
      return "invalid_answer";
    if (!call.invite.Route(false, &call.target, &call.routes))
      return "invalid_dialog";
    return Final(call, 200, answer) ? "submitted" : "failed";
  }

  // Contact and route sets determine only message contents. The socket is
  // always the one on which the authenticated INVITE arrived.
  bool Request(Call& call, std::string_view method, std::string& branch,
               const std::string& extra = {}) {
    auto nonce = SessionId();
    if (nonce.empty() || call.local_cseq == 0x7fffffff) return false;
    auto token = "z9hG4bK" + nonce;
    const auto& invite = call.invite;
    std::string wire =
        std::string(method) + " " + call.target +
        " SIP/2.0\r\nVia: SIP/2.0/TLS " + local_ + ";branch=" + token +
        "\r\nMax-Forwards: 70\r\nFrom: " + invite.to + ";tag=" + call.tag +
        "\r\nTo: " + invite.from + "\r\nCall-ID: " + invite.call_id +
        "\r\nCSeq: " + std::to_string(++call.local_cseq) + " " +
        std::string(method) + "\r\n" + call.routes + extra +
        "Content-Length: 0\r\n\r\n";
    if (!listener_.Send(call.carrier, std::move(wire))) return false;
    branch = std::move(token);
    return true;
  }
  bool BeginHangup(Call& call) {
    if (!Request(call, "BYE", call.bye)) return false;
    call.deadline = Clock::now() + kAckTime;
    Notify("ENDING " + scope_ + " " + call.id);
    return true;
  }
  std::string BeginRefer(Call& call, std::string_view op,
                         std::string_view target) {
    if (!q4t::server::ValidReferTarget(target)) return "invalid_target";
    if (!call.refer.empty() || call.subscription) return "conflict";
    if (!Request(call, "REFER", call.refer,
                 "Refer-To: <" + std::string(target) +
                     ">\r\nContact: <sips:q4t@" + local_ + ">\r\n"))
      return "failed";
    call.operation = op;
    call.refer_seq = call.subscription = call.local_cseq;
    call.require_event_id = call.had_refer;
    call.had_refer = true;
    call.refer_deadline = call.notify_deadline = Clock::now() + kAckTime;
    return "submitted";
  }
  void Response(Calls::iterator it, const SipMessage& sip) {
    auto& call = it->second;
    if (sip.status < 200 || !call.established || sip.from_tag != call.tag ||
        sip.to_tag != call.invite.from_tag)
      return;
    if (sip.method == "BYE" && sip.branch == call.bye &&
        sip.cseq == call.local_cseq) {
      Notify("BYE_RESPONSE " + scope_ + " " + call.id + " " +
             std::to_string(sip.status));
      End(it, true);
    } else if (sip.method == "REFER" && sip.branch == call.refer &&
               sip.cseq == call.refer_seq) {
      Notify("REFER_RESPONSE " + call.operation + " " +
             std::to_string(sip.status));
      call.refer.clear();
      if (sip.status >= 300) call.subscription = 0;
    }
  }
  int TransferNotify(Call& dialog, const SipMessage& sip) {
    if (sip.event != "refer") return 489;
    if (!dialog.subscription ||
        (sip.event_id.empty()
             ? dialog.require_event_id
             : std::to_string(dialog.subscription) != sip.event_id))
      return 481;
    const bool terminal = sip.state == "terminated";
    if (!terminal && sip.state != "active" && sip.state != "pending")
      return 400;
    if (sip.content_type != "message/sipfrag") return 415;
    if (sip.body.size() > 8192) return 413;
    const auto fragment = sip.body;
    const auto line =
        std::string_view(fragment).substr(0, fragment.find("\r\n"));
    if (!line.starts_with("SIP/2.0 ") || line.size() < 12 || line[11] != ' ' ||
        std::ranges::any_of(line.substr(12), [](unsigned char c) {
          return (c < 32 && c != '\t') || c == 127;
        }))
      return 400;
    const int code = Decimal(line.substr(8, 3));
    if (code < 100 || code > 699) return 400;
    if (terminal) {
      Notify("TRANSFER " + scope_ + " " + dialog.id + " " +
             std::to_string(code));
      dialog.subscription = 0;
    } else {
      const int expires = !sip.expires.empty() ? Decimal(sip.expires) : 60;
      if (expires < 0) return 400;
      dialog.notify_deadline =
          Clock::now() + std::chrono::seconds(std::min(expires, 3600));
    }
    return 200;
  }

  void Receive(uint64_t id, SipMessage sip) override {
    const auto& method = sip.method;
    auto reply = [&](int status, std::string_view tag = {}) {
      return listener_.Send(id, sip.Reply(status, tag));
    };
    if (!sip.status && method != "ACK" && method != "CANCEL") {
      if (sip.exhausted && method != "OPTIONS") {
        reply(483, SessionId());
        return;
      }
      if (!sip.required.empty()) {
        reply(420, SessionId());
        return;
      }
    }
    for (auto it = calls_.begin(); it != calls_.end(); ++it) {
      auto& call = it->second;
      const auto& invite = call.invite;
      if (invite.call_id != sip.call_id) continue;
      if (sip.status) {
        if (id == call.carrier && !call.remote_bye &&
            sip.from_tag == call.tag) {
          Response(it, sip);
          return;
        }
        continue;
      }
      if (invite.from_tag != sip.from_tag) continue;
      const bool original =
          sip.cseq == invite.cseq && sip.branch == invite.branch &&
          sip.sent_by == invite.sent_by && sip.uri == invite.uri;
      if (method == "INVITE" && sip.to_tag.empty() && sip.cseq == invite.cseq) {
        if (id == call.carrier && original)
          listener_.Send(id, call.response);
        else
          reply(482);
        return;
      }
      if (id != call.carrier) continue;
      if (method == "CANCEL" && original && sip.to_tag.empty()) {
        reply(200, call.tag);
        if (!call.final_status) Final(call, 487);
        return;
      }
      if (sip.to_tag != call.tag) continue;
      if (call.remote_bye) {
        if (method != "ACK")
          reply(method == "BYE" && sip.cseq == call.remote_cseq ? 200 : 481);
        return;
      }
      if (method == "ACK") {
        if (!call.established && call.final_status > 0 &&
            sip.cseq == invite.cseq && (call.final_status == 200 || original)) {
          Notify("ACK " + scope_ + " " + call.id + " " +
                 std::to_string(call.final_status));
          if (call.final_status == 200) {
            call.established = true;
            call.deadline = Clock::now() + std::chrono::hours(1);
          } else
            calls_.erase(it);
        }
        return;
      }
      if (call.final_status != 200 || method == "CANCEL") break;
      if (sip.cseq <= call.remote_cseq) {
        reply(500);
        return;
      }
      call.remote_cseq = sip.cseq;
      if (method == "BYE") {
        call.remote_bye = true;
        if (!listener_.Send(id, sip.Reply(200), call.id)) End(it, false);
      } else if (method == "OPTIONS")
        reply(200);
      else if (method == "NOTIFY")
        reply(TransferNotify(call, sip));
      else
        reply(488);
      return;
    }
    if (sip.status || method == "ACK") return;
    if (method == "INVITE" && sip.to_tag.empty())
      Invite(id, std::move(sip));
    else
      reply(method == "OPTIONS" && sip.to_tag.empty() ? 200 : 481);
  }

  void Expire() {
    const auto now = Clock::now();
    for (auto it = calls_.begin(); it != calls_.end();) {
      auto current = it++;
      auto& call = current->second;
      if (call.remote_bye) continue;
      if (!call.refer.empty() && now >= call.refer_deadline) {
        Notify("REFER_RESPONSE " + call.operation + " 0");
        call.refer.clear();
        call.subscription = 0;
      }
      if (call.subscription && call.refer.empty() &&
          now >= call.notify_deadline) {
        Notify("TRANSFER " + scope_ + " " + call.id + " 0");
        call.subscription = 0;
      }
      if (now < call.deadline) {
        if (call.final_status == 200 && !call.established &&
            now >= call.resend) {
          listener_.Send(call.carrier, call.response);
          call.interval =
              std::min(call.interval * 2, std::chrono::milliseconds(4000));
          call.resend = now + call.interval;
        }
        continue;
      }
      if (!call.final_status)
        Final(call, 480);
      else if (!call.established || !call.bye.empty() || !BeginHangup(call))
        End(current, false);
    }
  }

  void ControlRequest(std::string_view packet) {
    // ACCEPT carries the media worker's SDP after the command header.
    const auto newline = packet.find('\n');
    const auto answer = newline == packet.npos ? std::string_view{}
                                               : packet.substr(newline + 1);
    packet = packet.substr(0, newline);
    if (packet.size() > 512) {
      Notify("ERROR invalid_command");
      return;
    }
    std::array<std::string_view, 5> args{};
    size_t count = 0;
    while (!packet.empty() && count < args.size()) {
      const auto end = packet.find(' ');
      args[count++] = packet.substr(0, end);
      packet = end == packet.npos ? std::string_view{} : packet.substr(end + 1);
    }
    const bool media = args[0] == "MEDIA";
    const bool offer = args[0] == "OFFER" || media;
    const bool publish = args[0] == "PUBLISH";
    const bool accept = args[0] == "ACCEPT";
    const bool hangup = args[0] == "HANGUP";
    const bool refer = args[0] == "REFER";
    if (!packet.empty() || !Token(args[1]) ||
        ((newline != std::string_view::npos) != (accept || refer)) ||
        !(((offer || accept || hangup || refer) && count == 4) ||
          (publish && (count == 4 || count == 5)) ||
          (args[0] == "REJECT" && count == 5))) {
      Notify("ERROR invalid_command");
      return;
    }
    const std::string result = "RESULT " + std::string(args[1]) + " ";
    auto it = calls_.find(args[3]);
    if (scope_ != args[2] || it == calls_.end()) {
      Notify(result + "not_found");
      return;
    }
    auto& call = it->second;
    if (hangup || refer) {
      if (call.remote_bye || !call.established || !call.bye.empty())
        Notify(result + "conflict");
      else if (refer)
        Notify(result + BeginRefer(call, args[1], answer));
      else if (BeginHangup(call))
        Notify(result + "submitted");
      else {
        Notify(result + "failed");
        End(it, false);
      }
      return;
    }
    if (call.established) {
      Notify(result + "not_found");
      return;
    }
    if (accept) {
      Notify(result + Accept(call, answer));
      return;
    }
    if (publish) {
      Notify(result + (it->second.final_status ? "conflict"
                                               : Publish(it->second, args[4])));
      return;
    }
    if (offer) {
      if (it->second.final_status)
        Notify(result + "conflict");
      else if (media) {
        const auto host = listener_.Address(call.carrier);
        if (host.empty())
          Notify(result + "unavailable");
        else
          Notify("MEDIA " + std::string(args[1]) + " " + host + "\n" +
                 it->second.offer);
      } else
        Notify("OFFER " + std::string(args[1]) + "\n" + it->second.offer);
      return;
    }
    const int status = Decimal(args[4]);
    if (status < 300 || status > 699) {
      Notify(result + "invalid_status");
    } else if (it->second.final_status) {
      Notify(result + "conflict");
    } else {
      bool submitted = Final(call, status);
      Notify(result + (submitted ? "submitted" : "failed"));
    }
  }

  void Command() {
    std::array<char, 66560> bytes;
    ssize_t size =
        recv(fd_, bytes.data(), bytes.size(), MSG_DONTWAIT | MSG_TRUNC);
    if (size < 0 && (errno == EAGAIN || errno == EINTR)) return;
    if (size <= 0) {
      running_ = false;
    } else if (size > ssize_t(bytes.size())) {
      Notify("ERROR invalid_command");
    } else if (std::string_view(bytes.data(), size) == "STOP") {
      running_ = false;
      orderly_ = true;
    } else {
      ControlRequest({bytes.data(), size_t(size)});
      explicit_bzero(bytes.data(), size);
    }
  }

  int fd_;
  std::string scope_;
  int webhook_fd_ = -1;
  std::set<std::string> publishing_;
  SipListener listener_;
  std::string local_;
  Calls calls_;
  std::deque<std::string> outbox_;
  size_t queued_bytes_ = 0;
  bool running_ = true;
  bool orderly_ = false;
};

int main(int argc, char** argv) {
  if (!q4t::service::LimitLiveWorker(q4t::service::kSipSignalingAddressSpace))
    return 1;
  if (argc == 3 && std::string_view(argv[1]) == "--dial") {
    const int fd = Decimal(argv[2]);
    if (!LocalPackets(fd) || prctl(PR_SET_DUMPABLE, 0) ||
        prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
      return 1;
    signal(SIGPIPE, SIG_IGN);
    const int status = q4t::service::RunOutboundSip(fd);
    return status;
  }
  if (argc != 7 && argc != 8) {
    std::fputs(
        "usage: q4t-live-sip CONTROL_FD LISTEN_IP PORT TLS_DIRECTORY "
        "TRUNK_SUBJECT CLIENT_SCOPE [WEBHOOK_FD]\n",
        stderr);
    return 2;
  }
  const int fd = Decimal(argv[1]), port = Decimal(argv[3]);
  const int webhook = argc == 8 ? Decimal(argv[7]) : -1;
  if (!LocalPackets(fd) || port < 0 || port > 65535 || !Token(argv[5]) ||
      !Token(argv[6]) ||
      (argc == 8 && (fd == webhook || !LocalPackets(webhook))))
    return 2;
  in6_addr addr{};
  if (inet_pton(AF_INET6, argv[2], &addr) != 1 &&
      inet_pton(AF_INET, argv[2], &addr) != 1)
    return 2;
  if (prctl(PR_SET_DUMPABLE, 0) < 0) return 1;
  signal(SIGPIPE, SIG_IGN);
  SipTrunk trunk(fd, argv[6], webhook);
  return trunk.Run(argv[2], port, argv[4], argv[5]) ? 0 : 1;
}
