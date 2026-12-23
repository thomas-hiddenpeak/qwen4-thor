// One SIP dialog's media, negotiated on an authenticated signaling connection.
// Private packets: O SDP offer, A SDP answer, G confirmed dialog, V active,
// P mono S16LE at 24 kHz, K send/receive one negotiated DTMF key, T sent,
// F key unavailable, X drain/closed, I unusable offer, E media failure.
#include "live_worker_limits.h"
#include "sip_media_audio.h"
#include "sip_media_offer.h"
#include "q4t/server/sip_call_limits.h"

#include <arpa/inet.h>
#include <poll.h>
#include <srtp2/srtp.h>
#include <sys/eventfd.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cstring>
#include <optional>

namespace q4t::service {
namespace {
using Clock = std::chrono::steady_clock;
constexpr size_t kDatagram = 8192, kControl = 65536;
using Bytes = std::span<const unsigned char>;

class Fd {
 public:
  ~Fd() { Reset(); }
  void Reset(int value = -1) {
    if (fd >= 0) close(fd);
    fd = value;
  }
  int fd = -1;
};
struct Address {
  sockaddr_storage addr{};
  socklen_t size = 0;
  bool Parse(const char* ip) {
    auto* a = reinterpret_cast<sockaddr_in*>(&addr);
    if (inet_pton(AF_INET, ip, &a->sin_addr) == 1) {
      const auto n = ntohl(a->sin_addr.s_addr);
      if (!n || n == INADDR_BROADCAST || IN_MULTICAST(n)) return false;
      a->sin_family = AF_INET;
      size = sizeof(*a);
      return true;
    }
    auto* b = reinterpret_cast<sockaddr_in6*>(&addr);
    if (inet_pton(AF_INET6, ip, &b->sin6_addr) != 1 ||
        IN6_IS_ADDR_UNSPECIFIED(&b->sin6_addr) ||
        IN6_IS_ADDR_MULTICAST(&b->sin6_addr) ||
        IN6_IS_ADDR_V4MAPPED(&b->sin6_addr))
      return false;
    b->sin6_family = AF_INET6;
    size = sizeof(*b);
    return true;
  }
  sockaddr* Ptr() { return reinterpret_cast<sockaddr*>(&addr); }
  void Port(int port) {
    if (addr.ss_family == AF_INET)
      reinterpret_cast<sockaddr_in*>(&addr)->sin_port = htons(port);
    else
      reinterpret_cast<sockaddr_in6*>(&addr)->sin6_port = htons(port);
  }
  int Port() const {
    return addr.ss_family == AF_INET
               ? ntohs(reinterpret_cast<const sockaddr_in*>(&addr)->sin_port)
               : ntohs(reinterpret_cast<const sockaddr_in6*>(&addr)->sin6_port);
  }
};
bool Random(void* dest, size_t size) {
  auto* p = static_cast<unsigned char*>(dest);
  while (size) {
    const auto n = getrandom(p, size, 0);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) return false;
    p += n;
    size -= n;
  }
  return true;
}
bool Send(int fd, char type, Bytes data = {}) {
  iovec parts[] = {{&type, 1},
                   {const_cast<unsigned char*>(data.data()), data.size()}};
  msghdr m{};
  m.msg_iov = parts;
  m.msg_iovlen = data.empty() ? 1 : 2;
  return sendmsg(fd, &m, MSG_NOSIGNAL | MSG_DONTWAIT) ==
         ssize_t(data.size() + 1);
}
struct Crypto {
  ~Crypto() {
    if (session) srtp_dealloc(session);
  }
  bool Open(bool inbound, SipMediaKey& key) {
    srtp_policy_t p{};
    srtp_crypto_policy_set_aes_cm_128_hmac_sha1_80(&p.rtp);
    srtp_crypto_policy_set_aes_cm_128_hmac_sha1_80(&p.rtcp);
    p.ssrc.type = inbound ? ssrc_any_inbound : ssrc_any_outbound;
    p.key = key.data();
    p.window_size = 128;
    return srtp_create(&session, &p) == srtp_err_status_ok;
  }
  srtp_t session = nullptr;
};
int Bind(Fd* fd, Address local, int port) {
  local.Port(port);
  fd->Reset(socket(local.addr.ss_family,
                   SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  if (fd->fd < 0 || bind(fd->fd, local.Ptr(), local.size) ||
      getsockname(fd->fd, local.Ptr(), &local.size))
    return -1;
  return local.Port();
}
class Carrier {
 public:
  explicit Carrier(int owner) : owner_(owner) {}
  bool Run(const char* local_ip, const char* remote_ip, bool outbound) {
    Address local, remote;
    if (!local.Parse(local_ip)) return false;
    wake_.Reset(eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC));
    if (wake_.fd < 0) return false;
    struct LocalKey {
      SipMediaKey bytes{};
      ~LocalKey() { explicit_bzero(bytes.data(), bytes.size()); }
    } key;
    uint64_t session_id = 0;
    if (!Random(key.bytes.data(), key.bytes.size()) ||
        !Random(&session_id, sizeof(session_id)))
      return false;
    session_id >>= 1;
    const bool local_offer = remote_ip == nullptr;
    SipLocalFormats formats;
    if (local_offer) {
      formats = SipLocalFormats::Installed();
      if (!BindPorts(local, false) ||
          !Description('O',
                       SipMediaProposal(formats, local_ip, port_, rtcp_port_,
                                        key.bytes, session_id)))
        return false;
    }
    pollfd init{owner_, POLLIN, 0};
    if (poll(&init, 1, local_offer ? 180000 : 10000) <= 0) return false;
    auto n = recv(owner_, control_.data(), control_.size(), MSG_TRUNC);
    if (n <= 1 || n > ssize_t(control_.size())) return false;
    const bool answer = local_offer && control_[0] == 'A';
    std::string_view sdp(reinterpret_cast<char*>(control_.data() + 1), n - 1);
    std::string peer = remote_ip ? remote_ip : "";
    if (local_offer) {
      const auto split = sdp.find('\n');
      if (split == sdp.npos || split > INET6_ADDRSTRLEN) return false;
      peer.assign(sdp.substr(0, split));
      sdp.remove_prefix(split + 1);
    }
    const bool parsed =
        (answer || control_[0] == 'O') && !peer.contains('\0') &&
        remote.Parse(peer.c_str()) &&
        local.addr.ss_family == remote.addr.ss_family &&
        ParseSipMediaOffer(sdp, peer, &offer_, answer ? &formats : nullptr);
    explicit_bzero(control_.data(), n);
    if (!parsed || (answer && key.bytes == offer_.receive_key)) {
      Send(owner_, 'I');
      return false;
    }
    if (!local_offer && !BindPorts(local, offer_.mux)) return false;
    // A rejected offer has no negotiated send key. Use fresh material when
    // the peer offers media on the delayed-offer retry.
    if (local_offer && !answer && !Random(key.bytes.data(), key.bytes.size()))
      return false;
    remote.Port(offer_.rtp);
    if (connect(rtp_.fd, remote.Ptr(), remote.size)) return false;
    if (offer_.mux) {
      rtcp_.Reset();
    } else {
      remote.Port(offer_.rtcp);
      if (connect(rtcp_.fd, remote.Ptr(), remote.size)) return false;
    }
    audio_.emplace();
    if (!audio_->Prepare(offer_.codec, offer_.dtmf, offer_.transmit, wake_.fd,
                         offer_.receive_codecs)) {
      if (answer || offer_.dtmf.payload < 0) return false;
      offer_.dtmf = {};
      audio_.emplace();
      if (!audio_->Prepare(offer_.codec, offer_.dtmf, offer_.transmit,
                           wake_.fd))
        return false;
    }
    if (!out_.Open(false, key.bytes) || !in_.Open(true, offer_.receive_key))
      return false;
    explicit_bzero(offer_.receive_key.data(), offer_.receive_key.size());
    const bool ready =
        answer ? Send(owner_, 'S')
               : Description('A',
                             SipMediaAnswer(offer_, local_ip, port_, rtcp_port_,
                                            key.bytes, session_id));
    explicit_bzero(key.bytes.data(), key.bytes.size());
    if (!ready) return false;
    const auto start = Clock::now();
    auto hard_deadline = start + std::chrono::hours(1);
    while (Clock::now() < hard_deadline && audio_->Healthy()) {
      pollfd fds[] = {{owner_, POLLIN, 0},
                      {rtp_.fd, POLLIN, 0},
                      {rtcp_.fd, POLLIN, 0},
                      {wake_.fd, POLLIN, 0}};
      const int count = poll(fds, 4, draining_ || outgoing_key_ ? 10 : 250);
      if (count < 0 && errno == EINTR) continue;
      if (count < 0 || fds[0].revents & (POLLHUP | POLLERR | POLLNVAL))
        return false;
      if (!active_ && Clock::now() - start > std::chrono::seconds(35))
        return false;
      if (fds[0].revents & POLLIN) {
        n = recv(owner_, control_.data(), control_.size(), MSG_TRUNC);
        if (n <= 0 || n > ssize_t(control_.size())) return false;
        const auto kind = control_[0];
        if (kind == 'X' && n == 1 && !draining_) {
          if (!active_ || !offer_.transmit) return true;
          draining_ = true;
          end_ = Clock::now() + std::chrono::seconds(2);
          audio_->EndAudio();
        } else if (kind == 'G' && n == 1 && !active_) {
          if (!DiscardEarly(rtp_.fd) ||
              (rtcp_.fd >= 0 && !DiscardEarly(rtcp_.fd)) || !audio_->Start() ||
              !Send(owner_, 'V'))
            return false;
          active_ = true;
          if (outbound) {
            // Signaling owns the connected deadline. Leave time for its BYE
            // receipt and the bounded media drain before forcing child exit.
            hard_deadline = Clock::now() + server::kSipConnectedLifetime +
                            server::kSipByeTimeout + std::chrono::seconds(3);
          }
        } else if (kind == 'K' && active_ && !draining_ && n == 2) {
          const char keypress = static_cast<char>(control_[1]);
          auto number = kDtmfKeys.find(keypress);
          if (number == kDtmfKeys.npos || !offer_.dtmf.Allows(number) ||
              !offer_.transmit) {
            if (!Send(owner_, 'U', {control_.data() + 1, 1})) return false;
          } else if (outgoing_key_ || tones_failed_ ||
                     !audio_->Tone(number, true)) {
            if (!Send(owner_, 'F', {control_.data() + 1, 1})) return false;
          } else {
            outgoing_key_ = control_[1];
            tone_stop_ = Clock::now() + std::chrono::milliseconds(120);
            tone_deadline_ = Clock::now() + std::chrono::seconds(2);
            stop_sent_ = false;
          }
        } else if (kind == 'P' && active_ && !draining_ && n > 1 &&
                   (n - 1) % 2 == 0) {
          if (offer_.transmit &&
              !audio_->Push(SipMediaAudio::kPcm,
                            {control_.data() + 1, size_t(n - 1)}))
            return false;
        } else
          return false;
      }
      for (int i = 1; i <= 2; ++i) {
        if (fds[i].revents & (POLLERR | POLLNVAL)) return false;
        if (fds[i].revents & POLLIN && !Incoming(fds[i].fd, i == 2))
          return false;
      }
      if (fds[3].revents & POLLIN) {
        eventfd_t v;
        eventfd_read(wake_.fd, &v);
      }
      if (outgoing_key_ && !draining_) {
        if (!stop_sent_ && Clock::now() >= tone_stop_) {
          stop_sent_ = true;
          audio_->Tone(kDtmfKeys.find(outgoing_key_), false);
        }
        if (Clock::now() >= tone_deadline_) {
          if (!Send(owner_, 'F', {&outgoing_key_, 1})) return false;
          outgoing_key_ = 0;
          tones_failed_ = true;
        }
      }
      if (active_ && !Output()) return false;
      if (draining_ && audio_->OutputEnded()) return true;
      if (draining_ && Clock::now() > end_) return false;
    }
    return false;
  }

 private:
  bool BindPorts(Address local, bool mux) {
    for (int attempt = 0; attempt < 64; ++attempt) {
      port_ = Bind(&rtp_, local, 0);
      if (port_ < 0) return false;
      if (mux) {
        rtcp_port_ = port_;
        return true;
      }
      if (port_ % 2 || port_ == 65535) continue;
      rtcp_port_ = Bind(&rtcp_, local, port_ + 1);
      if (rtcp_port_ > 0) return true;
    }
    return false;
  }
  bool Description(char type, std::string sdp) {
    const bool sent =
        !sdp.empty() &&
        Send(owner_, type,
             {reinterpret_cast<const unsigned char*>(sdp.data()), sdp.size()});
    explicit_bzero(sdp.data(), sdp.size());
    return sent;
  }
  bool DiscardEarly(int fd) {
    // The owner and UDP sockets can become readable in the same poll. Discard
    // pending pre-confirmation media before admitting the first active packet.
    for (int i = 0; i < 1024; ++i) {
      if (recv(fd, wire_.data(), wire_.size(), MSG_DONTWAIT) < 0)
        return errno == EAGAIN || errno == EWOULDBLOCK;
    }
    return false;
  }
  bool Incoming(int fd, bool rtcp) {
    ssize_t n = recv(fd, wire_.data(), kDatagram, MSG_DONTWAIT | MSG_TRUNC);
    if (n < 0) return errno == EINTR || errno == EAGAIN;
    if (!active_ || draining_ || n < 8 || n > ssize_t(kDatagram) ||
        wire_[0] >> 6 != 2)
      return true;
    if (offer_.mux) rtcp = wire_[1] >= 192 && wire_[1] <= 223;
    const bool dtmf = !rtcp && (wire_[1] & 127) == offer_.dtmf.payload;
    if (!rtcp) {
      const int pt = wire_[1] & 127;
      if (!offer_.receive || n < 12 ||
          (!dtmf && pt != offer_.codec.payload &&
           std::ranges::none_of(offer_.receive_codecs, [pt](const auto& c) {
             return pt == c.payload;
           })))
        return true;
    }
    uint32_t source;
    memcpy(&source, wire_.data() + (rtcp ? 4 : 8), sizeof(source));
    auto& stream =
        dtmf && offer_.dtmf.rate != offer_.codec.rate ? event_source_ : source_;
    if (!rtcp && stream && source != *stream) return true;
    const size_t limit =
        offer_.dtmf.payload >= 0 && offer_.dtmf.rate != offer_.codec.rate ? 2
                                                                          : 1;
    auto peers = std::span(authorized_sources_).first(limit);
    auto slot = std::ranges::find(peers, std::optional<uint32_t>(source));
    if (slot == peers.end())
      slot = std::ranges::find(peers, std::optional<uint32_t>{});
    if (slot == peers.end()) return true;
    int size = n;
    const auto status =
        rtcp ? srtp_unprotect_rtcp(in_.session, wire_.data(), &size)
             : srtp_unprotect(in_.session, wire_.data(), &size);
    if (status != srtp_err_status_ok) return true;
    *slot = source;
    if (!rtcp) stream = source;
    if (dtmf) {
      const auto keys =
          inbound_dtmf_.Receive({wire_.data(), size_t(size)}, offer_.dtmf);
      for (unsigned char key : keys) {
        if (!Send(owner_, 'K', {&key, 1})) return false;
      }
      return audio_->Push(SipMediaAudio::kEvent, {wire_.data(), size_t(size)});
    }
    return audio_->Push(rtcp ? SipMediaAudio::kRtcp : SipMediaAudio::kRtp,
                        {wire_.data(), size_t(size)});
  }
  bool Output() {
    for (int lane = 0; lane < 3; ++lane) {
      for (int i = 0; i < 32; ++i) {
        g_autoptr(GstSample) sample = audio_->Pull(lane);
        if (!sample) break;
        auto* buf = gst_sample_get_buffer(sample);
        const auto bytes = gst_buffer_get_size(buf);
        if (!bytes) continue;
        if (lane == SipMediaAudio::kPcm) {
          if (bytes > control_.size() - 1 || bytes % 2 ||
              gst_buffer_extract(buf, 0, control_.data(), bytes) != bytes ||
              !Send(owner_, 'P', {control_.data(), bytes}))
            return false;
        } else {
          const bool rtcp = lane == SipMediaAudio::kRtcp;
          if (bytes > kDatagram ||
              gst_buffer_extract(buf, 0, wire_.data(), bytes) != bytes)
            return false;
          int n = bytes;
          // The sent receipt belongs to the first end packet actually written
          // to the SRTP socket. Further copies have the same event timestamp.
          std::optional<uint32_t> completed;
          if (!rtcp && bytes == 16 && outgoing_key_ &&
              (wire_[1] & 127) == offer_.dtmf.payload &&
              wire_[12] == kDtmfKeys.find(outgoing_key_) && (wire_[13] & 128)) {
            uint32_t stamp;
            memcpy(&stamp, wire_.data() + 4, sizeof(stamp));
            if (last_sent_ != stamp) completed = stamp;
          }
          const auto status =
              rtcp ? srtp_protect_rtcp(out_.session, wire_.data(), &n)
                   : srtp_protect(out_.session, wire_.data(), &n);
          if (status != srtp_err_status_ok) return false;
          const auto sent = send(rtcp && !offer_.mux ? rtcp_.fd : rtp_.fd,
                                 wire_.data(), n, MSG_NOSIGNAL | MSG_DONTWAIT);
          if (sent != n) return false;
          if (completed) {
            last_sent_ = completed;
            if (!Send(owner_, 'T', {&outgoing_key_, 1})) return false;
            outgoing_key_ = 0;
          }
        }
      }
    }
    return true;
  }
  int owner_, port_ = -1, rtcp_port_ = -1;
  Fd rtp_, rtcp_, wake_;
  SipMediaOffer offer_;
  Crypto in_, out_;
  std::optional<SipMediaAudio> audio_;
  SipDtmfReceiver inbound_dtmf_;
  std::optional<uint32_t> source_, event_source_, last_sent_;
  std::array<std::optional<uint32_t>, 2> authorized_sources_{};
  unsigned char outgoing_key_ = 0;
  bool stop_sent_ = false, tones_failed_ = false;
  Clock::time_point tone_stop_{}, tone_deadline_{};
  bool active_ = false, draining_ = false;
  Clock::time_point end_{};
  alignas(4)
      std::array<unsigned char, kDatagram + SRTP_MAX_TRAILER_LEN + 4> wire_{};
  std::array<unsigned char, kControl> control_{};
};
}  // namespace
}  // namespace q4t::service
int main(int argc, char** argv) {
  if (argc != 4 && !(argc == 5 && std::string_view(argv[4]) == "outbound"))
    return 2;
  if (!q4t::service::LimitLiveMediaWorker()) return 1;
  int fd = -1, type = 0;
  const auto* end = argv[1] + strlen(argv[1]);
  const auto parsed = std::from_chars(argv[1], end, fd);
  sockaddr_storage peer{};
  socklen_t len = sizeof(peer), size = sizeof(type);
  if (parsed.ec != std::errc{} || parsed.ptr != end || fd < 3 ||
      getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size) ||
      type != SOCK_SEQPACKET ||
      getpeername(fd, reinterpret_cast<sockaddr*>(&peer), &len) ||
      peer.ss_family != AF_UNIX || prctl(PR_SET_DUMPABLE, 0) ||
      !gst_init_check(nullptr, nullptr, nullptr) ||
      srtp_init() != srtp_err_status_ok)
    return 2;
  bool ok = false;
  {
    q4t::service::Carrier carrier(fd);
    const bool offer = argc == 4 && std::string_view(argv[3]) == "offer";
    ok = carrier.Run(argv[2], offer ? nullptr : argv[3], offer || argc == 5);
  }
  q4t::service::Send(fd, ok ? 'X' : 'E');
  srtp_shutdown();
  return ok ? 0 : 1;
}
