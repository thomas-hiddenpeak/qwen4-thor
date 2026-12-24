// The managed q4t-recovery-v1 store is separate from the standalone ledger.
// Only the isolated worker may commit. Validation alone confers no authority.
#pragma once

#include <memory>

#include "native_selection.h"

namespace q4t::service::native::recovery {
void Validate(const Json& state, const std::string& service);
Json Transition(Json state, const Json& request, const profiles::Stamp& stamp);
Json Inspect(const std::string& path, const std::string& service);

class Writer {
 public:
  Writer(const std::string& path, const std::string& service);
  ~Writer();
  const Json& Snapshot() const;
  Json Transact(const Json& request, const profiles::Stamp& stamp);

 private:
  class Store;
  std::unique_ptr<Store> store_;
};
}  // namespace q4t::service::native::recovery
