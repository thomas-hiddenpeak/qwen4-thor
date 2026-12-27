// A read lease cannot grant a role start, change the selected payload or
// replenish a repair budget. Only the owner holds it across dispatches.
#pragma once

#include "native_selection.h"

namespace q4t::service::native::versions {
bool Present(int root);
void Validate(const Json& policy);

class Journal {
 public:
  explicit Journal(const profiles::Binding& binding);
  ~Journal();
  const Json& Current() const;

 private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

class Gate {
 public:
  Gate(int root, const std::string& state, const std::string& service,
       const std::string& package, const std::string& manifest,
       const std::string& model);
  Json Inspect() const;
  void RequirePrimary(const std::string& expected_cycle) const;

 private:
  void Verify() const;
  int root_;
  Json binding_;
  std::unique_ptr<Journal> journal_;
  std::string history_;
  size_t count_ = 0;
};
}  // namespace q4t::service::native::versions
