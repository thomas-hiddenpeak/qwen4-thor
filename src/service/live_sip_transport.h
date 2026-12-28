#pragma once

#include <openssl/ssl.h>
#include <poll.h>

#include <chrono>
#include <cstdint>
#include <deque>
#include <map>
#include <memory>
#include <string>
#include <string_view>

#include "live_sip_invite.h"

namespace q4t::service {

// The listener never resolves a SIP address or initiates a connection.
// IDs are per accept, independent of kernel descriptor reuse.
class SipListener {
 public:
  class Owner {
   public:
    virtual void Receive(uint64_t id, SipMessage message) = 0;
    virtual void ByeWritten(const std::string& call) = 0;
    virtual void Closed(uint64_t id) = 0;
    virtual bool Active(uint64_t id) const = 0;

   protected:
    ~Owner() = default;
  };

  ~SipListener();
  int Start(const std::string& address, int port, const std::string& directory,
            const std::string& peer);
  bool Step(Owner& owner, pollfd& control, pollfd& webhook);
  bool Send(uint64_t id, std::string packet, std::string bye_call = {});
  std::string Address(uint64_t id) const;
  void Flush();

 private:
  using Clock = std::chrono::steady_clock;
  struct Channel {
    int fd = -1;
    std::unique_ptr<SSL, decltype(&SSL_free)> tls{nullptr, SSL_free};
    std::string address, input;
    struct Pending {
      std::string bytes, bye_call;
    };
    std::deque<Pending> output;
    size_t queued = 0;
    short handshake = POLLIN;
    short writing = POLLOUT;
    short reading = POLLIN;
    bool failed = false;
    Clock::time_point idle = Clock::now(), started = idle, sending = idle;
    ~Channel();
    bool Write(Owner* owner);
    bool Ready(int events, Owner& owner, uint64_t id);
    bool Expired(bool active) const;
    bool Buffered() const;
  };
  void Accept();
  int listener_ = -1;
  std::unique_ptr<SSL_CTX, decltype(&SSL_CTX_free)> ctx_{nullptr, SSL_CTX_free};
  std::string peer_;
  uint64_t serial_ = 0;
  std::map<uint64_t, Channel> channels_;
};
}  // namespace q4t::service
