#include "live_sip_tls.h"

#include <netdb.h>
#include <openssl/err.h>
#include <openssl/x509v3.h>
#include <poll.h>
#include <unistd.h>

#include <cerrno>
#include <memory>

#include "q4t/service/public_address.h"

namespace q4t::service {
namespace {
using Clock = std::chrono::steady_clock;
bool Wait(int fd, short events, Clock::time_point until) {
  while (Clock::now() < until) {
    const auto left =
        std::chrono::ceil<std::chrono::milliseconds>(until - Clock::now());
    pollfd p{fd, events, 0};
    const int n = poll(&p, 1, static_cast<int>(left.count()));
    if (n < 0 && errno == EINTR) continue;
    return n == 1 && (p.revents & events);
  }
  return false;
}
short Want(SSL* tls, int result) {
  const int error = SSL_get_error(tls, result);
  if (error == SSL_ERROR_WANT_READ) return POLLIN;
  if (error == SSL_ERROR_WANT_WRITE) return POLLOUT;
  return 0;
}
}  // namespace

SipCarrierTls::~SipCarrierTls() {
  SSL_free(tls_);
  SSL_CTX_free(ctx_);
  if (fd_ >= 0) close(fd_);
}

bool SipCarrierTls::Connect(const std::string& host, int port, Deadline until) {
  if (fd_ >= 0 || ctx_ || host.empty() || port < 1 || port > 65535)
    return false;
  addrinfo hints{}, *raw = nullptr;
  hints.ai_socktype = SOCK_STREAM;
  hints.ai_protocol = IPPROTO_TCP;
  hints.ai_flags = AI_NUMERICSERV;
  // An absolute DNS name prevents search-domain expansion. The original
  // host still supplies TLS SNI and certificate identity.
  const bool literal = ingress::Address::Parse(host).family != AF_UNSPEC;
  auto name = literal ? host : host + ".";
  if (getaddrinfo(name.c_str(), std::to_string(port).c_str(), &hints, &raw))
    return false;
  std::unique_ptr<addrinfo, decltype(&freeaddrinfo)> addresses(raw,
                                                               freeaddrinfo);
  size_t count = 0;
  for (auto* ai = raw; ai; ai = ai->ai_next) {
    sockaddr_storage peer{};
    if (++count > 64 || !ai->ai_addr || ai->ai_addrlen > sizeof(peer))
      return false;
    memcpy(&peer, ai->ai_addr, ai->ai_addrlen);
    if (!PublicNetworkAddress(ingress::Address::Peer(peer, ai->ai_addrlen)))
      return false;
  }
  for (auto* ai = raw; ai && Clock::now() < until; ai = ai->ai_next) {
    fd_ = socket(ai->ai_family, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC,
                 IPPROTO_TCP);
    if (fd_ < 0) continue;
    int error = 0;
    socklen_t n = sizeof(error);
    if (connect(fd_, ai->ai_addr, ai->ai_addrlen) == 0 ||
        (errno == EINPROGRESS && Wait(fd_, POLLOUT, until) &&
         getsockopt(fd_, SOL_SOCKET, SO_ERROR, &error, &n) == 0 && !error))
      break;
    close(fd_);
    fd_ = -1;
  }
  if (fd_ < 0) return false;
  sockaddr_storage self{};
  socklen_t length = sizeof(self);
  char address[NI_MAXHOST], service[NI_MAXSERV];
  if (getsockname(fd_, reinterpret_cast<sockaddr*>(&self), &length) ||
      getnameinfo(reinterpret_cast<sockaddr*>(&self), length, address,
                  sizeof(address), service, sizeof(service),
                  NI_NUMERICHOST | NI_NUMERICSERV))
    return false;
  local_ = address;
  local_port_ = self.ss_family == AF_INET
                    ? ntohs(reinterpret_cast<sockaddr_in*>(&self)->sin_port)
                    : ntohs(reinterpret_cast<sockaddr_in6*>(&self)->sin6_port);
  ctx_ = SSL_CTX_new(TLS_client_method());
  if (!ctx_ || !SSL_CTX_set_min_proto_version(ctx_, TLS1_2_VERSION) ||
      !SSL_CTX_set_default_verify_paths(ctx_))
    return false;
  SSL_CTX_set_options(ctx_, SSL_OP_NO_COMPRESSION | SSL_OP_NO_RENEGOTIATION);
  SSL_CTX_set_verify(ctx_, SSL_VERIFY_PEER, nullptr);
  tls_ = SSL_new(ctx_);
  if (!tls_ || SSL_set_fd(tls_, fd_) != 1) return false;
  SSL_set_hostflags(tls_, X509_CHECK_FLAG_NO_PARTIAL_WILDCARDS);
  if (literal) {
    if (X509_VERIFY_PARAM_set1_ip_asc(SSL_get0_param(tls_), host.c_str()) != 1)
      return false;
  } else if (SSL_set_tlsext_host_name(tls_, host.c_str()) != 1 ||
             SSL_set1_host(tls_, host.c_str()) != 1) {
    return false;
  }
  while (Clock::now() < until) {
    ERR_clear_error();
    int result = SSL_connect(tls_);
    if (result == 1) {
      read_events_ = POLLIN;
      return SSL_get_verify_result(tls_) == X509_V_OK;
    }
    const auto events = Want(tls_, result);
    if (!events || !Wait(fd_, events, until)) return false;
  }
  return false;
}

bool SipCarrierTls::Write(std::string_view bytes, Deadline until) {
  while (!bytes.empty() && Clock::now() < until) {
    size_t n = 0;
    ERR_clear_error();
    const int result = SSL_write_ex(tls_, bytes.data(), bytes.size(), &n);
    if (result == 1 && n > 0) {
      bytes.remove_prefix(n);
    } else {
      const auto events = Want(tls_, result);
      if (!events || !Wait(fd_, events, until)) return false;
    }
  }
  return bytes.empty();
}

int SipCarrierTls::Read(char* buffer, size_t capacity) {
  size_t n = 0;
  ERR_clear_error();
  const int result = SSL_read_ex(tls_, buffer, capacity, &n);
  if (result == 1) {
    read_events_ = POLLIN;
    return static_cast<int>(n);
  }
  read_events_ = Want(tls_, result);
  return read_events_ ? 0 : -1;
}
}  // namespace q4t::service
