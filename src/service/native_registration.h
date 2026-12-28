// STOPPED-only operators. All paths are canonical, all identities come from
// trusted operator inputs. No startup, version approval or device authority.
#pragma once

#include <map>
#include <set>
#include <string>

#include "native_deployment.h"

namespace q4t::service::native::registration {
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using profiles::Sha;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
inline constexpr std::string_view kLegacyPrimary =
    "a067ba62d03157c2649dfba91b924dbe25cf7481c45100da048cea62fd7597e2";
inline constexpr std::string_view kLegacyFallback =
    "2dc70533945ec807d8ee7cc9b8dd19832aa54971b815cb093571656c9cc7450a";
inline constexpr std::string_view kRev794 =
    "8b3a4cc195577603d661a3f8b78a3c9469eaf7ec44b830d0d23c23562681431c";
// The only checkpoint eligible for an offline transfer after its original
// weights have been retired. Never a substitute for a runnable fallback.
inline constexpr auto kRev798Primary =
    "a6c06de16cf07c8f95be17a6237f53796f0dcbc95042aa8700e975dfa782280f";
inline constexpr auto kRev798Fallback =
    "eb33e86b81abd4e207155189ce074e8dc0abb4dca692fb090a55f68d22b977ea";
inline constexpr auto kRev798Approval =
    "e8f8babe1381937e438ac129cab48a3a677d12c5ccc8e837f97dfa184ec4fcc9";
inline constexpr auto kInvalid = "invalid managed registration";
inline constexpr auto kChanged = "managed registration identity changed";
inline constexpr auto kConflict = "managed transaction conflict";
inline constexpr auto kOperation = "native-deployment.pending";
inline constexpr auto kSync = "managed write uncertain, retry exact request";

Json Execute(const std::string& action,
             const std::map<std::string, std::string>& options, int lease);

Json List(std::initializer_list<Json> values = {});
void Set(Json& object, const char* key, Json value);
bool Same(const Json& a, const Json& b);
std::string Transaction(const std::string& request, std::string_view phase);
Json Identity(int fd);
bool Exists(int fd, const std::string& name);
OwnedFd Child(int fd, const std::string& name, bool create);
std::set<std::string> Names(int fd, size_t limit);
Json ReadJson(int fd, const std::string& name);
Json ReadOnly(int fd, const std::string& name, size_t limit,
              std::string& digest);
std::string File(const std::string& path, const std::string& hash,
                 bool executable = false);
Json Decode(const std::string& data);
void Sync(int fd);
// Only byte-identical prefixes may be completed. Never overwrite a different
// immutable object. A replacement must name the exact old JSON object.
void Persist(int dir, const std::string& name, const std::string& data,
             const Json* old = nullptr, bool executable = false);
void Link(int dir, const std::string& name, const std::string& target,
          const std::string& previous = {});
void CheckLink(int dir, const std::string& name, const std::string& target);

struct Request {
  std::string state, service, package, manifest, model, id;
  std::string root, expected, release, release_hash, rollback;
  std::string cycle, target_cycle;
  std::string fallback, fallback_manifest, fallback_release, fallback_hash;
  std::string plan, operation;
  std::string retire;
  bool first = false, repair = false, replay = false, offline = false;
  Json offline_models{};
  uint64_t version_revision = 0;
  uint64_t revision = 0;
};
struct Bundle {
  Json bindings, manifest, engine, access, limits;
  std::string digest, capabilities;
  unsigned interruption = 0;
  bool retired = false;
  Bundle(const Request& request, const Json& desc);
  void Compatible(const Bundle& next, bool stopped_transfer = false) const;
  void Clients(const Json& keys, const Json& quotas) const;
};

class Authority {
 public:
  Authority(const Request& request, int lease, bool initial);
  void Verify() const;
  Json Binding() const;
  // The v28 publication intent does not include the fallback receipt or
  // repair revision. Pin all operator inputs until the last durable check.
  void BeginOperation() const;
  void FinishOperation() const;
  Json Operation() const;
  int Root() const { return state_.Get(); }
  const Request& req;

 private:
  OwnedFd state_;
  std::map<std::string, OwnedFd> locks_;
  int lease_;
  std::string path_;
};

enum class Kind {
  Access,
  Limits,
  Usage,
  Outer,
  Selection,
  Version,
  Deployment,
  Publication
};
// Construct only with the service writer barriers held. Readers must never
// accept an unfinished publication or reconcile a pending selection.
class Journal {
 public:
  static void Seed(const Authority& owner, Kind kind, const Json& policy,
                   bool create);
  Journal(const Authority& owner, Kind kind);
  ~Journal();
  Json Current() const;
  // Only a complete, valid successor can be replayed without an operator
  // request to reconstruct its prefix.
  Json Pending() const;
  void Clean() const;
  void CheckCommit(const Json& candidate, const std::string& id) const;
  void Commit(const Json& candidate, const std::string& id);
  bool Last(const std::string& id) const;
  void Agree(const Journal& publication) const;

 private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

// Validate the journal at a prepare/finish boundary. Only the stopped
// operator may examine a non-stable state.
Json Rebind(const Json& policy, const Json& source, const Json& target);
void ValidatePhase(const Json& value, const std::string& service,
                   bool publication);
void CheckInitial(const Authority& owner, const Json& descriptor);
Json Register(const Authority& owner, const Bundle& bundle);
Json QualifyRelease(const std::map<std::string, std::string>& options);
Json AutomaticPermit(const Bundle& from, const Bundle& to);
Json ReplayVersion(const Authority& owner, const Bundle& bundle);
Json Capacity(const Authority& owner, const std::string& action);
Json Publish(const Authority& owner, const Bundle& target);
}  // namespace q4t::service::native::registration
