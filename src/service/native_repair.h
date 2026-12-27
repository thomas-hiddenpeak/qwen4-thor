// A stable publication must agree with the running-state journals before
// issuing a first recovery cycle or moving explicitly retired records.
#pragma once

#include "native_recovery.h"
#include "native_version_history.h"

namespace q4t::service::native::registration {
class Stopped {
 public:
  explicit Stopped(const Authority& owner);
  void Verify() const;
  const Authority& owner;
  recovery::Writer writer;
  Journal outer, keys, limits, usage, selection, deployment, publication;
  Json desc, current;
};

// Publish a complete immutable control file with no visible partial bytes.
void Create(int dir, const std::string& name, const Json& value);
}  // namespace q4t::service::native::registration
