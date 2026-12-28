// Private, request-scoped reconciliation of Files, Uploads and Upload Parts.
#pragma once

#include "q4t/server/binary_store.h"
#include "q4t/server/stored_write.h"
#include "q4t/trace/sha256.h"

namespace q4t::server {
class FileWrite {
 public:
  FileWrite(ObjectStore& objects, const BinaryAccess& access,
            std::string_view key, bool lookup)
      : objects_(objects), access_(access), key_(key), lookup_(lookup) {}

  // Probe BEFORE staging. A retry must still parse and hash the full form,
  // but must not depend on spare space for a second copy of the file.
  ObjectReply BeginMultipart(uint64_t max_bytes);
  bool LookupOnly() const { return lookup_; }
  Status Add(std::string_view data);
  uint64_t Bytes() const { return hash_->bytes(); }

  // Called only after framing, with the semantic metadata (no MIME boundary).
  ObjectReply Bind(std::string_view path, io::Json& fields);
  std::optional<ObjectReply> Replay() const;
  ObjectRequest Receipt(const std::string& id) const;
  ObjectReply Commit(ObjectRequest root) const;

 private:
  ObjectStore& objects_;
  const BinaryAccess& access_;
  std::string key_, path_;
  bool lookup_;
  std::optional<trace::Sha256Stream> hash_;
  StoredWrite write_;
};
}  // namespace q4t::server
