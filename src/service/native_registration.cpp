// Native bootstrap of an explicit STOPPED v28 installation.
#include "native_registration.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <algorithm>
#include <filesystem>

#include "native_access.h"
#include "native_managed_access.h"
#include "native_managed_limits.h"
#include "native_managed_model.h"
#include "native_managed_version.h"
#include "native_outer.h"
#include "native_recovery.h"
#include "native_package_format.h"
#include "native_approval.h"

namespace q4t::service::native::registration {
namespace {
void WorkPath(const std::string& path, const std::string& repository) {
  Check(path.starts_with(repository + "/build/") ||
            path.starts_with(repository + "/.q4t-work/"),
        kInvalid);
}

void Inventory(const std::string& path, const Json& files) {
  Check(files.IsObject() && files.object.size() <= 4096, kInvalid);
  uint64_t total = 0;
  for (const auto& [name, value] : files.object) {
    const auto file = std::filesystem::path(path + "/" + name);
    Check(!name.empty() && !name.starts_with('/') &&
              name.find('\0') == std::string::npos &&
              file.lexically_normal().string() == file.string(),
          kInvalid);
    auto parent = profiles::Directory(file.parent_path());
    OwnedFd fd(openat(parent.Get(), file.filename().c_str(),
                      O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
    struct stat info {};
    Check(!fstat(fd.Get(), &info) && S_ISREG(info.st_mode) &&
              info.st_uid == geteuid() && !(info.st_mode & 0022) &&
              info.st_size > 0 && (total += info.st_size) <= (1ULL << 30),
          kInvalid);
    std::string raw;
    profiles::VerifyFile(fd.Get(), info, Sha(files, name.c_str()),
                         512 * 1024 * 1024, &raw);
  }
}

// v28's derived control entry is excluded from the manifest to avoid a
// circular digest. Validate its bytes as an inert rollback artifact. Never
// invoke the entry or resolve its interpreter. The normalized body pin is
// derived from bundle.launcher with a 64-zero manifest placeholder.
void CheckLegacyEntry(const std::string& path, const std::string& digest,
                      const Json& interpreter) {
  const auto prefix = "#!" + Text(interpreter, "path") + "\n";
  Sha(interpreter, "sha256");
  constexpr std::string_view normalized =
      "12d22df96612efa590a4ffac747145a715885f7006bfaae690693ec2c666d285";
  auto dir = profiles::Directory(path + "/bin");
  OwnedFd file(
      openat(dir.Get(), "q4t", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
  struct stat before {
  }, after{};
  Check(!fstat(file.Get(), &before) && S_ISREG(before.st_mode) &&
            before.st_uid == geteuid() && (before.st_mode & 0122) == 0100 &&
            before.st_size == static_cast<off_t>(prefix.size() + 467),
        kInvalid);
  std::string bytes(before.st_size, '\0');
  Check(pread(file.Get(), bytes.data(), bytes.size(), 0) == before.st_size &&
            bytes.starts_with(prefix) &&
            !fstatat(dir.Get(), "q4t", &after, AT_SYMLINK_NOFOLLOW) &&
            profiles::SameFile(before, after),
        kChanged);
  auto body = bytes.substr(prefix.size());
  Check(body.compare(399, 64, digest) == 0, kChanged);
  body.replace(399, 64, 64, '0');
  Check(Digest(body) == normalized, "legacy rollback entry changed");
}

Json Core(const std::string& service, const profiles::Stamp& stamp) {
  auto roles = [](const Json& value) {
    return Object(
        {{"controller", value}, {"model", value}, {"gateway", value}});
  };
  auto empty = roles(Unsigned(0));
  auto clock = Object({{"boot_id", String(stamp.boot)},
                       {"monotonic_ns", Unsigned(stamp.ns)},
                       {"logical_ns", Unsigned(0)}});
  auto core = Object({{"version", Unsigned(1)},
                      {"policy", String("q4t-recovery-v1")},
                      {"service_id", String(service)},
                      {"revision", Unsigned(0)},
                      {"desired", String("STOPPED")},
                      {"quarantine", Json{}},
                      {"clock", clock},
                      {"generations", empty},
                      {"active", roles(Json{})},
                      {"attempts", roles(List())},
                      {"not_before", empty},
                      {"circuit_until", empty},
                      {"failures", List()},
                      {"last", Json{}}});
  recovery::Validate(core, service);
  return core;
}
Json Selection(const Bundle& bundle, const Json& clock) {
  auto hash = [&](const char* role) {
    return Member(Member(Member(bundle.bindings, role), "qualification"),
                  "capacity_sha256");
  };
  auto seed = Object(
      {{"format", String("q4t-profile-selection-v1")},
       {"revision", Unsigned(0)},
       {"registry_sha256", Member(bundle.bindings, "registry_sha256")},
       {"profiles",
        Object({{"primary", hash("primary")}, {"light", hash("light")}})},
       {"configuration", Member(bundle.manifest, "recovery_profile_policy")},
       {"selected", String("primary")},
       {"pending", Json{}},
       {"clock", clock},
       {"not_before_ns", Unsigned(0)},
       {"light_since_ns", Json{}},
       {"completed_generation", Unsigned(0)},
       {"history", List()}});
  profiles::CheckBindings(seed, bundle.bindings);
  return seed;
}

// An anonymous file makes the time-dependent first intent indivisible.
// Every subsequent byte, including the outer enable receipt, is reproducible.
void First(int dir, const std::string& bytes) {
  OwnedFd fd(openat(dir, ".", O_TMPFILE | O_WRONLY | O_CLOEXEC, 0600));
  Check(fd.Get() >= 0 && write(fd.Get(), bytes.data(), bytes.size()) ==
                             static_cast<ssize_t>(bytes.size()),
        kSync);
  Sync(fd.Get());
  const auto path = "/proc/self/fd/" + std::to_string(fd.Get());
  Check(!linkat(AT_FDCWD, path.c_str(), dir, "initialization.json",
                AT_SYMLINK_FOLLOW),
        kSync);
  Sync(dir);
}

Json Initialize(const Authority& owner, const Bundle& bundle,
                const Json& desc) {
  const auto& req = owner.req;
  const int dir = owner.Root();
  constexpr auto name = "initialization.json";
  const bool prior = Exists(dir, name);
  const auto saved = prior ? ReadJson(dir, name) : Json{};
  const auto phase = prior ? Text(saved, "phase") : "prepared";
  const bool create = phase == "prepared";
  const bool done = phase == "complete";
  Check(create || done || phase == "publishing", kInvalid);
  Check(!Exists(dir, "initialization.pending") &&
            !Exists(dir, "ledger.pending") &&
            !Exists(dir, "ledger.contract.pending") &&
            !Exists(dir, "service.switch") &&
            !Exists(dir, "service-publication.json") &&
            !Exists(dir, "service-publication") &&
            !Exists(dir, "service-publication-intents") &&
            !(create && Exists(dir, "service.json")),
        kConflict);
  profiles::Stamp stamp{SystemId("boot_id"), Now()};
  if (prior) {
    const auto& clock = Member(Member(saved, "core"), "clock");
    stamp = {Text(clock, "boot_id"), Integer(clock, "monotonic_ns")};
  } else {
    for (const auto& entry : Names(dir, 5))
      Check(entry == "publication.lock" || entry == "deployment.lock" ||
                entry == "guardian.lock" || entry == "outer-management.lock" ||
                entry == "outer-runtime.lock",
            kConflict);
  }
  auto core = Core(req.service, stamp);
  auto value = Object({{"format", String("q4t-service-initialization-v1")},
                       {"binding", owner.Binding()},
                       {"descriptor", desc},
                       {"core", core},
                       {"phase", String(phase)}});
  if (prior)
    Check(Same(value, saved), kConflict);
  else
    First(dir, Canonical(value));
  Sync(dir);
  owner.Verify();
  auto ensure = [&](const char* key, const Json& expected) {
    if (create)
      Persist(dir, key, Canonical(expected));
    else
      Check(Same(ReadJson(dir, key), expected), kChanged);
  };
  ensure("writer.lock", Object({{"version", Unsigned(1)},
                                {"service_id", String(req.service)}}));
  ensure("ledger.json",
         Object({{"sha256", String(Digest(Canonical(core)))},
                 {"previous_sha256", Json{}},
                 {"state", core},
                 {"service_contract", String("q4t-service-state-v2")}}));
  recovery::Writer writer(req.state, req.service, dir,
                          recovery::RecoveryMode::kExistingManaged);
  Check(Same(writer.ManagedSnapshot(), core), kChanged);
  const auto outer = outer::Initial(req.service, stamp);
  ensure("outer-initialization.json",
         Object({{"format", String("q4t-outer-initialization-v1")},
                 {"binding", owner.Binding()},
                 {"initial", outer},
                 {"phase", String("complete")}}));
  std::vector<std::unique_ptr<Journal>> journals;
  auto seed = [&](Kind kind, const Json& policy) {
    Journal::Seed(owner, kind, policy, create);
    journals.push_back(std::make_unique<Journal>(owner, kind));
    journals.back()->Clean();
  };
  seed(Kind::Outer, outer);
  seed(Kind::Access, bundle.access);
  seed(Kind::Limits, bundle.limits);
  seed(Kind::Usage, Object({{"version", Unsigned(1)},
                            {"revision", Unsigned(0)},
                            {"phase", String("empty")},
                            {"generation", Unsigned(0)},
                            {"owner", Json{}},
                            {"started_ns", String("0")},
                            {"source", Json{}},
                            {"snapshot", Json{}}}));
  seed(Kind::Selection, Selection(bundle, Member(core, "clock")));
  seed(Kind::Deployment, Object({{"version", Unsigned(1)},
                                 {"revision", Unsigned(0)},
                                 {"phase", String("stable")},
                                 {"current", desc},
                                 {"target", Json{}},
                                 {"request", Json{}},
                                 {"seeds", List()},
                                 {"history", List()}}));
  Child(dir, "runs", create);
  auto advance = [&](const char* next) {
    auto before = value;
    Set(value, "phase", String(next));
    Persist(dir, name, Canonical(value), &before);
  };
  if (create) advance("publishing");
  // Once publishing starts a missing journal can never be seeded again.
  owner.Verify();
  for (const auto& journal : journals) journal->Clean();
  writer.ManagedSnapshot();
  if (done) Check(Exists(dir, "service.json"), kChanged);
  Persist(dir, "service.json", Canonical(desc));
  if (!done) advance("complete");
  owner.Verify();
  return Object({{"initialized", Boolean(true)},
                 {"replayed", Boolean(done)},
                 {"desired", String("STOPPED")},
                 {"service_id", String(req.service)},
                 {"automatic_start", Boolean(false)},
                 {"model_actions", Boolean(false)}});
}
}  // namespace

Bundle::Bundle(const Request& request, const Json& desc) {
  const auto path = Text(desc, "package");
  digest = Sha(desc, "manifest_sha256");
  manifest = Decode(File(path + "/manifest.json", digest));
  const auto repository = Text(manifest, "repository");
  if (!request.offline) WorkPath(request.state, repository);
  if (!request.root.empty()) {
    Check(request.root == repository + "/build" ||
              request.root.starts_with(repository + "/build/") ||
              request.root.starts_with(repository + "/.q4t-work/"),
          kInvalid);
  }
  const bool current = package::Native(manifest);
  // v28 pins the deployment and outer recovery readers needed to return to
  // the original control plane. Verify their sealed bytes without running them.
  const auto& files = Member(manifest, "files");
  if (!current) {
    for (auto key :
         {"deployment", "outer_manager", "outer_runtime", "outer_daemon",
          "root_checkpoints", "root_transfer", "root_version_policy",
          "profile_policy", "publication", "initialization"}) {
      auto name = std::string("source/tools/serve_recovery/") + key + ".py";
      Sha(files, name.c_str());
    }
  }
  Check(Flag(manifest, "weight_shards_rehashed") ==
            (Integer(manifest, "version") == 30),
        kInvalid);
  retired = !request.retire.empty() &&
            (digest == kRev798Primary || digest == kRev798Fallback);
  if (retired)
    Check(request.revision == 798 && !request.offline &&
              (digest != kRev798Primary || path == request.retire),
          kConflict);
  const auto approved =
      ManagedProfiles::Inspect(path, digest, retired ? "" : request.model,
                               request.state, request.offline_models, retired);
  bindings = approved.bindings;
  capabilities = approved.capabilities_;
  interruption = approved.interruption_;
  const auto gateway = approved.Gateway(path);
  limits = Member(gateway, "backend_policy");
  const auto& clients = Member(Member(gateway, "policy"), "clients");
  Check(clients.IsArray() && !clients.array.empty(), kInvalid);
  auto rows = List();
  auto owners = Object({});
  for (const auto& row : clients.array) {
    const auto key = ingress::AccessKeyDigest(Text(row, "api_key"));
    const auto& id = Member(row, "id");
    owners.object.emplace_back(key, id);
    rows.array.push_back(
        Object({{"id", id}, {"key_sha256", List({String(key)})}}));
  }
  access = Object({{"version", Unsigned(1)},
                   {"revision", Unsigned(0)},
                   {"clients", rows},
                   {"key_owners", owners}});
  engine = Decode(File(path + "/engine/manifest.json",
                       Sha(manifest, "engine_manifest_sha256")));
  // The legacy engine descriptor always carries false here. Only the
  // separate deployment acceptance is evidence for a managed release.
  Check(
      Text(engine, "repository") == repository &&
          !Flag(engine, "managed_service_accepted") &&
          ManagedProfiles::ProcessLease(path, digest) ==
              ManagedProfiles::ProcessLease(request.package, request.manifest),
      kInvalid);
  if (current) {
    package::Binding(manifest, engine);
  } else {
    Check(Same(Member(engine, "python"), Member(manifest, "python")), kChanged);
    CheckLegacyEntry(path, digest, Member(manifest, "python"));
  }
  Inventory(path, Member(manifest, "files"));
  Inventory(path + "/engine", Member(engine, "files"));
  Clients(access, limits);
}

void Bundle::Clients(const Json& keys, const Json& quotas) const {
  managed_access::Parse(keys);
  managed_limits::Parse(quotas);
  const auto& base = Member(limits, "clients").array;
  const auto& clients = Member(quotas, "clients").array;
  Check(clients.size() >= base.size() &&
            Flag(quotas, "fair_queue") == Flag(limits, "fair_queue") &&
            (Integer(quotas, "revision") || Same(quotas, limits)),
        kConflict);
  uint64_t inflight = 0;
  std::set<std::string> known;
  for (size_t i = 0; i < clients.size(); ++i) {
    auto id = Text(clients[i], "id");
    Check(i >= base.size() || id == Text(base[i], "id"), kConflict);
    known.insert(id);
    inflight += Integer(clients[i], "max_inflight");
  }
  const auto& capacity = Member(Member(engine, "settings"), "profile");
  Check(!Flag(quotas, "fair_queue") ||
            (Integer(capacity, "max_queued_requests") >= clients.size() &&
             Integer(capacity, "max_inflight_requests") >= inflight),
        kConflict);
  for (const auto& row : Member(keys, "clients").array)
    Check(known.contains(Text(row, "id")), kConflict);
}

void Bundle::Compatible(const Bundle& next, bool stopped_transfer) const {
  Check(retired == next.retired, kChanged);
  for (auto key :
       {"repository", "lock_path", "recovery_profile_policy", "model_assets"})
    Check(Same(Member(manifest, key), Member(next.manifest, key)), kChanged);
  Check(
      Same(Member(engine, "settings"), Member(next.engine, "settings")) &&
          Same(Member(engine, "model_files"),
               Member(next.engine, "model_files")) &&
          Same(Member(Member(manifest, "recovery_profiles"), "profiles"),
               Member(Member(next.manifest, "recovery_profiles"), "profiles")),
      kChanged);
  auto from = Sha(bindings, "registry_sha256");
  auto to = Sha(next.bindings, "registry_sha256");
  const bool native = package::Native(manifest);
  const bool target = package::Native(next.manifest);
  if (native || target) {
    if (digest == next.digest) return;
    Check(Same(access, next.access) && Same(limits, next.limits), kChanged);
    if (native && target) {
      const auto approved = ReadApproval(digest);
      const auto& payloads = Member(approved.direction, "payloads");
      Check(
          Sha(Member(payloads, "fallback"), "manifest_sha256") == next.digest &&
              Digest(Canonical(AutomaticPermit(*this, next))) ==
                  Sha(approved.direction, "compatibility_sha256"),
          kChanged);
    } else {
      Check(stopped_transfer, "versioned stopped transfer required");
      CheckBridgePolicies(*this, next);
      ReadApproval(native ? digest : next.digest,
                   native ? next.digest : digest);
    }
    return;
  }
  if (from == to) return;
  // Exact v28 registry pairs reviewed by the existing migration verifier.
  // A future qualification cannot inherit the permit by matching a format.
  constexpr std::string_view primary =
      "ea83f5983073fbf5aa89b810e364bec7bb03d72208fe31892e79f9d59d1d880b";
  constexpr std::string_view fallback =
      "ef916d00a7ab9139c32d86c08dc626638e41a63cf7dc82ee9edbd914c40ed596";
  constexpr std::string_view policy =
      "fe797eb412c5684edbacea0ec25b7401b4486e6570577375e78ca05f8f599b9d";
  Check((from == primary || from == fallback || from == kRev794) &&
            (to == primary || to == fallback) &&
            Sha(bindings, "policy_sha256") == policy,
        "managed migration needs qualification");
}

Authority::Authority(const Request& request, int lease, bool initial)
    : req(request),
      state_(recovery::StateRoot(req.state)),
      lease_(lease),
      path_(ManagedProfiles::ProcessLease(req.package, req.manifest)) {
  if (initial && !Exists(Root(), "initialization.json")) {
    for (const auto& entry : Names(Root(), 5))
      Check(entry == "publication.lock" || entry == "deployment.lock" ||
                entry == "guardian.lock" || entry == "outer-management.lock" ||
                entry == "outer-runtime.lock",
            kConflict);
  }
  for (const auto* name :
       {"publication.lock", "deployment.lock", "outer-management.lock",
        "outer-runtime.lock", "guardian.lock"}) {
    const auto flags = O_NOFOLLOW | O_RDWR | O_CLOEXEC | O_NONBLOCK;
    const bool create = initial && !Exists(Root(), "initialization.json");
    // A pre-native deployment may never have had an outer owner.
    if (!initial && std::string_view(name) == "outer-runtime.lock" &&
        !Exists(Root(), name))
      continue;
    OwnedFd fd(openat(Root(), name, flags | (create ? O_CREAT : 0), 0600));
    Check(fd.Get() >= 0 && !flock(fd.Get(), LOCK_EX | LOCK_NB),
          "managed installation busy");
    locks_.emplace(name, std::move(fd));
  }
  Verify();
}
void Authority::Verify() const {
  Check(
      Same(Identity(Root()), Identity(recovery::StateRoot(req.state).Get())) &&
          CheckInheritedLease(lease_, path_).ok() && RecoveryClear(path_),
      kChanged);
  if (Exists(Root(), kOperation))
    Check(!req.operation.empty() &&
              Same(ReadJson(Root(), kOperation), Operation()),
          "pending deployment requires exact resume");
  // A registered version cycle needs a coordinated root checkpoint transfer.
  // Do not write a publication alone or infer an absent cycle from corruption.
  Check(req.first || versions::Present(Root()) == !req.cycle.empty(),
        "managed version transfer required");
  for (const auto& [name, fd] : locks_) {
    struct stat held {
    }, named{};
    Check(!fstat(fd.Get(), &held) && S_ISREG(held.st_mode) &&
              held.st_uid == geteuid() && held.st_nlink == 1 &&
              (held.st_mode & 07777) == 0600 &&
              !fstatat(Root(), name.c_str(), &named, AT_SYMLINK_NOFOLLOW) &&
              profiles::SameFile(held, named),
          kChanged);
  }
}
Json Authority::Binding() const {
  return Object({{"service_id", String(req.service)},
                 {"state_directory", String(req.state)},
                 {"state_identity", Identity(Root())}});
}

void CheckInitial(const Authority& owner, const Json& descriptor) {
  auto intent = ReadJson(owner.Root(), "initialization.json");
  const auto& clock = Member(Member(intent, "core"), "clock");
  auto seed = Core(owner.req.service,
                   {Text(clock, "boot_id"), Integer(clock, "monotonic_ns")});
  Check(Integer(descriptor, "deployment_revision") == 1 &&
            Same(intent,
                 Object({{"format", String("q4t-service-initialization-v1")},
                         {"binding", owner.Binding()},
                         {"descriptor", descriptor},
                         {"core", seed},
                         {"phase", String("complete")}})),
        kConflict);
}

Json Execute(const std::string& action,
             const std::map<std::string, std::string>& options, int lease) {
  const bool init = action == "managed-init";
  const bool rollback = action == "managed-rollback";
  Request req{};
  req.first = action == "managed-register";
  req.repair = action == "managed-deploy";
  req.replay = action == "managed-replay-version";
  const bool plan = action == "managed-deployment-plan";
  const bool maintenance =
      plan || action == "managed-archive" || action == "managed-restore";
  if (req.repair || (maintenance && !plan)) {
    Json args = Object({});
    for (const auto& [key, value] : options)
      args.object.emplace_back(key, String(value));
    req.operation = Digest(action + "\n" + Canonical(args));
  }
  const bool transfer = options.contains("--version-cycle-id");
  size_t count = init ? 6 : (rollback ? 10 : 11) + (transfer ? 2 : 0);
  if (req.first) count = 12;
  if (req.repair) count = 17;
  if (maintenance) count = plan ? 8 : 9;
  if (options.contains("--retire-rev798")) {
    Check(maintenance || req.repair, kInvalid);
    req.retire = options.at("--retire-rev798");
    Check(!req.retire.empty(), kInvalid);
    ++count;
  }
  if (req.replay) count = 8;
  Check(options.size() == count, kInvalid);
  req.state = options.at("--state");
  req.service = options.at("--service-id");
  req.package = options.at("--package");
  req.manifest = options.at("--manifest-sha256");
  req.model = options.at("--model-dir");
  if (!req.retire.empty()) {
    // The CLI pins the executing dispatcher to the NEW root before dispatch.
    // Only the old, exact pair may supply an archived history.
    Check(
        options.at("--expected-revision") == "798" &&
            Integer(Decode(File(req.package + "/manifest.json", req.manifest)),
                    "version") == 30,
        kInvalid);
    if (req.repair)
      Check(options.at("--expected-manifest-sha256") == kRev798Primary,
            kInvalid);
    if (maintenance) {
      Check(ManagedProfiles::ProcessLease(req.package, req.manifest) ==
                ManagedProfiles::ProcessLease(req.retire, kRev798Primary),
            kInvalid);
      if (!plan) ReadApproval(req.manifest, kRev798Primary);
      req.package = req.retire;
      req.manifest = kRev798Primary;
    }
  }
  if (!maintenance && !req.replay) req.id = options.at("--request-id");
  if (req.first || req.repair) {
    req.fallback = options.at("--fallback-package");
    req.fallback_manifest = options.at("--fallback-manifest-sha256");
    req.fallback_release = options.at("--fallback-release");
    req.fallback_hash = options.at("--fallback-release-sha256");
    Check(AccessHash(req.fallback_manifest) && AccessHash(req.fallback_hash),
          kInvalid);
    req.target_cycle = req.id;
  }
  if (maintenance || req.first || req.replay) {
    req.root = options.at("--root");
    req.revision = Number(options.at("--expected-revision"), (1ULL << 53) - 3);
    Check(req.revision && !(req.revision % 2) && AccessUuid(req.service),
          kInvalid);
    if (maintenance || req.replay) {
      req.cycle = options.at("--version-cycle-id");
      Check(AccessUuid(req.cycle), kInvalid);
      if (maintenance && !plan) {
        req.plan = options.at("--plan-sha256");
        Check(AccessHash(req.plan), kInvalid);
      }
    } else {
      Check(AccessUuid(req.id), kInvalid);
    }
    auto selected = Object({{"package", String(req.package)},
                            {"manifest_sha256", String(req.manifest)}});
    Bundle bundle(req, selected);
    Authority owner(req, lease, false);
    if (req.replay) return ReplayVersion(owner, bundle);
    return maintenance ? Capacity(owner, action) : Register(owner, bundle);
  }
  Check(!req.repair || transfer, kInvalid);
  Check(AccessUuid(req.service) && AccessUuid(req.id), kInvalid);
  if (!init) {
    req.root = options.at("--root");
    req.revision = Number(options.at("--expected-revision"), (1ULL << 53) - 3);
    req.expected = options.at("--expected-manifest-sha256");
    Check(!(req.revision % 2) && AccessHash(req.expected), kInvalid);
    if (transfer) {
      req.cycle = options.at("--version-cycle-id");
      if (req.repair) {
        req.version_revision =
            Number(options.at("--expected-version-revision"), (1ULL << 53) - 2);
      } else {
        req.target_cycle = options.at("--target-version-cycle-id");
      }
      Check(req.revision && req.manifest != req.expected &&
                req.cycle != req.target_cycle && AccessUuid(req.cycle) &&
                AccessUuid(req.target_cycle),
            kInvalid);
    }
    if (rollback) {
      req.rollback = options.at("--generation-sha256");
      Check(req.revision && AccessHash(req.rollback), kInvalid);
    } else {
      req.release = options.at("--release");
      req.release_hash = options.at("--release-sha256");
      Check(AccessHash(req.release_hash), kInvalid);
    }
  }
  auto desc = Object({{"version", Unsigned(2)},
                      {"service_id", String(req.service)},
                      {"package", String(req.package)},
                      {"manifest_sha256", String(req.manifest)},
                      {"deployment_revision", Unsigned(1)},
                      {"deployment_id", String(req.id)}});
  deployment::Descriptor(desc, req.service);
  const Bundle target(req, desc);
  Authority owner(req, lease, init);
  return init ? Initialize(owner, target, desc) : Publish(owner, target);
}
}  // namespace q4t::service::native::registration
