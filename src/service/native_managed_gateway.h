// Per-installation v28 gateway parent. The single-threaded Guardian child
// owns the publication loop. Backend approval is checked on every request.
#pragma once

#include <functional>
#include <memory>

#include "native_profile_runtime.h"
#include "q4t/service/ingress_transport.h"

namespace q4t::service::native::managed_access {
class Gateway {
 public:
  // Decide must return a fresh, authorized model binding for this client
  // and lane, or a refusal. Access alone never grants backend authority.
  using Decide = std::function<ingress::Decision(const std::string&, bool)>;
  Gateway(const std::string& path, const std::string& service, int root,
          std::string address, ingress::AccessPolicy bootstrap);
  void Attach(ProcessIdentity child);
  void Step(uint64_t now, const Decide& decide,
            bool allow_start = true) noexcept;
  bool Installed() const;
  bool Current() const;
  bool Detach();

 private:
  struct Policy {
    ingress::AccessPolicy access;
    std::string raw, summary, hash;
  };
  struct Request {
    OwnedFd fd;
    uint64_t deadline = 0;
  };
  bool Alive() const;
  void Read(bool allow_start);
  void Publish();
  void Reply(const Json& response);
  void Route(const Decide& decide);
  void Accept();

  profiles::Runtime reader_;
  const std::string address_;
  OwnedFd listener_, child_, socket_;
  ProcessIdentity owner_;
  std::array<Request, 8> requests_;
  std::shared_ptr<const Policy> latest_, active_, pending_;
  uint64_t now_ = 0, read_at_ = 0, poll_at_ = 0, deadline_ = 0, observed_ = 0;
  uint64_t retire_at_ = 0, query_at_ = 0;
  size_t offset_ = 0;
  bool sending_ = false, fresh_ = false, live_ = false, retired_ = true;
};
}  // namespace q4t::service::native::managed_access
