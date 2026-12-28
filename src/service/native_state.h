// Private interface for the standalone loopback service. Never import a
// recovery-package ledger or auto-create a missing state file here.
#pragma once

#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

#include "q4t/service/guardian_process.h"
#include "q4t/service/guardian_wire.h"

namespace q4t::service::native {
using io::Json;
namespace w = wire;

void Check(bool ok, const char* reason);
// Both ends of the native controller transaction must accept the same causes.
inline bool QuarantineReason(std::string_view reason) {
  return reason == "identity_invalid" || reason == "device_failure" ||
         reason == "cleanup_failed" || reason == "capacity_mismatch" ||
         reason == "client_policy_mismatch" ||
         reason == "application_state_mismatch" ||
         reason == "model_profile_mismatch" ||
         reason == "reconciliation_required";
}
uint64_t Number(const std::string& text, uint64_t limit);
uint64_t Integer(const Json& object, const char* name);
std::string Text(const Json& object, const char* name);
std::string Encode(const Json& value);
std::string SystemId(const char* name);
std::string Hash(const std::string& path);
std::string Digest(const std::string& bytes);
uint64_t Now();
bool RecoveryClear(const std::string& path);
void Send(int fd, const Json& value);
Json Receive(int fd, int timeout_ms);
void CheckPeer(int fd, ProcessIdentity parent);

struct Settings {
  std::string directory, id, engine, guardian, model, lease;
  std::string engine_hash, guardian_hash, model_hash;
  uint64_t port = 0;
  Json capacity{};  // Null preserves the exact legacy local launch contract.
  std::string policy_path{}, policy_sha256{};
  std::string ingress_path{}, ingress_sha256{};
  uint64_t operations = 0;
  bool managed_limits = false;
  // Empty for the original fixed-key ingress. New state cannot be read as
  // fixed-key state by a rollback binary after a revocation.
  std::string access_id{}, internal_key_hash{}, ingress_binary_hash{};
  // The original private configuration stays byte-identical. Only a
  // verified release can select a gateway installed beside its own engine.
  std::string release_ingress_hash{};
  Json application{};  // Null retains the environment-derived object directory.
  Json models{};       // Pinned optional backends and Chat names.
  Json inventory{};    // Original local state pins only config.json.
  Json resource{};  // Optional immutable initial v2 installation binding.
  const std::string& GatewayHash() const {
    return release_ingress_hash.empty() ? ingress_binary_hash
                                        : release_ingress_hash;
  }
  void Verify() const;
};

// Check a proposed location against the state and, when bound, the lease
// and normalized application directory. Do not open auxiliary storage.
void CheckModelPlacement(const Settings& settings);

// A resource UUID can be reused across independent local state directories.
std::string ControlIdentity(const Settings& settings);
std::string PolicyIdentity(const Settings& settings);
struct IngressBuild {
  std::string_view sha256{};
  bool tls = false;
};
void PinIngress(Settings& settings, const std::string& path, IngressBuild build);
void VerifyIngress(const Settings& settings);
void CheckIngressUpgrade(const Settings& current, const Settings& next,
                         bool supports_tls);
int ExecIngress(const std::string& directory);
bool Listener(pid_t pid, uint64_t port);
bool MatchesPolicy(const Settings& settings, const Json& config);

Json ReadNativeProfile(const std::string& path);
std::string QuoteLedgerString(const std::string& name);
Json VerifyProfiles(const std::string& package, const std::string& expected,
                    const std::string& model);
Json ModelInventory(const std::string& root);
void CheckModelInventory(const Json& value);
// Portable identity never contains a path, timestamp or inode. The separate
// inventory pins the actual files on this installation between full reads.
struct ModelProof {
  Json content;
  Json inventory;
};
ModelProof MeasureModel(const std::string& root);
Json VerifyModelContent(const std::string& root, const Json& expected);
void CheckModelContent(const Json& content);
Json NormalizeApplication(const Json& input, const std::string& state);
Json DescribeApplication(const Json& profile);
void AppendApplication(const Json& profile, std::vector<std::string>* args);
bool MatchesApplication(const Json& expected, const Json& config);
Json NormalizeModels(const Json& input);
Json ManagedModelProfile(const Json& settings);
Json PortableSettings(const Json& settings);
Json DescribeModels(const Json& profile);
void AppendModels(const Json& profile, std::vector<std::string>* args,
                  bool include_names = true);
bool MatchesModels(const Json& profile, const Json& observed);
Json NormalizeCapacity(const Json& input);
Json ReadCapacity(const std::string& path);
// v28 packages have no digest flag and rely on the manager to check the
// generation-specific policy before starting and again before routing.
struct ManagedV28 {
  bool names;
  bool allocation;
  bool pool;
};
std::vector<std::string> ModelArguments(const Settings& settings,
                                        const ManagedV28* legacy = nullptr);
bool MatchesCapacity(const Json& capacity, const Json& observed);

// A release changes only the pinned programs. Rollback restores a flat
// snapshot in the same format understood by the previous binary.
struct Selection {
  Settings active;
  Json previous;
  std::string id;
};
Selection ReadSelection(const std::string& directory);
Selection RebindModel(const std::string& directory, const std::string& expected,
                      const std::string& model, const Json& models);
Json DescribeSelection(const Selection& selection);
Selection SwitchSelection(const std::string& directory,
                          const std::string& expected,
                          const std::string& engine_sha,
                          const std::string& guardian_sha, bool rollback,
                          const std::string& ingress_sha, bool supports_tls);
Settings Load(const std::string& directory);
Settings Initialize(const std::string& directory, const std::string& model,
                    const std::string& lease, uint64_t port,
                    const std::string& guardian_sha, const Json& capacity,
                    const std::string& client_policy = {},
                    const std::string& ingress = {},
                    const std::string& application_file = {},
                    const std::string& models_file = {},
                    IngressBuild build = {}, const Json& resource = {});
OwnedFd Lock(const Settings& settings, const char* name, bool shared = false);
enum class InstanceAction { kObserve, kStop, kLaunch, kSwitch };
OwnedFd LockInstance(const Settings& settings, InstanceAction action);
Json ReadState(const Settings& settings);
Json ReadUsageRecord(const Settings& settings);
void WriteUsageRecord(const Settings& settings, const Json& record);
void Persist(const Settings& settings, const Json& state);
Json InitialState(const Settings& settings);
void Validate(const Settings& settings, const Json& state);
Json Apply(Json& state, const Json& request, uint64_t at,
           const std::string& boot);

int RunModel(int argc, char** argv);
int RunJournal(int argc, char** argv);
int RunController(const std::string& directory);
enum Observation { kIdle = 0, kBusy = 20, kUnknown = 21, kDeviceFault = 22 };
int ObserveDevice();
}  // namespace q4t::service::native
