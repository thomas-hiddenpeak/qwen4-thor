// Re-derive the automatic permit from two sealed publications. Compatibility
// alone never grants authority to publish a root or start a process.
#include "native_version_history.h"

#include <algorithm>

#include "native_access.h"
#include "native_approval.h"
#include "native_package_format.h"

namespace q4t::service::native::registration {
namespace {
namespace v = versions::detail;
constexpr auto kDifferent =
    "automatic recovery would change the service contract";

void Equal(const Json& a, const Json& b, const char* key) {
  const auto* x = a.Find(key);
  const auto* y = b.Find(key);
  Check((!x && !y) || (x && y && Same(*x, *y)), kDifferent);
}

Json StableIdentity(const Json& registration) {
  auto identity = Member(registration, "identity");
  std::erase_if(identity.object, [](const auto& row) {
    return row.first == "binary_sha256" || row.first == "protocol_sha256";
  });
  return identity;
}

// Check transport and client authorities in their original manifests,
// including optional policies outside engine.settings. Neither a missing
// field nor a changed file may be hidden by a matching model identity.
void Authorities(const Bundle& a, const Bundle& b) {
  CheckBridgePolicies(a, b);
  for (auto key : {"version", "profile", "python"})
    Equal(a.manifest, b.manifest, key);
  Equal(a.engine, b.engine, "version");
  Equal(Member(a.engine, "live_workers"), Member(b.engine, "live_workers"),
        "files");
  if (package::Native(a.manifest)) {
    // The automatic pair shares one dispatcher, Guardian and gateway.
    // Only the engine image can differ. No v28 controller can fill this role.
    auto p = package::Binding(a.manifest, a.engine);
    auto q = package::Binding(b.manifest, b.engine);
    Check(Same(Member(p, "control"), Member(q, "control")), kDifferent);
    return;
  }
  // The reviewed v28 controller includes its cold-device recovery adapter.
  // This is an identity of the recovery reader, not an engine pair permit.
  for (const auto* bundle : {&a, &b}) {
    const auto& files = Member(bundle->manifest, "files");
    for (auto key : {"version_journal", "version_store", "version_policy"}) {
      auto file = std::string("source/tools/serve_recovery/") + key + ".py";
      Sha(files, file.c_str());
    }
    Check(
        Sha(files, "source/tools/serve_recovery/controller.py") ==
            "c7a8878a0be1546432ffbc25fb1aa92e3424669ffe971721af2f03e9bdd5d754",
        "unreviewed v28 recovery controller");
  }
}

struct Input {
  Json receipt, evidence, payload, description;
  Bundle bundle;
  Input(const Request& req, const std::string& path, const std::string& hash,
        const std::string& release, const std::string& release_hash)
      : description(Object(
            {{"package", String(path)}, {"manifest_sha256", String(hash)}})),
        bundle(req, description) {
    receipt = v::ServiceReceipt(release, release_hash);
    v::Acceptance(receipt, description, bundle);
    const auto binding = v::Binding(bundle, evidence);
    payload = Object({{"manifest_sha256", String(hash)},
                      {"binding_sha256", String(Digest(Canonical(binding)))}});
  }
};

Json Direction(const Input& primary, const Input& fallback) {
  const auto permit = AutomaticPermit(primary.bundle, fallback.bundle);
  const auto proof =
      Object({{"service_acceptance", fallback.receipt},
              {"profiles", Object({{"primary", primary.evidence},
                                   {"fallback", fallback.evidence}})}});
  return Object(
      {{"root_manifest_sha256", Member(primary.payload, "manifest_sha256")},
       {"payloads",
        Object({{"primary", primary.payload}, {"fallback", fallback.payload}})},
       {"compatibility_sha256", String(Digest(Canonical(permit)))},
       {"qualification_sha256", String(Digest(Canonical(proof)))}});
}
}  // namespace

static void CheckServicePolicies(const Bundle& a, const Bundle& b) {
  for (auto key : {"repository", "lock_path", "resource_mode",
                   "require_hard_memory_limit", "quota_enforced", "tls",
                   "tls_configuration", "recovery_profile_policy"})
    Equal(a.manifest, b.manifest, key);
  for (auto key : {"live_transport", "client_policy"})
    Equal(a.engine, b.engine, key);
  const auto& first = Member(a.engine, "files");
  const auto& second = Member(b.engine, "files");
  for (const auto& [key, file] :
       {std::pair{"access_program_policy", "access-program-policy.json"},
        {"file_input_policy", "file-input-policy.json"},
        {"mcp_policy", "mcp-policy.json"},
        {"web_policy", "web-policy.json"},
        {"shell_network_policy", "shell-network-policy.json"},
        {"webhook_policy", "webhook-policy.json"}}) {
    Equal(a.engine, b.engine, key);
    Equal(first, second, file);
  }
  Equal(first, second, "client-policy.json");
  Equal(Member(a.manifest, "files"), Member(b.manifest, "files"),
        "gateway-policy.json");
  Check(Same(a.access, b.access) && Same(a.limits, b.limits), kDifferent);
}

void CheckBridgePolicies(const Bundle& a, const Bundle& b) {
  CheckServicePolicies(a, b);
  Equal(a.manifest, b.manifest, "model_assets");
  for (auto key :
       {"model_dir", "model_content_sha256", "model_files", "settings"})
    Equal(a.engine, b.engine, key);
}

void CheckRetiredTransfer(const Bundle& from, const Bundle& to) {
  Check(from.retired && !to.retired && from.digest == kRev798Primary &&
            Integer(to.manifest, "version") == 30 &&
            Same(PortableSettings(Member(from.engine, "settings")),
                 Member(to.engine, "settings")) &&
            AccessHash(from.capabilities) &&
            from.capabilities == to.capabilities &&
            (from.interruption & ~to.interruption) == 0,
        kDifferent);
  CheckServicePolicies(from, to);
  const auto& old = Member(from.manifest, "recovery_profiles");
  const auto& next = Member(to.manifest, "recovery_profiles");
  Equal(old, next, "profiles");
  auto auxiliary = [](const Json& registry) {
    auto stable = StableIdentity(registry);
    std::erase_if(stable.object, [](const auto& item) {
      return item.first == "model_assets" || item.first == "model_files";
    });
    return stable;
  };
  Check(Same(auxiliary(old), auxiliary(next)), kDifferent);
}

Json AutomaticPermit(const Bundle& a, const Bundle& b) {
  Authorities(a, b);
  const auto& old = Member(a.manifest, "recovery_profiles");
  const auto& next = Member(b.manifest, "recovery_profiles");
  const auto& profiles = Member(old, "profiles");
  Check(Sha(a.bindings, "engine_sha256") != Sha(b.bindings, "engine_sha256"),
        "automatic recovery requires distinct programs");
  Check(Same(profiles, Member(next, "profiles")) &&
            Same(StableIdentity(old), StableIdentity(next)) &&
            AccessHash(a.capabilities) && a.capabilities == b.capabilities &&
            (a.interruption & ~b.interruption) == 0,
        kDifferent);
  auto capacities = Object({});
  for (auto name : {"primary", "light"})
    capacities.object.emplace_back(
        name, String(Digest(Canonical(Member(profiles, name)))));
  auto identity = [](const Json& registry) {
    return String(Digest(Canonical(Member(registry, "identity"))));
  };
  return Object(
      {{"format", String("q4t-profile-migration-permit-v1")},
       {"from_registry", String(Digest(Canonical(old)))},
       {"to_registry", String(Digest(Canonical(next)))},
       {"profiles", capacities},
       {"from_configuration", Member(a.manifest, "recovery_profile_policy")},
       {"to_configuration", Member(b.manifest, "recovery_profile_policy")},
       {"from_identity", identity(old)},
       {"to_identity", identity(next)},
       {"capabilities_sha256", String(a.capabilities)},
       {"automatic", Boolean(true)}});
}

Json QualifyRelease(const std::map<std::string, std::string>& options) {
  const bool proposal = options.contains("--prepare-approval");
  Check(options.size() ==
            (proposal ? 10u : 9u) + options.contains("--model-profile-config"),
        kInvalid);
  const auto bridge = proposal ? options.at("--prepare-approval") : "none";
  Check(bridge == "none" || bridge == "rev796" || bridge == "rev798", kInvalid);
  Check(bridge == "none" ||
            (bridge == "rev798") == options.contains("--model-profile-config"),
        "wrong profile for the requested STOPPED transfer");
  Request req{};
  req.package = options.at("--package");
  req.manifest = options.at("--manifest-sha256");
  req.model = options.at("--model-dir");
  req.offline = true;
  if (options.contains("--model-profile-config"))
    req.offline_models = NormalizeModels(
        ReadNativeProfile(options.at("--model-profile-config")));
  Input primary(req, req.package, req.manifest, options.at("--release"),
                options.at("--release-sha256"));
  Input fallback(req, options.at("--fallback-package"),
                 options.at("--fallback-manifest-sha256"),
                 options.at("--fallback-release"),
                 options.at("--fallback-release-sha256"));
  auto record =
      Object({{"format", String("q4t-native-release-qualification-v1")},
              {"forward", Direction(primary, fallback)},
              {"reverse", Direction(fallback, primary)}});
  const auto pin = String(Digest(Canonical(record)));
  if (proposal) {
    Check(package::Native(primary.bundle.manifest) &&
              package::Native(fallback.bundle.manifest),
          kInvalid);
    for (auto input : {&primary, &fallback}) {
      const auto& proof = Member(input->receipt, "decision");
      const auto decision =
          Decode(File(Text(proof, "path"), Sha(proof, "sha256")));
      Check(Text(decision, "status") ==
                (input == &primary ? "PASS_PACKAGED_RESPONSES_GROUP_PRIMARY"
                                   : "PASS_PACKAGED_RESPONSES_GROUP_FALLBACK"),
            kInvalid);
    }
    auto releases = Object(
        {{"primary", Member(Member(primary.receipt, "release"), "sha256")},
         {"fallback", Member(Member(fallback.receipt, "release"), "sha256")}});
    auto legacy = List();
    if (bridge == "rev796") {
      Check(Integer(primary.bundle.manifest, "version") == 29 &&
                Integer(fallback.bundle.manifest, "version") == 29,
            kInvalid);
      legacy = List({String(std::string(kLegacyPrimary)),
                     String(std::string(kLegacyFallback))});
    }
    // Output is a proposal. Only the device administrator can install it.
    auto approval =
        Object({{"format", String("q4t-native-release-approval-v1")},
                {"qualification", record},
                {"pair_sha256", pin},
                {"releases", releases},
                {"stopped_v28", legacy}});
    if (bridge == "rev798") {
      Check(Integer(primary.bundle.manifest, "version") == 30 &&
                Integer(fallback.bundle.manifest, "version") == 30,
            kInvalid);
      Set(approval, "format", String("q4t-native-release-approval-v2"));
      approval.object.emplace_back("retired_rev798_sha256",
                                   String(kRev798Approval));
    }
    return approval;
  }
  return Object({{"qualification", record},
                 {"pair_sha256", pin},
                 {"model_actions", Boolean(false)},
                 {"deployment_authorized", Boolean(false)}});
}
}  // namespace q4t::service::native::registration
