// Optional client identity for stored Chat and Conversations mutations.
#pragma once

#include <optional>
#include <span>
#include <string>
#include <string_view>

#include "q4t/server/object_store.h"

namespace q4t::server {

struct StateAccess;

// A receipt is created in the same owner-scoped transaction as the mutation.
// It never contains the caller's key or another copy of the message history.
class StoredWrite {
 public:
  ObjectReply Prepare(std::string_view key, std::string_view target,
                      const io::Json& input);
  bool Enabled() const { return !key_id_.empty(); }

  // An absent key or a missing receipt is distinct from a storage failure.
  std::optional<ObjectReply> Find(ObjectStore& objects,
                                  const StateAccess& access,
                                  std::string_view id = {}) const;
  ObjectRequest Receipt(const StateAccess& access, const std::string& id,
                        std::span<const io::Json> items = {}) const;
  ObjectReply Commit(ObjectStore& objects, const StateAccess& access,
                     ObjectRequest write) const;

 private:
  std::string key_id_;
  std::string request_sha256_;
};

}  // namespace q4t::server
