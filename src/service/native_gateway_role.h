// Private v28 gateway actor. Only the Guardian can authorize a request.
// The actor has no lease, model grant or model process signalling method.
#pragma once

#include "native_ingress.h"
#include "native_managed_gateway.h"
#include "native_managed_limits.h"

namespace q4t::service::native::gateway {
struct Plan {
  std::string service, state, directory, engine, protocol, input;
  Ingress entry;
  ingress::AccessPolicy bootstrap;
  server::GatewayClientPolicy clients;
  Json backend, primary, light;
  std::string primary_sha, light_sha;
  OwnedFd root, run, executable;
};

// Decode approved bytes before the launcher publishes them. Actors read
// the file through ReadPlan with a digest pinned by the launch owner.
Plan CompilePlan(const std::string& directory, const std::string& raw,
                 const std::string& service, ProcessIdentity self,
                 uint64_t generation);
std::string ReadInput(int run, const std::string& digest);
Plan ReadPlan(const std::string& file, const std::string& digest,
              const std::string& service, ProcessIdentity self,
              uint64_t generation);

// One bounded response from the pinned loopback service. Health peers
// may omit a media type. A paid POST must also read the final EOF.
class Response {
 public:
  // Only the managed health reader can interpret a complete HTTP 503.
  void Append(std::string_view piece, size_t limit, bool health = false);
  bool Unavailable() const { return data_.starts_with("HTTP/1.1 503 "); }
  bool Complete() const;
  Json Parse(bool require_type) const;

 private:
  std::string data_, type_;
  size_t offset_ = 0, bytes_ = 0;
};

bool OwnsListener(pid_t pid, const std::string& host, int port,
                  uint64_t deadline = 0);
void Probe(const Plan& plan, ProcessIdentity owner, const Json& binding,
           const char*& reason);

class Authority {
 public:
  Authority(const Plan& plan, ProcessIdentity parent, ProcessIdentity self,
            uint64_t generation, int channel);
  void Event(const std::string& name, const char* reason = nullptr);
  void Step(bool open);
  ingress::Decision Request(const std::string& client, bool control);

 private:
  Json Snapshot() const;
  bool Matches(const Json& state) const;
  void Reset();
  void Verify(const Json& state, const char*& reason);
  bool ObserveClients();
  const Plan& plan_;
  ProcessIdentity parent_, self_, owner_;
  uint64_t gateway_, sequence_ = 0, observed_ = 0, model_ = 0;
  int channel_;
  Settings settings_;
  std::string boot_, key_, token_hash_, content_, bootstrap_hash_;
  OwnedFd process_, admin_;
  uint64_t deadline_ = 0, retry_ = 0;
  std::vector<std::string> clients_;
  size_t eligible_ = 0;
  uint64_t revision_ = 0;
  bool verified_ = false, conflict_ = false;
};

int Run(const std::string& parent_sha, const std::string& digest,
        const std::string& file);
}  // namespace q4t::service::native::gateway
