#pragma once

#include "native_access_reader.h"
#include "native_ingress.h"
#include "q4t/service/ingress_transport.h"

namespace q4t::service::ingress {

// The existing ingress owns the listening socket. Only Guardian can supply
// a live, admitted model binding to this gateway generation.
class ManagedGateway {
 public:
  explicit ManagedGateway(const std::string& directory);
  const Config& Profile() const { return input_.config; }
  void Configure(AccessPolicy initial, ClientAccess& access) {
    reader_.Initialize(settings_, std::move(initial), access);
  }
  void UpdateAccess(ClientAccess& access) { reader_.Step(settings_, access); }
  void Ready();
  void Step(bool credentials_valid);
  Decision Admit(std::string_view client, bool control) const;

 private:
  void Event(const char* name, uint64_t generation = 0);
  io::Json Snapshot() const;
  uint64_t Verify(const io::Json& state) const;
  native::Settings settings_;
  AccessReader reader_;
  ProcessIdentity guardian_;
  uint64_t generation_ = 0, sequence_ = 0;
  uint64_t verified_generation_ = 0;  // Main loop only.
  int fd_ = -1;
  native::Ingress input_;
  Clock::time_point next_{};
};
}  // namespace q4t::service::ingress
