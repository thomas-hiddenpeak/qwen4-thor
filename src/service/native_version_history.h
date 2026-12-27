// Bounded, immutable registration pools and their last durable outcomes.
#pragma once

#include "native_managed_version.h"
#include "native_registration.h"

namespace q4t::service::native::versions::detail {
struct Record {
  Json intent, checkpoint;
  std::string digest, pool;
};
struct Snapshot {
  Json selected, receipt;
  std::map<std::string, Record> cycles;
  std::map<std::string, std::string> hashes;
  std::set<uint64_t> revisions;
  std::string DigestOf() const {
    std::string data;
    for (const auto& [key, hash] : hashes) data += key + "=" + hash + "\n";
    return Digest(data);
  }
};

inline constexpr auto kBootstrap = "native-version-bootstrap.json";
inline constexpr auto kReceipt = "root-version-transfer.json";
Snapshot History(int root, const Json& binding, const Json& policy,
                 const registration::Request* transfer = nullptr);
void Extends(const Json& prior, const Json& current);
Json Binding(const registration::Bundle& bundle, Json& evidence);
Json ServiceReceipt(const std::string& path, const std::string& hash);
void Acceptance(const Json& receipt, const Json& descriptor,
                const registration::Bundle& bundle);
Json Prepare(const registration::Request& request, const std::string& boot);
Json NewIntent(const registration::Authority& owner, const Json& previous,
               const Json& saved);
void InstallIntent(const registration::Authority& owner, const Json& row,
                   const std::string& pool);
Json Qualify(const Json& reg, const registration::Request& request);
void CheckReceipt(const Snapshot& history, const Json& binding,
                  const Json& head, bool replay);
}  // namespace q4t::service::native::versions::detail

namespace q4t::service::native::versions {
// Held across the STOPPED publication. Selected payloads may differ from
// both published roots. Only an exact retained outcome can cross roots.
class Transfer {
 public:
  Transfer(const registration::Authority& owner, const Json& task,
           const Json& previous, const Json& target, bool complete);
  void CheckUsage(const Json& usage, const Json& core) const;
  Json Source(const Json& policy) const;
  const Json& Target() const { return target_; }
  const Json& Task() const;
  void Save();
  void Commit();
  void Verify() const;

 private:
  const registration::Authority& owner_;
  registration::Journal journal_;
  detail::Snapshot history_;
  Json binding_, receipt_, source_, target_, current_;
  std::string id_;
  void Checkpoint(const Json& value);
  void Repair(const Json& previous, const Json& target, bool complete);
  Json repair_;
  std::string pool_;
};
}  // namespace q4t::service::native::versions
