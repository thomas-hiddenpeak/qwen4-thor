// Read the private gateway.json approved for this run by the Guardian.
// Qualification of the complete release pair remains a launcher obligation.
#include "native_gateway_role.h"

#include <fcntl.h>
#include <unistd.h>

#include <algorithm>
#include <filesystem>
#include <set>

#include "native_access.h"
#include "native_recovery.h"

namespace q4t::service::native::gateway {
namespace {
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using profiles::Sha;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kInvalid = "invalid managed gateway plan";

void Default(Json& policy, const char* name, Json value) {
  if (!policy.Has(name)) policy.object.emplace_back(name, std::move(value));
}

Json Policy(Json policy) {
  const auto version = Integer(policy, "version");
  Default(policy, "per_client_inflight", Unsigned(2));
  Default(policy, "global_inflight", Unsigned(8));
  Default(policy, "per_client_rps", Unsigned(5));
  Default(policy, "burst", Unsigned(10));
  Default(policy, "body_bytes", Unsigned(16 * 1024 * 1024));
  Default(policy, "upstream_idle_seconds", Unsigned(1300));
  if (version >= 3) Default(policy, "cors", {});
  if (version >= 4) {
    Default(policy, "http", Object({}));
    for (auto& [key, value] : policy.object) {
      if (key != "http") continue;
      Check(value.IsObject(), kInvalid);
      Default(value, "keep_alive_requests", Unsigned(100));
      Default(value, "keep_alive_idle_seconds", Unsigned(5));
      Default(value, "request_timeout_seconds", Unsigned(10));
      Default(value, "path_prefix", String(""));
      Default(value, "proxy", {});
    }
  }
  return policy;
}

void Pair(const Json& input, Plan& plan) {
  const auto& registry = Member(input, "recovery_profiles");
  const auto& identity = Member(registry, "identity");
  const auto& pair = Member(registry, "profiles");
  const auto& receipts = Member(registry, "qualifications");
  Check(w::HasKeys(registry,
                   {"format", "identity", "profiles", "qualifications"}) &&
            Text(registry, "format") == "q4t-recovery-profiles-v1" &&
            w::HasKeys(pair, {"primary", "light"}) &&
            w::HasKeys(receipts, {"primary", "light"}) &&
            Sha(identity, "binary_sha256") == plan.engine &&
            Sha(identity, "protocol_sha256") == plan.protocol &&
            Canonical(Member(input, "capacity_profile")) ==
                Canonical(Member(pair, "primary")),
        kInvalid);
  const auto fixed = Digest(Canonical(identity));
  auto read = [&](const char* role, std::string& hash, bool primary) {
    const auto& profile = Member(pair, role);
    const auto& proof = Member(receipts, role);
    hash = Digest(Canonical(profile));
    Check(
        Text(profile, "name") == "native-managed-capacity-v2" &&
            Text(profile, "host") == "127.0.0.1" &&
            Flag(profile, "mtp_enabled") == primary &&
            w::HasKeys(proof, {"profile", "identity_sha256", "capacity_sha256",
                               "capabilities_sha256", "startup_required_bytes",
                               "evidence_sha256"}) &&
            Text(proof, "profile") == role &&
            Sha(proof, "identity_sha256") == fixed &&
            Sha(proof, "capacity_sha256") == hash &&
            Integer(proof, "startup_required_bytes") > 0,
        kInvalid);
    Sha(proof, "capabilities_sha256");
    return profiles::ModelCapacity(profile);
  };
  plan.primary = read("primary", plan.primary_sha, true);
  plan.light = read("light", plan.light_sha, false);
  auto reduced = Member(pair, "primary");
  for (auto& [name, field] : reduced.object)
    if (name == "mtp_enabled") field = w::Boolean(false);
  const auto& a = Member(receipts, "primary");
  const auto& b = Member(receipts, "light");
  Check(Canonical(reduced) == Canonical(Member(pair, "light")) &&
            Sha(a, "capabilities_sha256") == Sha(b, "capabilities_sha256") &&
            Integer(a, "startup_required_bytes") >
                Integer(b, "startup_required_bytes") &&
            Sha(a, "evidence_sha256") != Sha(b, "evidence_sha256"),
        kInvalid);
}
}  // namespace

std::string ReadInput(int run, const std::string& digest) {
  OwnedFd fd(openat(run, "gateway.json",
                    O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
  struct stat st {}, current {};
  Check(AccessHash(digest) && fd.Get() >= 0 && !fstat(fd.Get(), &st) &&
            S_ISREG(st.st_mode) && st.st_nlink == 1 && st.st_uid == geteuid() &&
            (st.st_mode & 07777) == 0600,
        kInvalid);
  std::string raw;
  profiles::VerifyFile(fd.Get(), st, digest, 1024 * 1024, &raw);
  Check(!fstatat(run, "gateway.json", &current, AT_SYMLINK_NOFOLLOW) &&
            profiles::SameFile(st, current),
        kInvalid);
  return raw;
}

namespace {
Plan Decode(Plan plan, const std::string& raw, const std::string& service,
            ProcessIdentity self, uint64_t generation) {
  Check(AccessUuid(service) && generation && self.pid > 1 && self.start_ticks &&
            raw.size() <= 1024 * 1024,
        kInvalid);
  Json input;
  const io::JsonParseLimits limits{.max_depth = 40,
                                   .max_values = 65536,
                                   .max_string_bytes = 1024 * 1024,
                                   .reject_duplicate_keys = true};
  Check(io::ParseJson(raw, &input, true, limits).ok() &&
            w::HasKeys(input,
                       {"version", "directory", "native_ingress",
                        "native_ingress_sha256", "policy", "backend_policy",
                        "binary_sha256", "protocol_sha256", "tls", "access",
                        "capacity_profile", "recovery_profiles"}) &&
            Integer(input, "version") == 4 &&
            Text(input, "directory") == plan.directory,
        kInvalid);
  const auto& access = Member(input, "access");
  const auto& identity = Member(access, "state_identity");
  Check(
      w::HasKeys(access, {"state_directory", "service_id", "state_identity"}) &&
          Text(access, "service_id") == service && identity.IsArray() &&
          identity.array.size() == 2,
      kInvalid);
  plan.service = service;
  plan.state = Text(access, "state_directory");
  plan.root = recovery::StateRoot(plan.state);
  struct stat st {};
  Check(fstat(plan.root.Get(), &st) == 0 &&
            Canonical(identity) == "[" + std::to_string(st.st_dev) + "," +
                                       std::to_string(st.st_ino) + "]",
        kInvalid);
  plan.engine = Sha(input, "binary_sha256");
  plan.protocol = Sha(input, "protocol_sha256");
  Pair(input, plan);
  plan.backend = Member(input, "backend_policy");
  plan.clients = managed_limits::Parse(plan.backend);
  Check(plan.clients.revision == 0, kInvalid);
  if (plan.clients.fair_queue) {
    uint64_t total = 0;
    for (const auto& client : plan.clients.clients)
      total += client.max_inflight;
    Check(total <= Integer(plan.primary, "max_inflight_requests") &&
              plan.clients.clients.size() <=
                  Integer(plan.primary, "max_queued_requests"),
          kInvalid);
  }
  auto& entry = plan.entry;
  entry.binary = Text(input, "native_ingress");
  entry.binary_sha256 = Sha(input, "native_ingress_sha256");
  const auto suffix = std::to_string(geteuid()) + "-" + service;
  const auto config =
      Object({{"version", Unsigned(3)},
              {"access_deferred", w::Boolean(true)},
              {"parent_pid", Unsigned(self.pid)},
              {"parent_start_ticks", Unsigned(self.start_ticks)},
              {"address", String("q4t-ingress-" + suffix + "-" +
                                 std::to_string(generation))},
              {"policy", Policy(Member(input, "policy"))},
              {"tls", Member(input, "tls")},
              {"tls_lease", String("q4t-tls-" + suffix)}});
  plan.input = Encode(config);
  entry.config = ingress::DecodeConfig(config);
  std::set<std::string> expected;
  for (const auto& row : plan.clients.clients) expected.insert(row.id);
  for (const auto& row : entry.config.clients) {
    const auto hash = ingress::AccessKeyDigest(row.key);
    Check(expected.erase(row.id) && !hash.empty() &&
              plan.bootstrap.key_owners.emplace(hash, row.id).second,
          kInvalid);
    plan.bootstrap.clients.push_back({row.id, {hash}});
  }
  Check(expected.empty() && ValidateAccessPolicy(plan.bootstrap).ok(),
        kInvalid);
  plan.executable = OpenIngressExecutable(entry);
  return plan;
}
}  // namespace

Plan CompilePlan(const std::string& directory, const std::string& raw,
                 const std::string& service, ProcessIdentity self,
                 uint64_t generation) {
  Plan plan;
  plan.directory = directory;
  plan.run = recovery::StateRoot(directory);
  return Decode(std::move(plan), raw, service, self, generation);
}

Plan ReadPlan(const std::string& file, const std::string& digest,
              const std::string& service, ProcessIdentity self,
              uint64_t generation) {
  Plan plan;
  plan.directory = std::filesystem::path(file).parent_path().string();
  Check(file == plan.directory + "/gateway.json", kInvalid);
  plan.run = recovery::StateRoot(plan.directory);
  const auto raw = ReadInput(plan.run.Get(), digest);
  return Decode(std::move(plan), raw, service, self, generation);
}
}  // namespace q4t::service::native::gateway
