// Prepare two new service directories as one offline transaction. No service
// acceptance, automatic rollback permission or device state is written here.
#include "native_business_pack.h"

#include <fcntl.h>
#include <unistd.h>

#include <cstdio>
#include <stdexcept>

#include "native_package_format.h"

namespace q4t::service::native::registration {
namespace {
using evidence::Path;
constexpr auto kTarget = "use a new private pair directory";
constexpr auto kBase = "unexpected previous service or authority";

void Put(int dir, Json& files, const char* name, const std::string& data,
         bool executable = false) {
  Check(!files.Has(name) && !Exists(dir, name), kChanged);
  Persist(dir, name, data, nullptr, executable);
  files.object.emplace_back(name, String(Digest(data)));
}

void Private(int dir, Json& files, const Path& base, const Json& previous,
             const char* name) {
  const auto pin = Sha(Member(previous, "files"), name);
  const auto parent = profiles::Directory(base);
  struct stat meta {};
  Check(!fstatat(parent.Get(), name, &meta, AT_SYMLINK_NOFOLLOW) &&
            S_ISREG(meta.st_mode) && meta.st_uid == geteuid() &&
            meta.st_nlink == 1 && !(meta.st_mode & 0077),
        kBase);
  Put(dir, files, name, File(base / name, pin));
}

Json Engine(const Json& previous, const Json& live, const Path& images,
            const Path& base, int dir, const Json& decision,
            const ModelProof* portable, const Json& metadata) {
  Check(Integer(previous, "version") == 11 && previous.Has("python") &&
            !Flag(previous, "weight_shards_rehashed"),
        kBase);
  // Accept only the reviewed v11 layout, so a new authority cannot be
  // silently dropped when projecting the engine configuration.
  Check(w::HasKeys(previous, {"chat_sdk_readers",
                              "chat_sdk_readers_version",
                              "client_policy",
                              "eval_sdk_readers",
                              "eval_sdk_readers_version",
                              "files",
                              "hosted_shell",
                              "live_transport",
                              "live_workers",
                              "managed_service_accepted",
                              "model_dir",
                              "model_files",
                              "protocol_sha256",
                              "python",
                              "release_declarations",
                              "repository",
                              "response_sdk_readers",
                              "response_sdk_readers_version",
                              "response_terminal_sdk_readers",
                              "settings",
                              "third_party_notices",
                              "version",
                              "weight_shards_rehashed"}),
        kBase);
  auto files = Object({});
  Put(dir, files, "q4t", File(images / "q4t", Sha(live, "engine_sha256"), true),
      true);
  for (auto key : package::kLive)
    Put(dir, files, key,
        File(images / key, Sha(Member(live, "files"), key), true), true);
  Private(dir, files, base, previous, "client-policy.json");
  Put(dir, files, "acceptance.json", Canonical(decision) + "\n");
  const auto release = Object(
      {{"source_commit", Member(decision, "source_commit")},
       {"source_tree_sha256", Member(decision, "source_tree_sha256")},
       {"binary_sha256", Member(files, "q4t")},
       {"acceptance", Member(decision, "acceptance")},
       {"acceptance_decision_sha256", Member(files, "acceptance.json")}});
  Put(dir, files, "q4t.release.json", Canonical(release) + "\n");
  auto manifest =
      Object({{"version", Unsigned(portable ? 13 : 12)},
              {"managed_service_accepted", Boolean(false)},
              {"weight_shards_rehashed", Boolean(portable != nullptr)},
              {"files", files},
              {"live_workers", live},
              {"protocol_sha256", Member(decision, "protocol_sha256")}});
  if (portable)
    manifest.object.emplace_back("model_content_sha256",
                                 Member(portable->content, "sha256"));
  else
    manifest.object.emplace_back("model_dir", Member(previous, "model_dir"));
  const auto& settings = Member(previous, "settings");
  manifest.object.emplace_back(
      "settings", portable ? PortableSettings(settings) : settings);
  manifest.object.emplace_back("model_files", metadata);
  for (auto key : {"repository", "client_policy", "live_transport"})
    manifest.object.emplace_back(key, Member(previous, key));
  Persist(dir, "manifest.json", Canonical(manifest) + "\n");
  return manifest;
}

struct Candidate {
  std::string manifest, model;
  Json models;
  Json Report(const Bundle& bundle) const {
    return Object(
        {{"manifest_sha256", String(manifest)},
         {"engine_manifest_sha256",
          Member(bundle.manifest, "engine_manifest_sha256")},
         {"images_sha256", Member(bundle.manifest, "images_sha256")},
         {"registry_sha256", Member(bundle.bindings, "registry_sha256")},
         {"decision_sha256", Member(bundle.bindings, "decision_sha256")},
         {"interruption_profiles", Unsigned(bundle.interruption)}});
  }
  Bundle Inspect(const Path& path) const {
    Request req{};
    req.package = path;
    req.manifest = manifest;
    req.model = model;
    req.offline_models = models;
    req.offline = true;
    return Bundle(req, Object({{"package", String(path)},
                               {"manifest_sha256", String(manifest)}}));
  }
};

Candidate Make(const ImageKit& kit, const Json& review, const Json& capacity,
               const std::string& approved, const Path& live, const Path& app,
               const Path& images, const Path& base, size_t role, int parent,
               const ModelProof* portable) {
  const auto* label = evidence::kRoles.at(role);
  const auto& current = Member(capacity, label);
  const auto& source = Member(Member(review, "sources"), label);
  const auto commit = Text(source, "source");
  Check(commit.size() == 40 &&
            commit.find_first_not_of("0123456789abcdef") == std::string::npos &&
            Integer(source, "files") &&
            Text(Member(source, "options"), "LEGACY_SERVICE") == "OFF" &&
            Text(Member(source, "options"), "LEGACY_SHELL") == "OFF" &&
            Text(Member(source, "options"), "NATIVE_TLS") == "ON" &&
            Text(Member(source, "options"), "XGRAMMAR") == "ON",
        kInvalid);
  const auto previous_pin = Sha(current, "previous_manifest_sha256");
  auto service = Decode(File(base / "manifest.json", previous_pin));
  Check(!package::Native(service) && service.Has("python") &&
            !Flag(service, "weight_shards_rehashed"),
        kBase);
  const auto old = Decode(File(base / "engine/manifest.json",
                               Sha(service, "engine_manifest_sha256")));
  const auto raw = File(images / "images.json", Sha(current, "images_sha256"));
  const auto programs = Decode(raw);
  const auto& workers = Member(programs, "live_workers");
  const auto& control = Member(programs, "control");
  Check(Digest(kit.manifest) == package::Pin(control) &&
            Same(package::Images(control, workers), programs),
        kChanged);
  auto proof = evidence::Qualify(review, capacity, programs, service, base,
                                 live, app, role, portable);
  const std::string scope = role ? "NATIVE_FALLBACK_TLS_PRIMARY_LIGHT"
                                 : "NATIVE_PRIMARY_TLS_PRIMARY_LIGHT";
  auto decision = Object(
      {{"format", String("q4t-native-engine-acceptance-v1")},
       {"status", String("PASS_" + scope)},
       {"acceptance", String("ACCEPT_" + scope)},
       {"source_commit", String(commit)},
       {"source_tree_sha256", String(Sha(source, "tree_sha256"))},
       {"source_bundle_sha256", String(Sha(source, "bundle_sha256"))},
       {"business_review_sha256", String(approved)},
       {"binary_sha256", Member(workers, "engine_sha256")},
       {"images_sha256", Member(current, "images_sha256")},
       {"live_workers", workers},
       {"protocol_sha256",
        Member(Member(current, "identity"), "protocol_sha256")},
       {"capacity_qualification", String(Digest(Canonical(proof.registry)))},
       {"deployment_authorized", Boolean(false)}});
  auto root = Child(parent, label, true);
  auto bin = Child(root.Get(), "bin", true);
  auto payload = Child(root.Get(), "engine", true);
  auto files = Member(control, "files");
  for (const auto& [name, pin] : kit.images)
    Persist(bin.Get(), name, File(images / "bin" / name, pin, true), nullptr,
            true);
  Put(root.Get(), files, "images.json", raw);
  Private(root.Get(), files, base, service, "gateway-policy.json");
  for (size_t i = 0; i < evidence::kProfiles.size(); ++i) {
    const auto file =
        std::string("profile-") + evidence::kProfiles[i] + ".json";
    Put(root.Get(), files, file.c_str(), proof.records[i]);
  }
  const auto* model = capacity.Find("qualification_model");
  const auto& metadata = Member(model ? *model : old, "model_files");
  const auto engine = Engine(old, workers, images / "engine", base / "engine",
                             payload.Get(), decision, portable, metadata);
  std::erase_if(service.object,
                [](const auto& field) { return field.first == "python"; });
  Set(service, "version", Unsigned(portable ? 30 : 29));
  Set(service, "profile",
      String(portable ? "q4t-service-recovery-v30"
                      : "q4t-service-recovery-v29"));
  if (portable) {
    Set(service, "weight_shards_rehashed", Boolean(true));
    Set(service, "model_assets", portable->content);
  }
  Set(service, "files", files);
  Set(service, "engine_manifest_sha256", String(package::Pin(engine)));
  Set(service, "recovery_profiles", std::move(proof.registry));
  service.object.emplace_back("images_sha256",
                              Member(current, "images_sha256"));
  Check(Same(package::Binding(service, engine), programs), kChanged);
  Persist(root.Get(), "manifest.json", Canonical(service) + "\n");
  Sync(root.Get());
  return Candidate{
      package::Pin(service), Text(model ? *model : old, "model_dir"),
      portable ? ManagedModelProfile(Member(old, "settings")) : Json{}};
}

Json Inspect(const Path& path, const Candidate& primary,
             const Candidate& fallback) {
  auto a = primary.Inspect(path / "primary");
  auto b = fallback.Inspect(path / "fallback");
  Check(a.interruption == 3 && b.interruption == 3, kChanged);
  return Object(
      {{"format", String("q4t-native-service-candidates-v1")},
       {"primary", primary.Report(a)},
       {"fallback", fallback.Report(b)},
       {"forward_sha256", String(Digest(Canonical(AutomaticPermit(a, b))))},
       {"reverse_sha256", String(Digest(Canonical(AutomaticPermit(b, a))))},
       {"managed_service_accepted", Boolean(false)},
       {"deployment_authorized", Boolean(false)},
       {"model_actions", Boolean(false)}});
}

Json Stage(const ImageKit& kit, char** argv, bool portable) {
  const std::string pin = argv[2];
  const auto review = Decode(File(argv[3], pin));
  const auto capacity = Decode(File(argv[4], Sha(review, "capacity_sha256")));
  const auto& images = Member(review, "images");
  const auto* model = capacity.Find("qualification_model");
  const auto expected_review =
      model ? "q4t-native-business-review-v2" : "q4t-native-business-review-v1";
  const auto expected_capacity = model ? "q4t-native-capacity-evidence-v2"
                                       : "q4t-native-capacity-evidence-v1";
  Check(Text(review, "format") == expected_review &&
            Text(capacity, "format") == expected_capacity &&
            review.Has("qualification_model_sha256") == (model != nullptr) &&
            !Flag(review, "deployment_authorized") &&
            !Flag(capacity, "business_qualified") &&
            !Flag(capacity, "deployment_authorized") &&
            Same(Member(capacity, "images"), images),
        kInvalid);
  const auto verify = [&] {
    Check(VerifyImagePair(kit, Sha(Member(images, "primary"), "images_sha256"),
                          argv[7],
                          Sha(Member(images, "fallback"), "images_sha256"),
                          argv[8]) == Canonical(images),
          kChanged);
  };
  verify();
  const auto& live = Member(review, "live");
  const auto& app = Member(review, "application");
  Check(Sha(Member(Member(live, "lease"), "sha256"), "exit.json") !=
            Sha(Member(Member(app, "lease"), "sha256"), "exit.json"),
        kInvalid);
  evidence::CheckGroup(live, argv[5]);
  evidence::CheckGroup(app, argv[6]);
  ModelProof proof;
  if (model) {
    Check(portable && Sha(review, "qualification_model_sha256") ==
                          Digest(Canonical(*model)),
          "new qualification requires reviewed v30 model");
    proof = evidence::CheckQualificationModel(*model);
  } else if (portable) {
    const auto& source = Member(capacity, "primary");
    const auto prior = Decode(File(Path(argv[9]) / "manifest.json",
                                   Sha(source, "previous_manifest_sha256")));
    const auto engine = Decode(File(Path(argv[9]) / "engine/manifest.json",
                                    Sha(prior, "engine_manifest_sha256")));
    proof = MeasureModel(Text(engine, "model_dir"));
  }
  const Path target = argv[11];
  const auto name = target.filename().string();
  Check(target.is_absolute() && target.lexically_normal() == target &&
            !name.empty() && name != "." && name != "..",
        kTarget);
  auto parent = profiles::Directory(target.parent_path());
  const auto owner = Identity(parent.Get());
  CheckDestination(parent.Get());
  const auto temp = name + ".partial";
  Check(
      !Exists(parent.Get(), name) && !mkdirat(parent.Get(), temp.c_str(), 0700),
      kTarget);
  auto stage = Child(parent.Get(), temp, false);
  const auto a = Make(kit, review, capacity, pin, argv[5], argv[6], argv[7],
                      argv[9], 0, stage.Get(), portable ? &proof : nullptr);
  const auto b = Make(kit, review, capacity, pin, argv[5], argv[6], argv[8],
                      argv[10], 1, stage.Get(), portable ? &proof : nullptr);
  Check(a.model == b.model && Same(a.models, b.models),
        "different qualification directories");
  Check(Names(stage.Get(), 2) == std::set<std::string>{"primary", "fallback"},
        kChanged);
  Sync(stage.Get());
  const auto receipt = Inspect(target.parent_path() / temp, a, b);
  verify();
  CheckDestination(parent.Get());
  Check(
      Same(Identity(profiles::Directory(target.parent_path()).Get()), owner) &&
          Same(Identity(Child(parent.Get(), temp, false).Get()),
               Identity(stage.Get())) &&
          !renameat2(parent.Get(), temp.c_str(), parent.Get(), name.c_str(),
                     RENAME_NOREPLACE),
      kTarget);
  Sync(parent.Get());
  Check(Same(Identity(profiles::Directory(target).Get()),
             Identity(stage.Get())) &&
            Same(Inspect(target, a, b), receipt),
        kChanged);
  return receipt;
}
}  // namespace

void PrintServiceUsage(const ImageKit& kit) {
  std::fprintf(stderr,
               "%s stage-pair-v30|stage-pair REVIEW_SHA REVIEW_FILE "
               "CAPACITY_FILE LIVE_DIR "
               "APPLICATION_DIR PRIMARY_IMAGES FALLBACK_IMAGES PRIMARY_BASE "
               "FALLBACK_BASE NEW_PAIR\n",
               kit.tool);
}
int RunServiceTool(int argc, char** argv, const ImageKit& kit) {
  if (argc != 12) {
    PrintServiceUsage(kit);
    return 2;
  }
  try {
    umask(0077);
    Check(geteuid() != 0, "run as the service owner");
    std::puts(Canonical(Stage(kit, argv,
                              std::string_view(argv[1]) == "stage-pair-v30"))
                  .c_str());
    return 0;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "%s rejected service pair. %s\n", kit.tool,
                 error.what());
    return 1;
  }
}
}  // namespace q4t::service::native::registration
