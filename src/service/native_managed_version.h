// Version decisions never grant a role. The isolated worker persists only
// the Guardian's independently observed faults and confirmed generations.
#pragma once

#include <functional>

#include "native_selection.h"

namespace q4t::service::native::versions {
bool Present(int root);
void Validate(const Json& policy);
Json Advance(const Json& previous, const Json& request,
             const std::string& boot);
void Transition(const Json& prior, const Json& next, const std::string& id);
OwnedFd PinProfile(const profiles::Binding& binding);
OwnedFd PrepareProfile(const profiles::Binding& primary, const Json& fallback,
                       const Json& policy, bool apply, uint64_t* revision);

class Journal {
 public:
  explicit Journal(const profiles::Binding& binding, bool writer = false);
  ~Journal();
  const Json& Current() const;
  void Replay();
  void Clean() const;
  void Commit(const Json& candidate, const std::string& id);

 private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

class Gate {
 public:
  Gate(int root, const std::string& state, const std::string& service,
       const std::string& package, const std::string& manifest,
       const std::string& model, const std::string& writer_cycle = {});
  Json Inspect() const;
  void RequireCycle(const std::string& expected_cycle) const;
  [[nodiscard]] OwnedFd Hold(const std::string& cycle, bool dispatch) const;
  const Json& Registration() const { return registration_; }
  std::string Probe() const { return profiles::Sha(pair_, "probe_sha256"); }
  const Json& Snapshot() const;
  Json Transact(const Json& request, const std::string& boot);
  void Release() { journal_.reset(); }

 private:
  void Verify() const;
  int root_;
  Json binding_, registration_, pair_;
  std::unique_ptr<Journal> journal_;
  std::function<Json()> qualify_;
  profiles::Binding primary_;
  Json fallback_;
  std::string history_;
  size_t count_ = 0;
};
}  // namespace q4t::service::native::versions
