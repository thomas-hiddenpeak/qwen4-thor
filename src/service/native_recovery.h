// The managed q4t-recovery-v1 store is separate from the standalone ledger.
// Only the isolated worker may commit. Validation alone confers no authority.
#pragma once

#include <memory>
#include <stdexcept>

#include "native_selection.h"

namespace q4t::service::native::recovery {
// Only a contended nonblocking journal flock is safe to wait for. Keep
// malformed identities, I/O errors and uncertain commits distinguishable.
class JournalBusy final : public std::runtime_error {
 public:
  using std::runtime_error::runtime_error;
};

OwnedFd StateRoot(const std::string& path);
void Validate(const Json& state, const std::string& service);
Json Transition(Json state, const Json& request, const profiles::Stamp& stamp);
Json Inspect(const std::string& path, const std::string& service,
             int pinned_root = -1);

// A stopped operator must never finish an unrelated ledger write.
enum class RecoveryMode { kRestore, kExistingManaged, kCleanManaged };

class Writer {
 public:
  Writer(const std::string& path, const std::string& service,
         int pinned_root = -1, RecoveryMode mode = RecoveryMode::kRestore);
  ~Writer();
  const Json& Snapshot() const;
  // Revalidate the locked identity and the v2 fence on the same writer.
  const Json& ManagedSnapshot() const;
  Json Transact(const Json& request, const profiles::Stamp& stamp);

 private:
  class Store;
  std::unique_ptr<Store> store_;
};
}  // namespace q4t::service::native::recovery
