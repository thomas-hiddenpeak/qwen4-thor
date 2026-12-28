#pragma once

#include <openssl/ssl.h>

#include <chrono>
#include <string>
#include <string_view>

namespace q4t::service {
// Used only in the isolated telephone worker. One verified TLS connection
// carries all signaling for a dialog, including replies to inbound requests.
class SipCarrierTls {
 public:
  using Deadline = std::chrono::steady_clock::time_point;
  ~SipCarrierTls();
  SipCarrierTls() = default;
  SipCarrierTls(const SipCarrierTls&) = delete;
  SipCarrierTls& operator=(const SipCarrierTls&) = delete;
  bool Connect(const std::string& host, int port, Deadline until);
  bool Write(std::string_view bytes, Deadline until);
  // Positive bytes, zero for retry, negative for a closed or failed stream.
  int Read(char* buffer, size_t capacity);
  int Fd() const { return fd_; }
  short ReadEvents() const { return read_events_; }
  bool Buffered() const { return tls_ && SSL_pending(tls_) > 0; }
  const std::string& LocalAddress() const { return local_; }
  int LocalPort() const { return local_port_; }

 private:
  int fd_ = -1, local_port_ = 0;
  short read_events_ = 0;
  SSL_CTX* ctx_ = nullptr;
  SSL* tls_ = nullptr;
  std::string local_;
};
}  // namespace q4t::service
