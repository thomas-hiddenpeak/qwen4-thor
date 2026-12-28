// A managed generation needs both policy installation and usage recovery.
// This coordinator has no model launch, restart, stop or routing authority.
#pragma once

#include "native_managed_limits.h"
#include "native_usage_handoff.h"

namespace q4t::service::native::managed_limits {
struct Migration {
  Json aligned, legacy;
};

class Admission {
 public:
  Admission(const std::string& path, const std::string& service, int root);
  // After the private self-check, supply the exact ManagedModel::PolicyBytes
  // used for launch and the unchanged Guardian quota deadline. Saved
  // masked v4/v3 policies must match the corresponding durable receipts.
  void Attach(uint64_t generation, ProcessIdentity owner,
              const std::string& bootstrap, uint64_t not_before, uint64_t now,
              Migration migration = {});
  void Step(uint64_t now, bool allow_start = true) noexcept;
  bool Ready() const { return admitted_ && usage_.Ready(); }
  bool Exact() const { return admitted_ && usage_.Exact(); }
  // Fresh publication is distinct from the continuing enforcement of the
  // last accepted policy during a reader or administrator outage.
  bool Current() const;
  std::string Receipt() const { return Exact() ? usage_.Receipt() : ""; }
  bool Freeze();
  bool Sealed() const { return usage_.Sealed(); }
  bool Detach();

 private:
  using Policy = server::GatewayClientPolicy;
  bool Alive() const;
  void Read(bool allow_start);
  void Publish();
  void Reply(const Json& reply);
  profiles::Runtime reader_;
  managed_usage::Handoff usage_;
  Settings settings_;
  ProcessIdentity owner_;
  OwnedFd process_, socket_;
  Policy bootstrap_, seen_, active_, pending_;
  Migration supplied_, retained_;
  Json origin_;
  uint64_t read_floor_ = 0;
  bool crossed_ = false;
  std::string desired_bytes_, desired_digest_, desired_hash_;
  uint64_t generation_ = 0, now_ = 0, gate_ = 0, read_at_ = 0;
  uint64_t poll_at_ = 0, deadline_ = 0, observed_at_ = 0;
  bool fresh_ = false, publishing_ = false, attached_ = false;
  bool admitted_ = false, draining_ = false, retired_ = true;
};
}  // namespace q4t::service::native::managed_limits
