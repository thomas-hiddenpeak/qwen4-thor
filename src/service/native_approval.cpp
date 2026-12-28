#include "native_approval.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <filesystem>

#include "native_access.h"
#include "native_package_format.h"

namespace q4t::service::native::registration {
namespace {
constexpr auto kUnapproved = "native release requires administrator approval";
constexpr int kOpen = O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_RDONLY;
constexpr size_t kLimit = 8192;
constexpr size_t kPlacementLimit = 64 * 1024;

OwnedFd Directory(int parent, const char* name) {
  OwnedFd fd(openat(parent, name, kOpen | O_DIRECTORY));
  struct stat info {};
  Check(fd.Get() >= 0 && !fstat(fd.Get(), &info) && info.st_uid == 0 &&
            !(info.st_mode & 0022),
        kUnapproved);
  return fd;
}

std::string Read(int directory, const std::string& manifest,
                 size_t limit = kLimit) {
  Check(AccessHash(manifest), kUnapproved);
  const auto name = manifest + ".json";
  OwnedFd fd(openat(directory, name.c_str(), kOpen));
  struct stat before {};
  struct stat after {};
  Check(fd.Get() >= 0 && !fstat(fd.Get(), &before) && S_ISREG(before.st_mode) &&
            before.st_uid == 0 && before.st_nlink == 1 &&
            (before.st_mode & 07777) == 0444 && before.st_size > 0 &&
            static_cast<uint64_t>(before.st_size) <= limit,
        kUnapproved);
  std::string bytes(before.st_size, '\0');
  for (size_t n = 0; n < bytes.size();) {
    const auto amount = read(fd.Get(), bytes.data() + n, bytes.size() - n);
    if (amount < 0 && errno == EINTR) continue;
    Check(amount > 0, kUnapproved);
    n += amount;
  }
  Check(!fstatat(directory, name.c_str(), &after, AT_SYMLINK_NOFOLLOW) &&
            profiles::SameFile(before, after) && after.st_uid == 0 &&
            after.st_nlink == 1,
        kUnapproved);
  return bytes;
}

void Direction(const Json& row, const std::string& root,
               const std::string& other) {
  Check(w::HasKeys(row, {"root_manifest_sha256", "payloads",
                         "compatibility_sha256", "qualification_sha256"}) &&
            Sha(row, "root_manifest_sha256") == root,
        kUnapproved);
  Sha(row, "compatibility_sha256");
  Sha(row, "qualification_sha256");
  const auto& pair = Member(row, "payloads");
  Check(w::HasKeys(pair, {"primary", "fallback"}), kUnapproved);
  for (const auto* key : {"primary", "fallback"}) {
    const auto& item = Member(pair, key);
    Check(w::HasKeys(item, {"manifest_sha256", "binding_sha256"}) &&
              Sha(item, "manifest_sha256") ==
                  (std::string_view(key) == "primary" ? root : other),
          kUnapproved);
    Sha(item, "binding_sha256");
  }
}
void PlacementPaths(const std::string& state, const std::string& model,
                    const Json& models) {
  namespace fs = std::filesystem;
  const fs::path root(state), weights(model);
  Check(root.is_absolute() && root.has_filename() &&
            fs::weakly_canonical(root).string() == state &&
            weights.is_absolute() && weights.has_filename() &&
            fs::canonical(weights).string() == model,
        "separate canonical model and service directories required");
  Settings placement{};
  placement.directory = state;
  placement.model = model;
  placement.models = models;
  CheckModelPlacement(placement);
}

void CheckDeploymentModels(const Json& models) {
  // Published profiles require every qualified auxiliary backend. Refuse
  // unusable proposals before spending time reading all weight shards.
  Check(Same(ManagedModelProfile(models), models),
        "incomplete deployment model profile");
}

Json Placement(const std::string& state, const Json& content) {
  auto etc = Directory(AT_FDCWD, "/etc");
  auto parent = Directory(etc.Get(), "q4t");
  auto dir = Directory(parent.Get(), "models");
  return ParseModelBinding(Read(dir.Get(), Digest(state), kPlacementLimit),
                           state, content);
}
}  // namespace

Json ParseModelBinding(const std::string& bytes, const std::string& state,
                       const Json& content) {
  Check(bytes.size() <= kPlacementLimit, "model deployment too large");
  auto binding = Decode(bytes);
  CheckModelContent(content);
  Check(w::HasKeys(binding, {"format", "state", "state_sha256", "model_dir",
                             "content", "inventory", "models"}) &&
            Canonical(binding) + "\n" == bytes &&
            Text(binding, "format") == "q4t-model-deployment-v1" &&
            Text(binding, "state") == state &&
            Sha(binding, "state_sha256") == Digest(state) &&
            Same(Member(binding, "content"), content),
        "wrong deployment or model identity");
  CheckDeploymentModels(Member(binding, "models"));
  PlacementPaths(state, Text(binding, "model_dir"), Member(binding, "models"));
  const auto& inventory = Member(binding, "inventory");
  CheckModelInventory(inventory);
  Check(Integer(content, "files") == Integer(inventory, "model_assets"),
        "deployment has a different model file count");
  return binding;
}

Json ModelBinding(const std::string& state, const std::string& model,
                  const Json& models) {
  CheckDeploymentModels(models);
  PlacementPaths(state, model, models);
  const auto proof = MeasureModel(model);
  CheckModelContent(proof.content);
  auto record = Object({{"format", String("q4t-model-deployment-v1")},
                        {"state", String(state)},
                        {"state_sha256", String(Digest(state))},
                        {"model_dir", String(model)},
                        {"content", proof.content},
                        {"models", models},
                        {"inventory", proof.inventory}});
  const auto bytes = Canonical(record) + "\n";
  Check(Same(ParseModelBinding(bytes, state, proof.content), record),
        "invalid model deployment");
  return record;
}

std::string BoundModel(const std::string& state, const Json& content) {
  return Text(Placement(state, content), "model_dir");
}

Json VerifyModelBinding(const std::string& state, const std::string& model,
                        const Json& content) {
  const auto binding = Placement(state, content);
  Check(Text(binding, "model_dir") == model, "unexpected model directory");
  auto inventory = ModelInventory(model);
  Check(Same(Member(binding, "inventory"), inventory) &&
            Same(binding, Placement(state, content)),
        "approved deployment changed");
  return binding;
}

void CheckLaunchBinding(const Json& verified, const Json& inventory,
                        const Json& models) {
  Check(Same(Member(verified, "inventory"), inventory) &&
            Same(Member(verified, "models"), models),
        "model placement changed during supervision");
}

ApprovedPair ReadApproval(const std::string& manifest,
                          std::string_view previous) {
  auto etc = Directory(AT_FDCWD, "/etc");
  auto parent = Directory(etc.Get(), "q4t");
  auto dir = Directory(parent.Get(), "approvals");
  const auto bytes = Read(dir.Get(), manifest);
  const auto record = Decode(bytes);
  const bool retire = record.Has("retired_rev798_sha256");
  auto fields = record;
  if (retire) {
    Check(Sha(record, "retired_rev798_sha256") == kRev798Approval, kUnapproved);
    std::erase_if(fields.object, [](const auto& entry) {
      return entry.first == "retired_rev798_sha256";
    });
  }
  Check(w::HasKeys(fields, {"format", "qualification", "pair_sha256",
                            "releases", "stopped_v28"}) &&
            Text(record, "format") ==
                (retire ? "q4t-native-release-approval-v2"
                        : "q4t-native-release-approval-v1") &&
            Canonical(record) + "\n" == bytes,
        kUnapproved);
  const auto& qualification = Member(record, "qualification");
  Check(w::HasKeys(qualification, {"format", "forward", "reverse"}) &&
            Text(qualification, "format") ==
                "q4t-native-release-qualification-v1" &&
            Sha(record, "pair_sha256") == Digest(Canonical(qualification)),
        kUnapproved);
  const auto& forward = Member(qualification, "forward");
  const auto& reverse = Member(qualification, "reverse");
  const auto primary = Sha(forward, "root_manifest_sha256");
  const auto fallback = Sha(reverse, "root_manifest_sha256");
  const bool back = manifest == fallback;
  Check(primary != fallback && (back || manifest == primary), kUnapproved);
  for (const auto* id : {&primary, &fallback})
    Check(*id != kLegacyPrimary && *id != kLegacyFallback && *id != kRev794,
          kUnapproved);
  Direction(forward, primary, fallback);
  Direction(reverse, fallback, primary);
  const auto& p = Member(forward, "payloads");
  const auto& q = Member(reverse, "payloads");
  Check(Same(Member(p, "primary"), Member(q, "fallback")) &&
            Same(Member(p, "fallback"), Member(q, "primary")) &&
            Sha(forward, "compatibility_sha256") !=
                Sha(reverse, "compatibility_sha256") &&
            Sha(forward, "qualification_sha256") !=
                Sha(reverse, "qualification_sha256"),
        kUnapproved);
  const auto& hashes = Member(record, "releases");
  Check(w::HasKeys(hashes, {"primary", "fallback"}) &&
            Sha(hashes, "primary") != Sha(hashes, "fallback"),
        kUnapproved);
  const auto& bridge = Member(record, "stopped_v28");
  Check(bridge.IsArray() && bridge.array.size() <= 2, kUnapproved);
  std::set<std::string> seen;
  for (const auto& pin : bridge.array) {
    Check(pin.IsString() &&
              (pin.str == kLegacyPrimary || pin.str == kLegacyFallback) &&
              seen.insert(pin.str).second,
          kUnapproved);
  }
  if (retire) {
    Check(seen.empty() &&
              (previous.empty() || (!back && previous == kRev798Primary)),
          kUnapproved);
  } else {
    Check(previous.empty() || seen.contains(std::string(previous)),
          kUnapproved);
  }
  // A partially published or inconsistent pair carries no authority.
  Check(Read(dir.Get(), back ? primary : fallback) == bytes, kUnapproved);
  return {back ? reverse : forward, Sha(hashes, back ? "fallback" : "primary"),
          Sha(hashes, back ? "primary" : "fallback"), Digest(bytes)};
}

bool CheckPublication(const Request& req, const Bundle& source,
                      const Bundle& target) {
  const bool transfer = !req.cycle.empty();
  if (package::Native(source.manifest) || package::Native(target.manifest))
    Check(transfer || source.digest == target.digest,
          "versioned stopped transfer required");
  if (source.retired) {
    Check(req.repair && transfer && req.revision == 798 &&
              req.expected == kRev798Primary && req.rollback.empty(),
          kUnapproved);
    CheckRetiredTransfer(source, target);
    CheckUpgrade(req, source.digest);
  } else {
    source.Compatible(target, transfer);
  }
  if (!package::Native(target.manifest) || !req.revision) return false;
  if (req.rollback.empty())
    Check(ReadApproval(target.digest).release == req.release_hash, kUnapproved);
  return true;
}

void CheckApprovedRoot(const Json& snapshot, const std::string& manifest,
                       std::string_view expected_record) {
  const auto approval = ReadApproval(manifest);
  Check(Sha(snapshot, "manifest_sha256") == manifest &&
            Sha(snapshot, "service_release_sha256") == approval.release &&
            (expected_record.empty() ||
             approval.record_sha256 == expected_record),
        kUnapproved);
}

void CheckUpgrade(const Request& req, const std::string& previous) {
  Check(!previous.empty(), kUnapproved);
  const auto approval = ReadApproval(req.manifest, previous);
  const auto& pair = Member(approval.direction, "payloads");
  Check(Sha(Member(pair, "fallback"), "manifest_sha256") ==
                req.fallback_manifest &&
            req.fallback_hash == approval.alternate &&
            req.release_hash == approval.release,
        kUnapproved);
}

void CheckApprovedPair(const Bundle& a, const Bundle& b, const Json& receipt,
                       const Json& payloads, const std::string& permit,
                       const std::string& qualification) {
  Check(package::Native(a.manifest) && package::Native(b.manifest),
        kUnapproved);
  auto approval = ReadApproval(a.digest);
  const auto& expected = approval.direction;
  Check(Sha(Member(receipt, "release"), "sha256") == approval.alternate &&
            Sha(expected, "compatibility_sha256") == permit &&
            Sha(expected, "qualification_sha256") == qualification &&
            Same(Member(expected, "payloads"), payloads) &&
            Sha(Member(payloads, "fallback"), "manifest_sha256") == b.digest,
        kUnapproved);
}
}  // namespace q4t::service::native::registration
