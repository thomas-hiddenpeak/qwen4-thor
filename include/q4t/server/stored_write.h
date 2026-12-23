// Optional client identity for durable API writes.
#pragma once

#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>

#include "q4t/server/object_store.h"

namespace q4t::server {

struct BinaryAccess;
struct BinaryRead;
struct StateAccess;

// A receipt is created in the same owner-scoped transaction as the mutation.
// It never contains the caller's key or another copy of the message history.
class StoredWrite {
 public:
  static constexpr char kFormat[] = "q4t.stored.write.v1";
  static constexpr int64_t kReceiptSeconds = 24 * 60 * 60;
  static bool ValidReceipt(const io::Json& data);

  // Consume the lookup flag before validation or taking pointers into input.
  ObjectReply Prepare(std::string_view key, std::string_view target,
                      io::Json& input);
  bool Enabled() const { return !key_id_.empty(); }

  // Acquire a private File pin before publishing a Batch or Evals run.
  ObjectReply PinFile(ObjectStore& objects, const BinaryAccess& access,
                      const std::string& id, BinaryRead* read,
                      int pin_seconds = 0) const;

  // An absent key or a missing receipt is distinct from a storage failure.
  std::optional<ObjectReply> Find(ObjectStore& objects,
                                  const StateAccess& access,
                                  std::string_view id = {}) const;
  ObjectRequest Receipt(const StateAccess& access, const std::string& id,
                        std::span<const io::Json> items = {}) const;
  ObjectReply Commit(ObjectStore& objects, const StateAccess& access,
                     ObjectRequest write,
                     std::span<const io::Json> items = {}) const;

 private:
  bool replay_only_ = false;
  std::string key_id_;
  std::string request_sha256_;
};

}  // namespace q4t::server
