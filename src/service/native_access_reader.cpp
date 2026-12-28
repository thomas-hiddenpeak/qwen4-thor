#include "native_access_reader.h"

#include "native_limits.h"

namespace q4t::service::ingress {
using native::Check;
void AccessReader::Initialize(const native::Settings& settings,
                              AccessPolicy bootstrap, ClientAccess& access) {
  if (settings.access_id.empty()) {
    Check(access.Configure(std::move(bootstrap)).ok(), "bad fixed access");
    return;
  }
  reader_.Watch(settings);
  auto current = native::ReadAccess(settings);
  if (current.clients.size() > bootstrap.clients.size())
    native::CheckLimitSlots(settings, current.clients, false);
  Check(current.clients.size() >= bootstrap.clients.size(),
        "access slot mismatch");
  for (size_t i = 0; i < bootstrap.clients.size(); ++i) {
    const auto& origin = bootstrap.clients[i];
    const auto key = current.key_owners.find(origin.key_sha256.front());
    Check(origin.id == current.clients[i].id &&
              key != current.key_owners.end() && key->second == origin.id,
          "access owner changed");
  }
  Check((current.revision ||
         AccessPolicyDigest(current) == AccessPolicyDigest(bootstrap)) &&
            access.Configure(std::move(current)).ok(),
        "invalid access bootstrap");
}

void AccessReader::Step(const native::Settings& s, ClientAccess& access) {
  if (s.access_id.empty()) return;
  const auto bytes = reader_.Poll(s);
  if (bytes.empty()) return;
  AccessPolicy next;
  if (!ParseAccessPolicy(bytes, &next).ok()) return;
  const auto actual = access.Describe();
  const auto revision = native::Integer(actual, "revision");
  if (next.revision > revision &&
      (s.managed_limits ||
       next.clients.size() == native::Integer(actual, "clients")))
    access.Synchronize(std::move(next), revision);
}
}  // namespace q4t::service::ingress
