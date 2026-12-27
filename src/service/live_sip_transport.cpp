#include "live_sip_transport.h"

#include <arpa/inet.h>
#include <netdb.h>
#include <openssl/err.h>
#include <openssl/x509v3.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstring>

namespace q4t::service {
namespace {
using namespace std::chrono_literals;
constexpr size_t kPeers = 64, kQueue = 512 * 1024;
short Retry(SSL* tls, int rc) {
  switch (SSL_get_error(tls, rc)) {
    case SSL_ERROR_WANT_READ:
      return POLLIN;
    case SSL_ERROR_WANT_WRITE:
      return POLLOUT;
    default:
      return 0;
  }
}
}  // namespace

SipListener::Channel::~Channel() {
  explicit_bzero(input.data(), input.size());
  for (auto& packet : output)
    explicit_bzero(packet.bytes.data(), packet.bytes.size());
  if (fd >= 0) close(fd);
}
SipListener::~SipListener() {
  if (listener_ >= 0) close(listener_);
}
int SipListener::Start(const std::string& address, int port,
                       const std::string& directory, const std::string& peer) {
  const auto identity = directory + "/agent.pem";
  ctx_.reset(SSL_CTX_new(TLS_server_method()));
  auto* ctx = ctx_.get();
  if (!ctx) return -1;
  SSL_CTX_set_default_passwd_cb(ctx, [](char*, int, int, void*) { return 0; });
  if (!SSL_CTX_set_min_proto_version(ctx, TLS1_2_VERSION) ||
      SSL_CTX_use_certificate_chain_file(ctx, identity.c_str()) != 1 ||
      SSL_CTX_use_PrivateKey_file(ctx, identity.c_str(), SSL_FILETYPE_PEM) !=
          1 ||
      SSL_CTX_check_private_key(ctx) != 1 ||
      SSL_CTX_load_verify_locations(ctx, (directory + "/cafile.pem").c_str(),
                                    nullptr) != 1)
    return -1;
  const auto* leaf = SSL_CTX_get0_certificate(ctx);
  if (!leaf || X509_cmp_current_time(X509_get0_notBefore(leaf)) >= 0 ||
      X509_cmp_current_time(X509_get0_notAfter(leaf)) <= 0)
    return -1;
  SSL_CTX_set_options(
      ctx, SSL_OP_NO_COMPRESSION | SSL_OP_NO_RENEGOTIATION | SSL_OP_NO_TICKET);
  SSL_CTX_set_session_cache_mode(ctx, SSL_SESS_CACHE_OFF);
  SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER | SSL_VERIFY_FAIL_IF_NO_PEER_CERT,
                     nullptr);
  peer_ = peer;
  sockaddr_storage storage{};
  auto* addr = reinterpret_cast<sockaddr*>(&storage);
  auto* v4 = reinterpret_cast<sockaddr_in*>(&storage);
  auto* v6 = reinterpret_cast<sockaddr_in6*>(&storage);
  socklen_t length;
  if (inet_pton(AF_INET, address.c_str(), &v4->sin_addr) == 1) {
    v4->sin_family = AF_INET;
    v4->sin_port = htons(port);
    length = sizeof(*v4);
  } else if (inet_pton(AF_INET6, address.c_str(), &v6->sin6_addr) == 1) {
    v6->sin6_family = AF_INET6;
    v6->sin6_port = htons(port);
    length = sizeof(*v6);
  } else
    return -1;
  listener_ =
      socket(addr->sa_family, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
  const int on = 1;
  if (listener_ < 0 ||
      setsockopt(listener_, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on)) ||
      (addr->sa_family == AF_INET6 &&
       setsockopt(listener_, IPPROTO_IPV6, IPV6_V6ONLY, &on, sizeof(on))) ||
      bind(listener_, addr, length) || listen(listener_, kPeers) ||
      getsockname(listener_, addr, &length))
    return -1;
  return ntohs(addr->sa_family == AF_INET ? v4->sin_port : v6->sin6_port);
}

void SipListener::Accept() {
  sockaddr_storage remote{};
  socklen_t n = sizeof(remote);
  auto* addr = reinterpret_cast<sockaddr*>(&remote);
  const int fd = accept4(listener_, addr, &n, SOCK_NONBLOCK | SOCK_CLOEXEC);
  if (fd < 0) return;
  if (channels_.size() >= kPeers) {
    close(fd);
    return;
  }
  auto& c = channels_[++serial_];
  c.fd = fd;
  char host[NI_MAXHOST]{};
  c.tls.reset(SSL_new(ctx_.get()));
  if (getnameinfo(addr, n, host, sizeof(host), nullptr, 0, NI_NUMERICHOST) ||
      !c.tls || SSL_set_fd(c.tls.get(), fd) != 1) {
    channels_.erase(serial_);
    return;
  }
  c.address = host;
  auto* params = SSL_get0_param(c.tls.get());
  X509_VERIFY_PARAM_set_hostflags(params, X509_CHECK_FLAG_NEVER_CHECK_SUBJECT |
                                              X509_CHECK_FLAG_NO_WILDCARDS);
  in_addr ip{};
  if ((inet_pton(AF_INET, peer_.c_str(), &ip) == 1
           ? X509_VERIFY_PARAM_set1_ip_asc(params, peer_.c_str())
           : SSL_set1_host(c.tls.get(), peer_.c_str())) != 1)
    channels_.erase(serial_);
}

bool SipListener::Channel::Write(Owner* owner) {
  while (!output.empty()) {
    auto& front = output.front().bytes;
    ERR_clear_error();
    const int n = SSL_write(tls.get(), front.data(), front.size());
    if (n <= 0) {
      writing = Retry(tls.get(), n);
      return writing != 0;
    }
    if (size_t(n) != front.size()) return false;
    writing = POLLOUT;
    queued -= front.size();
    explicit_bzero(front.data(), front.size());
    // A remote hangup is acknowledged only once the entire response has
    // been accepted by TLS. A close before this point reports LOST.
    if (owner && !output.front().bye_call.empty())
      owner->ByeWritten(output.front().bye_call);
    output.pop_front();
    sending = Clock::now();
  }
  return true;
}
bool SipListener::Send(uint64_t id, std::string packet, std::string bye_call) {
  auto it = channels_.find(id);
  if (it == channels_.end()) return false;
  auto& c = it->second;
  if (c.failed || c.handshake || packet.size() > kQueue - c.queued ||
      c.output.size() >= 128) {
    c.failed = true;
    return false;
  }
  if (c.output.empty()) c.sending = Clock::now();
  c.queued += packet.size();
  c.output.push_back({std::move(packet), std::move(bye_call)});
  return true;
}
std::string SipListener::Address(uint64_t id) const {
  auto it = channels_.find(id);
  return it == channels_.end() ? "" : it->second.address;
}
bool SipListener::Channel::Expired(bool active) const {
  const auto now = Clock::now();
  return failed || ((!input.empty() || handshake) && now - started >= 10s) ||
         (!output.empty() && now - sending >= 10s) ||
         (!active && now - idle >= 90s);
}
bool SipListener::Channel::Buffered() const {
  return !handshake && reading == POLLIN && SSL_pending(tls.get()) > 0;
}

bool SipListener::Channel::Ready(int events, Owner& owner, uint64_t id) {
  if (events & (POLLNVAL | POLLERR)) return false;
  if (handshake) {
    if (!(events & handshake)) return !(events & POLLHUP);
    ERR_clear_error();
    int rc = SSL_accept(tls.get());
    if (rc != 1) {
      handshake = Retry(tls.get(), rc);
      return handshake != 0;
    }
    if (!SSL_get0_peer_certificate(tls.get()) ||
        SSL_get_verify_result(tls.get()) != X509_V_OK)
      return false;
    handshake = 0;
  }
  if (!output.empty() && (events & writing) && !Write(&owner)) return false;
  if (!(events & reading) && !Buffered()) return !(events & POLLHUP);
  std::array<char, 8192> bytes;
  ERR_clear_error();
  const auto n = SSL_read(tls.get(), bytes.data(), bytes.size());
  if (n <= 0) {
    reading = Retry(tls.get(), n);
    return reading != 0;
  }
  reading = POLLIN;
  idle = Clock::now();
  if (input.empty()) started = idle;
  input.append(bytes.data(), n);
  explicit_bzero(bytes.data(), n);
  size_t consumed = 0;
  auto remaining = std::string_view(input);
  while (!remaining.empty()) {
    if (remaining.starts_with("\r\n")) {
      remaining.remove_prefix(2);
      consumed += 2;
      continue;
    }
    auto length = SipFrameSize(remaining);
    if (!length) return false;
    if (!*length) break;
    auto sip = ParseSip(remaining.substr(0, *length));
    // Ambiguous framing terminates this stream. Once the end of a frame is
    // known, a malformed transaction must not evict the other dialogs.
    if (sip) owner.Receive(id, std::move(*sip));
    if (failed) return false;
    remaining.remove_prefix(*length);
    consumed += *length;
  }
  if (consumed) {
    explicit_bzero(input.data(), consumed);
    input.erase(0, consumed);
    started = idle;
  }
  return true;
}

bool SipListener::Step(Owner& owner, pollfd& control, pollfd& webhook) {
  std::array<pollfd, kPeers + 3> fds{};
  fds[0] = {listener_, POLLIN, 0};
  fds[1] = control;
  fds[2] = webhook;
  size_t i = 3;
  int wait = 100;
  for (auto& [id, c] : channels_) {
    if (c.Buffered() || c.failed) wait = 0;
    short events = c.handshake ? c.handshake : c.reading;
    if (!c.output.empty()) events |= c.writing;
    fds[i++] = {c.fd, events, 0};
  }
  if (poll(fds.data(), i, wait) < 0) return errno == EINTR;
  if (fds[0].revents & (POLLERR | POLLHUP | POLLNVAL)) return false;
  control = fds[1];
  webhook = fds[2];
  i = 3;
  for (auto it = channels_.begin(); it != channels_.end();) {
    auto current = it++;
    auto& [id, c] = *current;
    int events = fds[i++].revents;
    if (c.Expired(owner.Active(id)) || !c.Ready(events, owner, id)) {
      owner.Closed(id);
      channels_.erase(current);
    }
  }
  if (fds[0].revents & POLLIN) Accept();
  return true;
}

void SipListener::Flush() {
  for (auto& [id, c] : channels_)
    if (!c.handshake && !c.failed) c.Write(nullptr);
}
}  // namespace q4t::service
