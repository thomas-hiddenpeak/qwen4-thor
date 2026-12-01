#include "live_sip_dial.h"

#include <netdb.h>
#include <poll.h>
#include <sofia-sip/msg.h>
#include <sofia-sip/sip_header.h>
#include <sofia-sip/sip_protos.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <charconv>
#include <cstring>
#include <map>
#include <memory>
#include <optional>
#include <vector>

#include "live_sip_digest.h"
#include "live_sip_invite.h"
#include "live_sip_tls.h"
#include "q4t/server/http_framing.h"
#include "q4t/server/sip_refer_target.h"
#include "q4t/server/sip_call_limits.h"
#include "q4t/service/public_address.h"

namespace q4t::service {
namespace {
namespace http = q4t::server::http;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr size_t kMaxHeader = 32768, kMaxBody = 48 * 1024;

struct Private {
  std::string data;
  ~Private() { explicit_bzero(data.data(), data.size()); }
};
std::string Random() {
  std::array<unsigned char, 16> bytes{};
  ssize_t n;
  do {
    n = getrandom(bytes.data(), bytes.size(), 0);
  } while (n < 0 && errno == EINTR);
  if (n != static_cast<ssize_t>(bytes.size())) return {};
  constexpr char hex[] = "0123456789abcdef";
  std::string result;
  for (auto b : bytes) {
    result += hex[b >> 4];
    result += hex[b & 15];
  }
  return result;
}
bool Send(int owner, std::string_view bytes) {
  return send(owner, bytes.data(), bytes.size(), MSG_DONTWAIT | MSG_NOSIGNAL) ==
         static_cast<ssize_t>(bytes.size());
}
bool Line(std::string_view v) {
  return !v.empty() && v.size() <= 8192 &&
         v.find_first_of("\0\r\n", 0, 3) == v.npos;
}
bool Number(std::string_view v) {
  return v.size() >= 3 && v.size() <= 16 && v[0] == '+' && v[1] >= '1' &&
         v[1] <= '9' && v.substr(2).find_first_not_of("0123456789") == v.npos;
}
std::string Authority(std::string_view host, int port) {
  std::string s =
      host.contains(':') ? "[" + std::string(host) + "]" : std::string(host);
  return s + ":" + std::to_string(port);
}
std::string Header(msg_t* msg, const void* header) {
  if (!header) return {};
  const char* p = sip_header_as_string(
      msg_home(msg), static_cast<const sip_header_t*>(header));
  return p && Line(p) ? p : "";
}
std::string Uri(msg_t* msg, const url_t* url) {
  const char* p = url_as_string(msg_home(msg), url);
  return p && Line(p) ? p : "";
}
// SIP stream framing requires Content-Length. Sofia parses the complete
// message only after the bounded frame is present, including compact "l".
std::optional<size_t> Frame(std::string_view bytes) {
  const auto end = bytes.find("\r\n\r\n");
  if (end == bytes.npos)
    return bytes.size() <= kMaxHeader ? std::optional<size_t>(0) : std::nullopt;
  if (end > kMaxHeader) return {};
  auto line = bytes.find("\r\n");
  if (line == bytes.npos || line == 0) return {};
  std::optional<size_t> length;
  bool after_length = false;
  for (size_t i = line + 2; i < end; i = line + 2) {
    line = bytes.find("\r\n", i);
    if (line == bytes.npos || line > end) return {};
    auto field = bytes.substr(i, line - i);
    if (field.starts_with(' ') || field.starts_with('\t')) {
      if (after_length) return {};
      continue;
    }
    const auto colon = field.find(':');
    if (colon == field.npos) return {};
    const auto name = http::Lower(http::Trim(field.substr(0, colon)));
    after_length = name == "content-length" || name == "l";
    if (!after_length) continue;
    size_t n = 0;
    auto value = http::Trim(field.substr(colon + 1));
    auto [last, error] =
        std::from_chars(value.data(), value.data() + value.size(), n);
    if (length || error != std::errc{} || last != value.data() + value.size() ||
        n > kMaxBody)
      return {};
    length = n;
  }
  if (!length) return {};
  const auto n = end + 4 + *length;
  return n <= bytes.size() ? n : 0;
}
// The selected media line may name a different carrier media relay. A public
// literal authenticated by the carrier is required; the RTP child checks its
// parsed SDP against that exact address before opening any peer socket.
std::string MediaPeer(std::string_view sdp) {
  std::string session, selected;
  bool in_media = false, audio = false, have_audio = false;
  while (!sdp.empty()) {
    const auto end = sdp.find('\n');
    auto line = sdp.substr(0, end);
    if (line.ends_with('\r')) line.remove_suffix(1);
    if (line.starts_with("m=")) {
      in_media = true;
      audio = !have_audio && line.starts_with("m=audio ") &&
              !line.starts_with("m=audio 0 ") &&
              line.find(" RTP/SAVP ") != line.npos;
      if (audio) have_audio = true;
    }
    if ((!in_media || audio) && line.starts_with("c=")) {
      if (!line.starts_with("c=IN IP4 ") && !line.starts_with("c=IN IP6 "))
        return {};
      auto& value = in_media ? selected : session;
      if (!value.empty()) return {};
      value.assign(line.substr(9));
    }
    if (end == sdp.npos) break;
    sdp.remove_prefix(end + 1);
  }
  auto peer = selected.empty() ? session : selected;
  return have_audio && PublicNetworkAddress(ingress::Address::Parse(peer))
             ? peer
             : "";
}

class Dial {
 public:
  explicit Dial(int owner) : owner_(owner) {}
  bool Run() {
    if (!Send(owner_, "DIAL/2")) return false;
    // Parent sends credentials only after its HTTP 201 has been written.
    std::array<char, 8192> control{};
    const auto n = recv(owner_, control.data(), control.size(), MSG_TRUNC);
    if (n < 2 || n > static_cast<ssize_t>(control.size()) || control[0] != 'D')
      return false;
    Private settings{std::string(control.data() + 1, n - 1)};
    explicit_bzero(control.data(), control.size());
    auto input = std::string_view(settings.data);
    std::array<std::string_view, 6> fields{};
    for (size_t i = 0; i < fields.size(); ++i) {
      const auto sep = input.find('\n');
      if ((i + 1 == fields.size()) != (sep == input.npos)) return false;
      fields[i] = input.substr(0, sep);
      if (!Line(fields[i])) return false;
      if (sep != input.npos) input.remove_prefix(sep + 1);
    }
    int port = 0;
    auto [last, ec] = std::from_chars(
        fields[1].data(), fields[1].data() + fields[1].size(), port);
    if (ec != std::errc{} || last != fields[1].data() + fields[1].size() ||
        !Number(fields[2]) || !Number(fields[3]) || fields[4].size() > 256 ||
        fields[5].size() > 4096 || fields[0].size() > 253)
      return false;
    const std::string host(fields[0]);
    if (!tls_.Connect(host, port, Clock::now() + 12s))
      return Fail("sip_provider_unreachable");
    user_ = fields[4];
    password_ = fields[5];
    const auto authority = Authority(host, port);
    original_ = "sips:" + std::string(fields[2]) + "@" + authority;
    to_ = "<" + original_ + ">";
    local_ = Authority(tls_.LocalAddress(), tls_.LocalPort());
    const auto id = Random(), tag = Random();
    if (id.empty() || tag.empty()) return Fail("sip_signaling_failed");
    call_id_ = id + "@" + local_;
    from_ =
        "<sips:" + std::string(fields[3]) + "@" + authority + ">;tag=" + tag;
    tag_ = tag;
    deadline_ = Clock::now() + server::kSipRingTimeout;
    if (!Send(owner_, "L" + tls_.LocalAddress())) return false;
    while (!terminated_) {
      if (Clock::now() >= deadline_) {
        if (!confirmed_ || awaiting_sdp_ || stopping_ || !bye_branch_.empty())
          break;
        // A connected call reaching its lifetime ends through a normal BYE.
        // Wait for the peer receipt under the existing transaction deadline.
        stopping_ = true;
        if (!Bye()) return Fail("sip_hangup_failed");
      }
      while (input_.starts_with("\r\n")) input_.erase(0, 2);
      auto size = Frame(input_);
      if (!size) return Fail("sip_invalid_response");
      if (*size) {
        Private frame{input_.substr(0, *size)};
        explicit_bzero(input_.data(), *size);
        input_.erase(0, *size);
        std::unique_ptr<msg_t, decltype(&msg_destroy)> msg(
            msg_make(sip_default_mclass(), 0, frame.data.data(),
                     frame.data.size()),
            msg_destroy);
        const auto* sip = msg ? sip_object(msg.get()) : nullptr;
        if (!sip || sip->sip_error || !sip->sip_via || !sip->sip_call_id ||
            !sip->sip_call_id->i_id || !sip->sip_cseq || !sip->sip_to ||
            !sip->sip_from)
          return Fail("sip_invalid_response");
        if (call_id_ != sip->sip_call_id->i_id) continue;
        if (sip->sip_request ? !Incoming(msg.get(), sip)
                             : !Response(msg.get(), sip))
          return Fail("sip_signaling_failed");
        continue;
      }
      pollfd fds[2] = {{owner_, POLLIN, 0}, {tls_.Fd(), tls_.ReadEvents(), 0}};
      auto wait = tls_.Buffered() ? 0 : 100;
      const auto ready = poll(fds, 2, wait);
      if (ready < 0 && errno == EINTR) continue;
      if (ready < 0) return false;
      if (fds[0].revents & (POLLERR | POLLHUP | POLLNVAL)) {
        if (confirmed_) {
          if (awaiting_sdp_ && delayed_)
            Request("ACK", target_, remote_to_, invite_seq_, Branch(), routes_);
          Bye();
        } else if (provisional_ && !cancelling_) {
          Cancel();
        }
        return false;
      }
      if (fds[0].revents & POLLIN) {
        if (!Command()) return Fail("sip_signaling_failed");
      }
      if (fds[1].revents || tls_.Buffered()) {
        std::array<char, 8192> part;
        int count = tls_.Read(part.data(), part.size());
        if (count < 0) return Fail("sip_connection_lost");
        input_.append(part.data(), count);
        explicit_bzero(part.data(), count);
      }
    }
    if (!terminated_) {
      if (confirmed_)
        Bye();
      else if (provisional_ && !cancelling_)
        Cancel();
      return Fail("sip_call_timeout");
    }
    return true;
  }

 private:
  bool Fail(std::string_view code) {
    if (!terminated_) Send(owner_, "F" + std::string(code));
    terminated_ = true;
    return false;
  }
  std::string Branch() {
    auto value = Random();
    return value.empty() ? value : "z9hG4bK" + value;
  }
  std::string Via(std::string_view branch) const {
    return "SIP/2.0/TLS " + local_ + ";rport;branch=" + std::string(branch);
  }
  bool Request(std::string_view method, const std::string& uri,
               const std::string& to, unsigned seq, const std::string& branch,
               const std::string& routes = {}, std::string_view body = {},
               std::string_view extra = {}, bool auth = false) {
    if (branch.empty()) return false;
    Private packet{
        std::string(method) + " " + uri + " SIP/2.0\r\nVia: " + Via(branch) +
        "\r\nMax-Forwards: 70\r\nFrom: " + from_ + "\r\nTo: " + to +
        "\r\nCall-ID: " + call_id_ + "\r\nCSeq: " + std::to_string(seq) + " " +
        std::string(method) + "\r\n" + routes};
    if (method == "INVITE" || method == "REFER")
      packet.data += "Contact: <sips:q4t@" + local_ + ";transport=tcp>\r\n";
    if (auth) {
      for (auto [value, name] : {std::pair{&registrar_, "Authorization"},
                                 {&proxy_, "Proxy-Authorization"}}) {
        if (!*value) continue;
        auto challenge = (*value)->Authorization(user_, password_, method, uri,
                                                 body, Random());
        if (challenge.empty()) return false;
        packet.data += std::string(name) + ": " + challenge + "\r\n";
        explicit_bzero(challenge.data(), challenge.size());
      }
    }
    packet.data += extra;
    if (!body.empty()) packet.data += "Content-Type: application/sdp\r\n";
    packet.data +=
        "Content-Length: " + std::to_string(body.size()) + "\r\n\r\n";
    packet.data += body;
    return tls_.Write(packet.data, Clock::now() + 4s);
  }
  bool Invite() {
    invite_branch_ = Branch();
    provisional_ = false;
    previews_.clear();
    return Request("INVITE", original_, to_, ++seq_, invite_branch_, {},
                   local_offer_.data, {}, true);
  }
  bool Cancel() {
    if (cancelling_) return true;
    cancelling_ = true;
    return Request("CANCEL", original_, to_, seq_, invite_branch_);
  }
  bool Bye(bool retry = false) {
    if (!retry) {
      if (!bye_branch_.empty()) return true;
      deadline_ = Clock::now() + server::kSipByeTimeout;
    }
    bye_seq_ = ++seq_;
    bye_branch_ = Branch();
    return Request("BYE", target_, remote_to_, bye_seq_, bye_branch_, routes_,
                   {}, {}, true);
  }
  bool Refer() {
    refer_seq_ = ++seq_;
    refer_branch_ = Branch();
    return Request("REFER", target_, remote_to_, refer_seq_, refer_branch_,
                   routes_, {}, "Refer-To: <" + refer_target_ + ">\r\n", true);
  }
  bool Authenticate(const sip_t* sip, unsigned* attempts) {
    if (++*attempts > 4) return false;
    const bool proxy = sip->sip_status->st_status == 407;
    auto& current = proxy ? proxy_ : registrar_;
    auto next = SipDigestChallenge::Select(proxy ? sip->sip_proxy_authenticate
                                                 : sip->sip_www_authenticate);
    if (!next) return false;
    if (current && current->count != 0 && current->nonce == next->nonce &&
        current->realm == next->realm &&
        current->algorithm == next->algorithm &&
        current->session == next->session && current->qop == next->qop &&
        current->userhash == next->userhash &&
        current->has_opaque == next->has_opaque &&
        current->opaque == next->opaque)
      return false;
    current = std::move(next);
    return true;
  }
  bool Command() {
    std::array<char, 65536> bytes;
    const auto n =
        recv(owner_, bytes.data(), bytes.size(), MSG_TRUNC | MSG_DONTWAIT);
    if (n <= 0 || n > static_cast<ssize_t>(bytes.size())) return false;
    Private payload{std::string(bytes.data() + 1, n - 1)};
    explicit_bzero(bytes.data() + 1, n - 1);
    if (bytes[0] == 'H' && payload.data.empty()) {
      stopping_ = true;
      deadline_ = std::min(deadline_, Clock::now() + server::kSipByeTimeout);
      if (invite_branch_.empty()) {
        terminated_ = true;
        return Send(owner_, "B");
      }
      if (confirmed_) return (awaiting_sdp_ && delayed_) || Bye();
      return !provisional_ || Cancel();
    }
    if (bytes[0] == 'P' && invite_branch_.empty() && !stopping_ &&
        payload.data.starts_with("v=0") && payload.data.size() <= kMaxBody &&
        !payload.data.contains('\0')) {
      local_offer_.data = std::move(payload.data);
      return Invite();
    }
    if (awaiting_sdp_ &&
        ((delayed_ && bytes[0] == 'A' && !payload.data.empty()) ||
         (!delayed_ && bytes[0] == 'C' && payload.data.empty()))) {
      awaiting_sdp_ = false;
      if (delayed_) {
        last_ack_.data = std::move(payload.data);
        if (!Request("ACK", target_, remote_to_, invite_seq_, Branch(), routes_,
                     last_ack_.data))
          return false;
      }
      if (stopping_) return Bye();
      deadline_ = Clock::now() + server::kSipConnectedLifetime;
      return Send(owner_, "V");
    }
    if (bytes[0] == 'T' && confirmed_ && !awaiting_sdp_ && !stopping_ &&
        server::ValidReferTarget(payload.data) && refer_branch_.empty()) {
      refer_attempts_ = 0;
      refer_target_ = std::move(payload.data);
      return Refer();
    }
    return false;
  }
  bool Dialog(msg_t* msg, const sip_t* sip) {
    if (!sip->sip_to->a_tag || !sip->sip_contact || sip->sip_contact->m_next)
      return false;
    remote_to_ = Header(msg, sip->sip_to);
    remote_tag_ = sip->sip_to->a_tag;
    auto remote = Uri(msg, sip->sip_contact->m_url);
    if (remote_to_.empty() || !remote.starts_with("sips:")) return false;
    std::vector<std::pair<std::string, bool>> route;
    for (auto* r = sip->sip_record_route; r; r = r->r_next) {
      auto uri = Uri(msg, r->r_url);
      if (route.size() == 16 || !uri.starts_with("sips:")) return false;
      route.emplace_back(std::move(uri), url_has_param(r->r_url, "lr") != 0);
    }
    std::reverse(route.begin(), route.end());
    target_ = remote;
    if (!route.empty() && !route.front().second) {
      target_ = route.front().first;
      route.erase(route.begin());
      route.emplace_back(remote, true);
    }
    for (const auto& [uri, loose] : route) {
      (void)loose;
      routes_ += "Route: <" + uri + ">\r\n";
    }
    return true;
  }
  bool Response(msg_t* msg, const sip_t* sip) {
    if (!sip->sip_status || !sip->sip_via->v_branch || !sip->sip_from->a_tag ||
        tag_ != sip->sip_from->a_tag)
      return false;
    const int status = sip->sip_status->st_status;
    const auto cseq = sip->sip_cseq->cs_seq;
    const auto method = sip->sip_cseq->cs_method;
    const std::string_view branch(sip->sip_via->v_branch);
    const bool challenge = status == 401 || status == 407;
    if ((method == sip_method_bye || method == sip_method_refer) &&
        (!confirmed_ || !sip->sip_to->a_tag ||
         remote_tag_ != sip->sip_to->a_tag))
      return true;
    if (method == sip_method_bye && branch == bye_branch_ && cseq == bye_seq_ &&
        status >= 200) {
      if (challenge) {
        if (Clock::now() < deadline_ && Authenticate(sip, &bye_attempts_))
          return Bye(true);
        return Fail("sip_authentication_failed");
      }
      if (status >= 300) return Fail("sip_hangup_failed");
      terminated_ = true;
      return Send(owner_, "B");
    }
    if (method == sip_method_refer && branch == refer_branch_ &&
        cseq == refer_seq_ && status >= 200) {
      if (challenge && !stopping_ && Authenticate(sip, &refer_attempts_))
        return Refer();
      if (status >= 300) {
        refer_branch_.clear();
        return Send(owner_, "T0");
      }
      return true;  // The NOTIFY subscription reports the transfer outcome.
    }
    if (method != sip_method_invite || branch != invite_branch_ ||
        cseq != (confirmed_ ? invite_seq_ : seq_))
      return true;
    if (status < 200) {
      if (confirmed_) return true;
      provisional_ = true;
      if (status > 100) progressed_ = true;
      if (!delayed_ && status > 100 && sip->sip_to->a_tag) {
        auto preview = SipInviteOffer(sip);
        if (preview && !preview->empty()) {
          if (!previews_.contains(sip->sip_to->a_tag) && previews_.size() < 8)
            previews_[sip->sip_to->a_tag].data = std::move(*preview);
          explicit_bzero(preview->data(), preview->size());
        }
      }
      if (stopping_ && !Cancel()) return false;
      if (status != 180 || ringing_) return true;
      ringing_ = true;
      return Send(owner_, "R");
    }
    if (status >= 300) {
      auto to = Header(msg, sip->sip_to);
      if (to.empty() || !Request("ACK", original_, to, cseq, invite_branch_))
        return false;
      if (stopping_) {
        terminated_ = true;
        return Send(owner_, "B");
      }
      if (challenge) {
        if (Authenticate(sip, &challenges_)) return Invite();
        return Fail("sip_authentication_failed");
      }
      if (!delayed_ && !progressed_ && (status == 415 || status == 488)) {
        delayed_ = true;
        explicit_bzero(local_offer_.data.data(), local_offer_.data.size());
        local_offer_.data.clear();
        return Invite();
      }
      return Fail(status == 408 || status == 480 ? "sip_destination_unavailable"
                  : status == 486 || status == 600 ? "sip_busy"
                                                   : "sip_call_rejected");
    }
    if (confirmed_) {
      if (!sip->sip_to->a_tag || remote_tag_ != sip->sip_to->a_tag)
        return false;
      return (awaiting_sdp_ && delayed_) ||
             Request("ACK", target_, remote_to_, invite_seq_, Branch(), routes_,
                     last_ack_.data);
    }
    if (!Dialog(msg, sip)) return false;
    confirmed_ = true;
    invite_seq_ = cseq;
    if (!delayed_ &&
        !Request("ACK", target_, remote_to_, invite_seq_, Branch(), routes_))
      return false;
    if (!delayed_ && stopping_) return Bye();
    auto description = SipInviteOffer(sip);
    // A preview belongs to one early dialog. Another branch's SDP must
    // never authorize media for the selected final response.
    if (description && !delayed_) {
      const auto preview = previews_.find(remote_tag_);
      if (preview != previews_.end()) {
        if (description->empty())
          *description = std::move(preview->second.data);
        else if (*description != preview->second.data) {
          explicit_bzero(description->data(), description->size());
          description.reset();
        }
      }
    }
    previews_.clear();
    auto peer = description ? MediaPeer(*description) : "";
    if (!description || peer.empty()) {
      if (description) explicit_bzero(description->data(), description->size());
      if (delayed_)
        Request("ACK", target_, remote_to_, invite_seq_, Branch(), routes_);
      Bye();
      return Fail("sip_media_negotiation_failed");
    }
    awaiting_sdp_ = true;
    deadline_ = Clock::now() + 20s;
    Private packet{std::string(1, delayed_ ? 'O' : 'N') + tls_.LocalAddress() +
                   "\n" + peer + "\n" + *description};
    explicit_bzero(description->data(), description->size());
    return Send(owner_, packet.data);
  }
  bool Incoming(msg_t* msg, const sip_t* sip) {
    const bool ours = confirmed_ && sip->sip_to->a_tag &&
                      sip->sip_from->a_tag && tag_ == sip->sip_to->a_tag &&
                      remote_tag_ == sip->sip_from->a_tag;
    auto method = sip->sip_request->rq_method;
    if (method == sip_method_ack) return true;
    int status = !ours ? 481
                 : method == sip_method_bye || method == sip_method_notify
                     ? 200
                     : 501;
    int transfer = 0;
    if (ours && method == sip_method_notify) {
      auto* ev = sip->sip_event;
      std::string expected = std::to_string(refer_seq_);
      if (refer_branch_.empty() || !ev || !ev->o_type ||
          http::Lower(ev->o_type) != "refer" ||
          (ev->o_id && expected != ev->o_id)) {
        status = 481;
      } else {
        auto* body = sip->sip_payload;
        std::string_view text =
            body ? std::string_view(body->pl_data, body->pl_len)
                 : std::string_view{};
        if (!sip->sip_content_type || !sip->sip_content_type->c_type ||
            http::Lower(sip->sip_content_type->c_type) != "message/sipfrag" ||
            !text.starts_with("SIP/2.0 ") || text.size() < 12)
          status = 400;
        else {
          int code = 0;
          auto [end, ec] =
              std::from_chars(text.data() + 8, text.data() + 11, code);
          if (ec != std::errc{} || end != text.data() + 11 || code < 100 ||
              code > 699)
            status = 400;
          else if (code >= 200)
            transfer = code < 300 ? 1 : -1;
        }
      }
    }
    std::string out = "SIP/2.0 " + std::to_string(status) + " " +
                      (status == 200   ? "OK"
                       : status == 481 ? "Call/Transaction Does Not Exist"
                       : status == 400 ? "Bad Request"
                                       : "Not Implemented") +
                      "\r\n";
    for (auto* v = sip->sip_via; v; v = v->v_next)
      out += "Via: " + Header(msg, v) + "\r\n";
    out += "From: " + Header(msg, sip->sip_from) +
           "\r\nTo: " + Header(msg, sip->sip_to) + "\r\nCall-ID: " + call_id_ +
           "\r\nCSeq: " + Header(msg, sip->sip_cseq) +
           "\r\nContent-Length: 0\r\n\r\n";
    if (!tls_.Write(out, Clock::now() + 4s)) return false;
    if (transfer) {
      refer_branch_.clear();
      return Send(owner_, transfer > 0 ? "T1" : "T0");
    }
    if (status == 200 && method == sip_method_bye) {
      terminated_ = true;
      return Send(owner_, "B");
    }
    return true;
  }
  const int owner_;
  SipCarrierTls tls_;
  std::optional<SipDigestChallenge> registrar_, proxy_;
  std::string_view user_, password_;
  std::string original_, to_, from_, local_, call_id_, tag_, remote_to_,
      remote_tag_, target_, routes_;
  std::string invite_branch_, bye_branch_, refer_branch_, refer_target_, input_;
  Private local_offer_, last_ack_;
  std::map<std::string, Private> previews_;
  bool progressed_ = false, delayed_ = false;
  unsigned seq_ = 0, invite_seq_ = 0, bye_seq_ = 0, refer_seq_ = 0;
  unsigned challenges_ = 0, bye_attempts_ = 0, refer_attempts_ = 0;
  bool provisional_ = false, ringing_ = false, confirmed_ = false,
       awaiting_sdp_ = false;
  bool stopping_ = false, cancelling_ = false, terminated_ = false;
  Clock::time_point deadline_;
};
}  // namespace

int RunOutboundSip(int owner) {
  try {
    return Dial(owner).Run() ? 0 : 1;
  } catch (...) {
    Send(owner, "Fsip_signaling_failed");
    return 1;
  }
}
}  // namespace q4t::service
