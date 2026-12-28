// Private, qualified recovery decisions. Nothing here grants a model start.
// Only the offline inspector is exposed to operators. The journal writer is
// for an owned, isolated I/O process, separate from live model supervision.
#pragma once

#include <sys/stat.h>

#include <memory>
#include <optional>

#include "native_state.h"

namespace q4t::service::native::profiles {
const Json& Member(const Json& j, const char* key);
std::string Sha(const Json& j, const char* key);
std::string Canonical(const Json& value);
bool Flag(const Json& value, const char* key);
Json ModelCapacity(Json capacity);
Json ModelSettings(const Json& settings, const Json& identity,
                   const Json& placement);
void Configuration(Json capacity, const Json& observed, bool primary);
uint64_t Memory(const Json& memory, const Json& capacity);
void Environment(const Json& env);
void VerifyFile(int fd, const struct stat& start, const std::string& sha,
                size_t limit, std::string* raw);
void VerifyImage(int fd, const struct stat& start, const std::string& sha);
void Policy(const Json& configuration);
OwnedFd Directory(const std::string& path);
bool SameFile(const struct stat& a, const struct stat& b);

struct Stamp {
  std::string boot;
  uint64_t ns;
};
void ValidatePolicy(const Json& value);
void CheckBindings(const Json& value, const Json& bindings);
std::string LaunchProfile(const Json& value);
Json Resume(Json value, const Stamp& stamp);
Json Prepare(Json value, const Stamp& stamp, const std::string& target,
             const std::string& reason, const std::string& request_id,
             uint64_t generation);
Json Finish(Json value, const Stamp& stamp, uint64_t generation,
            const std::string& capacity);
void CheckTransition(const Json& previous, const Json& next);

struct Sample {
  uint64_t total = 0, available = 0, ns = 0;
};
struct Floors {
  uint64_t total = 0, primary = 0, light = 0;
  // Allow for memory consumed between preflight and before_allocations.
  uint64_t bootstrap = 0;
};
struct Decision {
  bool ready;
  std::string target, reason;
};
Decision Cold(const Json& policy, const Json& bindings, Sample observation,
              Floors measured, bool memory_fault);
class Detector {
 public:
  Detector(const Json& policy, const Json& bindings);
  // A missing sample includes an unready model or a failed observation.
  std::optional<Decision> Assess(const std::string& selected,
                                 std::optional<Sample> sample, uint64_t now);

 private:
  uint64_t low_, high_, pressure_, recovery_;
  std::optional<uint64_t> last_, since_;
  std::string direction_;
};

struct Binding {
  std::string directory, service_id;
  Json profiles;  // From VerifyProfiles, never inferred from the journal.
  // Borrowed during a synchronous operation. Runtime duplicates it before
  // starting any helpers, so a replacement cannot reuse the original inode.
  int pinned_root = -1;
};
Json Inspect(const Binding& binding);

// Short read lease for one attempt. Never keep it across supervision ticks
// or a deferred launch. The caller retains the pinned root.
class SelectionLease {
 public:
  explicit SelectionLease(Binding binding);
  ~SelectionLease();
  const Json& Current() const;
  std::string Capacity(const Json& expected, uint64_t generation,
                       const Decision& decision) const;

 private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};
// Exact retry of a lost reply returns the current policy, even if another
// transaction has already advanced it. Reopen after every failed operation.
Json Execute(const Binding& binding, const Json& request);
}  // namespace q4t::service::native::profiles
