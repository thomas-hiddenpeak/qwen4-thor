// The public selection can still say "primary" between a durable switch
// and the first confirmed fallback generation. Never refund that switch.
#include "native_managed_version.h"

#include "native_access.h"
#include "native_version_history.h"
#include "native_package_format.h"
#include "native_approval.h"

namespace q4t::service::native::versions {
namespace {
namespace r = registration;
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using profiles::Sha;
using r::Same;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kInvalid = "invalid managed version cycle";
constexpr auto kChanged = "managed version binding changed";
constexpr auto kPending = "managed version transaction needs recovery";
constexpr auto kProtected = "managed version recovery exhausted";
constexpr const char* kRoles[] = {"controller", "model", "gateway"};

void Fault(const Json& fault, const Json& payload) {
  const auto role = Text(fault, "role");
  const auto kind = Text(fault, "kind");
  auto signal = Integer(fault, "signal");
  Check(w::HasKeys(fault, {"role", "generation", "boot_id", "payload_sha256",
                           "kind", "fingerprint", "signal"}) &&
            (role == "model" || role == "controller" || role == "gateway") &&
            Integer(fault, "generation") &&
            AccessUuid(Text(fault, "boot_id")) &&
            Sha(fault, "payload_sha256") == Sha(payload, "manifest_sha256") &&
            ((kind == "native_process_signal" &&
              (signal == 4 || signal == 6 || signal == 11)) ||
             (kind == "execution_contract_failure" && !signal)),
        kInvalid);
  Sha(fault, "fingerprint");
}

const Json& Generations(const Json& row) {
  const auto& value = Member(row, "generations");
  Check(w::HasKeys(value, {"controller", "model", "gateway"}), kInvalid);
  for (auto role : kRoles) Integer(value, role);
  return value;
}

void Registry(const Json& reg) {
  const auto& payloads = Member(reg, "payloads");
  Check(
      w::HasKeys(reg, {"format", "cycle_id", "root_manifest_sha256", "payloads",
                       "compatibility_sha256", "qualification_sha256"}) &&
          Text(reg, "format") == "q4t-version-registry-v1" &&
          AccessUuid(Text(reg, "cycle_id")) &&
          w::HasKeys(payloads, {"primary", "fallback"}),
      kInvalid);
  for (auto key :
       {"root_manifest_sha256", "compatibility_sha256", "qualification_sha256"})
    Sha(reg, key);
  for (auto role : {"primary", "fallback"}) {
    const auto& item = Member(payloads, role);
    Check(w::HasKeys(item, {"manifest_sha256", "binding_sha256"}), kInvalid);
    Sha(item, "binding_sha256");
  }
  Check(Sha(Member(payloads, "primary"), "manifest_sha256") !=
            Sha(Member(payloads, "fallback"), "manifest_sha256"),
        kInvalid);
}
}  // namespace

void Validate(const Json& policy) {
  const auto& reg = Member(policy, "registry");
  Registry(reg);
  const auto& payloads = Member(reg, "payloads");
  const auto& events = Member(policy, "faults");
  const auto& intent = Member(policy, "switch");
  const auto& completed = Member(policy, "completed");
  const auto& terminal = Member(policy, "terminal_fault");
  Check(w::HasKeys(policy,
                   {"format", "revision", "registry", "boot_id", "selected",
                    "faults", "switch", "completed", "terminal_fault"}) &&
            Text(policy, "format") == "q4t-version-selection-v1" &&
            AccessUuid(Text(policy, "boot_id")) &&
            Text(policy, "selected") ==
                (completed.IsNull() ? "primary" : "fallback") &&
            events.IsArray() && Canonical(policy).size() <= 16 * 1024,
        kInvalid);
  const auto revision = Integer(policy, "revision");
  if (intent.IsNull()) {
    Check(events.array.empty() && completed.IsNull() && terminal.IsNull(),
          kInvalid);
    return;
  }
  Check(revision && events.array.size() == 1 &&
            w::HasKeys(intent, {"request_id", "fault", "generations"}) &&
            AccessUuid(Text(intent, "request_id")) &&
            Same(Member(intent, "fault"), events.array.front()),
        kInvalid);
  const auto& fault = events.array.front();
  Fault(fault, Member(payloads, "primary"));
  const auto& before = Generations(intent);
  Check(Integer(before, Text(fault, "role").c_str()) ==
            Integer(fault, "generation"),
        kInvalid);
  const auto& fallback = Member(payloads, "fallback");
  if (!completed.IsNull()) {
    Check(
        w::HasKeys(completed, {"generations", "binding_sha256"}) &&
            Sha(completed, "binding_sha256") == Sha(fallback, "binding_sha256"),
        kInvalid);
    const auto& after = Generations(completed);
    for (auto role : kRoles)
      Check(Integer(after, role) > Integer(before, role), kInvalid);
  }
  if (!terminal.IsNull()) {
    Fault(terminal, fallback);
    Check(Integer(terminal, "generation") >
              Integer(before, Text(terminal, "role").c_str()),
          kInvalid);
  }
}

bool Present(int root) {
  for (auto name :
       {"native-version-bootstrap.json", "native-version-bootstrap.json.new",
        "version-registrations", "version-registrations-reserve",
        "version-selection.json", "version-selection", "version-checkpoints",
        "version-checkpoints-reserve", "version-selection.json.pending",
        "version-selection.json.new", "root-version-transfer.json",
        "root-version-transfer.json.new"})
    if (r::Exists(root, name)) return true;
  return false;
}

namespace detail {
void Extends(const Json& prior, const Json& current) {
  const auto previous = Integer(prior, "revision");
  const auto live = Integer(current, "revision");
  Check(Same(Member(prior, "registry"), Member(current, "registry")) &&
            previous <= live && (previous != live || Same(prior, current)),
        kChanged);
  for (auto name : {"switch", "completed", "terminal_fault"})
    Check(Member(prior, name).IsNull() ||
              Same(Member(prior, name), Member(current, name)),
          kChanged);
}

void Intent(const Json& row, const Json& binding, const std::string& cycle,
            const Json& head) {
  const auto& reg = Member(row, "registration");
  const auto& registry = Member(reg, "registry");
  const auto& seed = Member(row, "candidate");
  const auto& previous = Member(row, "previous");
  const auto revision = Integer(seed, "revision");
  Validate(seed);
  Check(w::HasKeys(row, {"format", "binding", "registration", "previous",
                         "candidate"}) &&
            Text(row, "format") == "q4t-version-registration-intent-v1" &&
            Same(Member(row, "binding"), binding) &&
            w::HasKeys(reg, {"format", "root", "registry", "bootstrap_boot_id",
                             "fallback_acceptance", "payloads"}) &&
            Text(reg, "format") == "q4t-version-registration-v1" &&
            Canonical(reg).size() <= 16 * 1024 &&
            Text(registry, "cycle_id") == cycle &&
            Same(Member(seed, "registry"), registry) &&
            Text(seed, "boot_id") == Text(reg, "bootstrap_boot_id") &&
            Member(seed, "switch").IsNull() &&
            revision <= Integer(head, "revision"),
        kChanged);
  auto active = Text(Member(head, "registry"), "cycle_id");
  if (cycle == active) {
    Extends(seed, head);
    // Each retained operation required its own durable revision.
    uint64_t minimum = revision;
    for (auto name : {"switch", "completed", "terminal_fault"})
      if (!Member(head, name).IsNull()) ++minimum;
    Check(Integer(head, "revision") >= minimum, kChanged);
  } else {
    Check(revision < Integer(head, "revision"), kChanged);
  }
  if (previous.IsNull()) {
    Check(!revision, kChanged);
    return;
  }
  Validate(previous);
  const auto& old = Member(previous, "registry");
  Check(Integer(previous, "revision") + 1 == revision &&
            Text(old, "cycle_id") != cycle &&
            (Sha(old, "root_manifest_sha256") !=
                 Sha(registry, "root_manifest_sha256") ||
             !Same(Member(Member(old, "payloads"), "primary"),
                   Member(Member(registry, "payloads"), "primary"))),
        kChanged);
  if (Text(old, "cycle_id") == active) Extends(previous, head);
}

Snapshot History(int root, const Json& binding, const Json& policy,
                 const r::Request* transfer) {
  Snapshot out;
  const auto active = Text(Member(policy, "registry"), "cycle_id");
  // The v28 family marker may already be visible before the native
  // registration has been fully verified. Only its issuer can finish it.
  const bool bootstrap = transfer && transfer->first;
  Check(bootstrap || !r::Exists(root, "native-version-bootstrap.json.new"),
        kPending);
  if (r::Exists(root, kBootstrap)) {
    const auto initial =
        r::ReadOnly(root, kBootstrap, w::kMaxFrame, out.hashes[kBootstrap]);
    Check(Text(initial, "phase") == (bootstrap ? "prepared" : "complete") &&
              Same(Member(Member(initial, "intent"), "binding"), binding),
          kPending);
  }
  for (auto name :
       {"version-selection.json.pending", "version-selection.json.new"})
    Check(!r::Exists(root, name), kPending);
  Check((transfer && !transfer->repair) ||
            !r::Exists(root, "root-version-transfer.json.new"),
        kPending);
  if (r::Exists(root, kReceipt)) {
    out.receipt = r::ReadOnly(root, kReceipt, 68 * 1024, out.hashes[kReceipt]);
  }
  const bool replay =
      transfer && !transfer->repair && !out.receipt.IsNull() &&
      Text(Member(Member(out.receipt, "transfer"), "deployment"), "request") ==
          transfer->id;
  std::set<std::string> cycles;
  for (bool reserve : {false, true}) {
    const auto pool =
        reserve ? "version-registrations-reserve" : "version-registrations";
    const auto saved =
        reserve ? "version-checkpoints-reserve" : "version-checkpoints";
    const size_t limit = reserve ? 2 : 16;
    std::map<std::string, std::string> rows;
    if (!reserve || r::Exists(root, pool)) {
      auto dir = r::Child(root, pool, false);
      for (const auto& name : r::Names(dir.Get(), limit)) {
        auto id = name.substr(0, 36);
        Check(
            AccessUuid(id) && name == id + ".json" && cycles.insert(id).second,
            kPending);
        auto row = r::ReadOnly(dir.Get(), name, 64 * 1024, rows[id]);
        // The repair registration can be durable one transaction ahead of
        // its policy. Only its exact owner may inspect that predecessor.
        if (transfer && transfer->repair && id == transfer->id &&
            id != active) {
          Check(active == transfer->cycle &&
                    Same(Member(row, "previous"), policy),
                kPending);
          rows.erase(id);
          continue;
        }
        Intent(row, binding, id, policy);
        Check(
            out.revisions.insert(Integer(Member(row, "candidate"), "revision"))
                .second,
            kChanged);
        out.hashes[std::string(pool) + "/" + name] = rows[id];
        out.cycles.emplace(id, Record{row, {}, rows[id], saved});
        if (id == active) out.selected = Member(row, "registration");
      }
    }
    if (!r::Exists(root, saved)) continue;
    auto dir = r::Child(root, saved, false);
    auto files = r::Names(dir.Get(), (replay ? 4 : 2) * limit);
    for (const auto& name : files) {
      auto id = name.substr(0, 36);
      const bool repairing =
          replay && (id == transfer->cycle || id == transfer->target_cycle);
      Check(rows.contains(id), kPending);
      if (repairing && (name == id + ".bound.new" || name == id + ".json.new"))
        continue;
      Check((name == id + ".bound" || name == id + ".json") &&
                files.contains(id + ".bound") &&
                (repairing || files.contains(id + ".json")),
            kPending);
      if (name.ends_with(".bound")) continue;
      auto marker = Object({{"format", String("q4t-version-checkpoint-v1")},
                            {"cycle_id", String(id)},
                            {"binding", binding},
                            {"registration_sha256", String(rows.at(id))}});
      auto prefix = std::string(saved) + "/" + id;
      auto bound = r::ReadOnly(dir.Get(), id + ".bound", 24 * 1024,
                               out.hashes[prefix + ".bound"]);
      auto record =
          r::ReadOnly(dir.Get(), name, 24 * 1024, out.hashes[prefix + ".json"]);
      const auto& prior = Member(record, "snapshot");
      Validate(prior);
      Check(Same(bound, marker) &&
                w::HasKeys(record, {"identity", "snapshot"}) &&
                Same(Member(record, "identity"), marker) &&
                Text(Member(prior, "registry"), "cycle_id") == id &&
                Integer(prior, "revision") <= Integer(policy, "revision"),
            kChanged);
      auto& row = out.cycles.at(id);
      Extends(Member(row.intent, "candidate"), prior);
      row.checkpoint = prior;
      if (id == active) Extends(prior, policy);
    }
  }
  Check(out.selected.IsObject(), kChanged);
  if (!out.receipt.IsNull()) CheckReceipt(out, binding, policy, replay);
  return out;
}

Json Binding(const r::Bundle& bundle, Json& evidence) {
  const auto& files = Member(bundle.manifest, "files");
  const auto& engine = bundle.engine;
  const auto& settings = Member(engine, "settings");
  const auto& plans =
      Member(Member(bundle.manifest, "recovery_profiles"), "profiles");
  auto capacities = Object({});
  evidence = Object({});
  for (auto name : {"primary", "light"}) {
    capacities.object.emplace_back(
        name, String(Digest(Canonical(Member(plans, name)))));
    auto path = std::string("profile-") + name + ".json";
    evidence.object.emplace_back(name, String(Sha(files, path.c_str())));
  }
  return Object(
      {{"binary_sha256", Member(Member(engine, "files"), "q4t")},
       {"protocol_sha256", Member(engine, "protocol_sha256")},
       {"port", Member(settings, "port")},
       {"operations_port", Member(settings, "operations_port")},
       {"profile_capacities", capacities},
       {"profile_registry_sha256", Member(bundle.bindings, "registry_sha256")},
       {"controller_sha256", String(package::Controller(bundle.manifest))},
       {"ingress_sha256", Member(files, "bin/q4t-ingress")}});
}

Json Payload(const Json& row, const Json& registered, const r::Bundle& bundle) {
  Json evidence;
  auto binding = Binding(bundle, evidence);
  const auto& descriptor = Member(row, "descriptor");
  Check(w::HasKeys(row, {"descriptor", "binding"}) &&
            w::HasKeys(descriptor, {"package", "manifest_sha256"}) &&
            Same(binding, Member(row, "binding")) &&
            Sha(registered, "manifest_sha256") ==
                Sha(descriptor, "manifest_sha256") &&
            Sha(registered, "binding_sha256") == Digest(Canonical(binding)),
        kChanged);
  return evidence;
}

void Acceptance(const Json& receipt, const Json& descriptor,
                const r::Bundle& bundle) {
  Check(w::HasKeys(receipt, {"release", "decision"}), kChanged);
  auto load = [&](const char* name) {
    const auto& item = Member(receipt, name);
    Check(w::HasKeys(item, {"path", "sha256"}), kChanged);
    return r::Decode(r::File(Text(item, "path"), Sha(item, "sha256")));
  };
  auto metadata = load("release");
  auto decision = load("decision");
  auto desc = descriptor;
  desc.object.emplace_back("service_id", Member(metadata, "service_id"));
  const auto& files = Member(bundle.engine, "files");
  const auto& accepted = Member(receipt, "decision");
  const auto record =
      Object({{"service_acceptance_sha256", Member(accepted, "sha256")},
              {"manifest_sha256", Member(descriptor, "manifest_sha256")},
              {"engine_binary_sha256", Member(files, "q4t")},
              {"engine_release_sha256", Member(files, "q4t.release.json")}});
  deployment::CheckAcceptance(Text(metadata, "state"), desc, record, metadata,
                              decision);
  const auto& business = Member(decision, "actual_business");
  auto status = Text(business, "status");
  // Both group observations must be real, completed, tenant-isolated
  // responses. A prefixed status alone cannot qualify a new release.
  const auto source = Text(metadata, "source_head");
  if (package::Native(bundle.manifest)) {
    const auto engine = r::Decode(
        r::File(Text(descriptor, "package") + "/engine/acceptance.json",
                Sha(files, "acceptance.json")));
    const auto role = status == "PASS_PACKAGED_RESPONSES_GROUP_PRIMARY"
                          ? "PRIMARY"
                          : "FALLBACK";
    Check(Text(engine, "source_commit") == source &&
              Text(engine, "status") ==
                  std::string("PASS_NATIVE_") + role + "_TLS_PRIMARY_LIGHT",
          kChanged);
  }
  Check(Integer(metadata, "version") == 1 &&
            Text(metadata, "profile") == Text(bundle.manifest, "profile") &&
            source.size() == 40 &&
            source.find_first_not_of("0123456789abcdef") == std::string::npos &&
            Text(decision, "source_head") == source &&
            (status == "PASS_PACKAGED_RESPONSES_GROUP_PRIMARY" ||
             status == "PASS_PACKAGED_RESPONSES_GROUP_FALLBACK") &&
            status == Text(decision, "status") &&
            Text(decision, "acceptance") == "ACCEPT_" + status.substr(5) &&
            Integer(business, "model_starts") > 0 &&
            Integer(business, "model_requests") >= 2 &&
            Integer(business, "http_requests") >=
                Integer(business, "model_requests") &&
            Flag(business, "answer_matches") &&
            Flag(business, "stored_matches") &&
            !Text(business, "answer").empty() &&
            !Text(business, "citation").empty() &&
            Text(business, "last_event") == "response.completed" &&
            Integer(business, "foreign_status") == 404,
        "incomplete package business qualification");
  Check(Text(metadata, "acceptance_record") == Text(accepted, "path") &&
            Text(decision, "acceptance") == Text(metadata, "acceptance") &&
            Sha(decision, "manifest_sha256") ==
                Sha(descriptor, "manifest_sha256") &&
            Sha(decision, "engine_binary_sha256") == Sha(files, "q4t") &&
            !Flag(business, "env_abort"),
        kChanged);
  for (auto name : {"sources_unchanged", "owned_processes_gone", "ports_free",
                    "lock_released"})
    Check(Flag(Member(business, "postflight"), name), kChanged);
}

// Reject unknown directional pins before opening the secondary package.
std::pair<std::string, std::string> Pins(const std::string& manifest,
                                         const std::string& alternate,
                                         const std::string& release) {
  if (manifest != r::kLegacyPrimary && manifest != r::kLegacyFallback) {
    auto approved = r::ReadApproval(manifest);
    const auto& pair = Member(approved.direction, "payloads");
    Check(Sha(Member(pair, "fallback"), "manifest_sha256") == alternate &&
              approved.alternate == release,
          kChanged);
    return {Sha(approved.direction, "compatibility_sha256"),
            Sha(approved.direction, "qualification_sha256")};
  }
  // Exact v28 source and target reviewed with automatic=true. An ordinary
  // stopped migration permit or a matching capacity is insufficient.
  constexpr auto primary = r::kLegacyPrimary;
  constexpr auto fallback = r::kLegacyFallback;
  const bool reverse = manifest == fallback;
  const std::string_view permit =
      reverse
          ? "c66bf3d272b0a4feee0a0701eb79762bd8a5ba22c0e9b30f0051c3818cdbaba3"
          : "28d20799ca6566daa938e3370d614bfd9170aaa10b0d2b0689001b015103e2dc";
  const std::string_view qualification =
      reverse
          ? "6f3e026310f94bfb481a4e40b06520e02fc7d61c5e5fd1e3705feaab5df2486d"
          : "d83b1935a69c7f292dfaf758deed10f19c4eda700a159d8a592572dbaa479a14";
  Check((reverse || manifest == primary) &&
            alternate == (reverse ? primary : fallback),
        "unqualified managed version pair");
  return {std::string(permit), std::string(qualification)};
}

Json ServiceReceipt(const std::string& path, const std::string& hash) {
  auto entry = [](const std::string& file, const std::string& sha) {
    return Object({{"path", String(file)}, {"sha256", String(sha)}});
  };
  auto metadata = r::Decode(r::File(path, hash));
  return Object({{"release", entry(path, hash)},
                 {"decision", entry(Text(metadata, "acceptance_record"),
                                    Sha(metadata, "acceptance_sha256"))}});
}

// The stopped operator creates the same bytes that the old and new
// controllers independently qualify. Never trust a supplied registry.
Json Prepare(const r::Request& req, const std::string& boot) {
  const auto [permit_pin, qualification_pin] =
      Pins(req.manifest, req.fallback_manifest, req.fallback_hash);
  auto receipt = ServiceReceipt(req.fallback_release, req.fallback_hash);
  auto descriptor = [](const std::string& path, const std::string& hash) {
    return Object(
        {{"package", String(path)}, {"manifest_sha256", String(hash)}});
  };
  const auto root = descriptor(req.package, req.manifest);
  const auto alt = descriptor(req.fallback, req.fallback_manifest);
  r::Bundle a(req, root), b(req, alt);
  a.Compatible(b);
  Acceptance(receipt, alt, b);
  Json stores = Object({}), pairs = Object({}), proofs = Object({});
  auto add = [&](const char* key, const Json& desc, const r::Bundle& bundle) {
    Json evidence;
    auto binding = Binding(bundle, evidence);
    proofs.object.emplace_back(key, evidence);
    stores.object.emplace_back(
        key, Object({{"descriptor", desc}, {"binding", binding}}));
    pairs.object.emplace_back(
        key, Object({{"manifest_sha256", Member(desc, "manifest_sha256")},
                     {"binding_sha256", String(Digest(Canonical(binding)))}}));
    return Sha(binding, "binary_sha256");
  };
  auto primary = add("primary", root, a);
  auto fallback = add("fallback", alt, b);
  auto proof = Object({{"service_acceptance", receipt}, {"profiles", proofs}});
  const auto qualification = Digest(Canonical(proof));
  const auto permit = Digest(Canonical(r::AutomaticPermit(a, b)));
  Check(primary != fallback && qualification == qualification_pin &&
            permit == permit_pin,
        kChanged);
  if (package::Native(a.manifest))
    r::CheckApprovedPair(a, b, receipt, pairs, permit, qualification);
  auto registry =
      Object({{"format", String("q4t-version-registry-v1")},
              {"cycle_id", String(req.id)},
              {"root_manifest_sha256", String(req.manifest)},
              {"payloads", pairs},
              {"compatibility_sha256", String(std::string(permit))},
              {"qualification_sha256", String(std::string(qualification))}});
  return Object({{"format", String("q4t-version-registration-v1")},
                 {"root", root},
                 {"registry", registry},
                 {"bootstrap_boot_id", String(boot)},
                 {"fallback_acceptance", receipt},
                 {"payloads", stores}});
}

Json Qualify(const Json& reg, const r::Request& request) {
  const auto& registry = Member(reg, "registry");
  const auto& pair = Member(registry, "payloads");
  const auto& items = Member(reg, "payloads");
  const auto& first = Member(items, "primary");
  const auto& second = Member(items, "fallback");
  const auto& root = Member(reg, "root");
  const auto& backup = Member(second, "descriptor");
  const auto permit = Sha(registry, "compatibility_sha256");
  const auto qualification = Sha(registry, "qualification_sha256");
  Check(w::HasKeys(items, {"primary", "fallback"}) &&
            Same(root, Member(first, "descriptor")) &&
            Text(root, "package") == request.package &&
            Sha(root, "manifest_sha256") == request.manifest &&
            Sha(registry, "root_manifest_sha256") == request.manifest,
        "unqualified managed version pair");
  const auto [expected, proof_pin] = Pins(
      request.manifest, Sha(backup, "manifest_sha256"),
      Sha(Member(Member(reg, "fallback_acceptance"), "release"), "sha256"));
  Check(permit == expected && qualification == proof_pin, kChanged);
  r::Bundle a(request, root), b(request, backup);
  a.Compatible(b);
  auto evidence =
      Object({{"primary", Payload(first, Member(pair, "primary"), a)},
              {"fallback", Payload(second, Member(pair, "fallback"), b)}});
  const auto& receipt = Member(reg, "fallback_acceptance");
  if (package::Native(a.manifest))
    r::CheckApprovedPair(a, b, receipt, pair, permit, qualification);
  auto proof =
      Object({{"service_acceptance", receipt}, {"profiles", evidence}});
  Check(Digest(Canonical(proof)) == qualification &&
            Digest(Canonical(r::AutomaticPermit(a, b))) == permit,
        kChanged);
  Acceptance(receipt, backup, b);
  return Object({{"primary", a.bindings},
                 {"fallback", b.bindings},
                 {"probe_sha256",
                  Member(Member(a.manifest, "files"), "bin/q4t-cuda-probe")}});
}
}  // namespace detail
using detail::History;
using detail::Qualify;

Gate::Gate(int root, const std::string& state, const std::string& service,
           const std::string& package, const std::string& manifest,
           const std::string& model, const std::string& writer_cycle)
    : root_(root) {
  Check(!r::Exists(root, r::kOperation), kPending);
  if (!Present(root)) {
    Check(writer_cycle.empty(), kChanged);
    return;
  }
  binding_ = Object({{"state_directory", String(state)},
                     {"service_id", String(service)},
                     {"state_identity", r::Identity(root)}});
  journal_ = std::make_unique<Journal>(
      profiles::Binding{state, service, {}, root}, !writer_cycle.empty());
  const auto snapshot = History(root, binding_, journal_->Current());
  count_ = snapshot.revisions.size();
  history_ = snapshot.DigestOf();
  r::Request request;
  request.state = state;
  request.service = service;
  request.package = package;
  request.manifest = manifest;
  request.model = model;
  qualify_ = [reg = snapshot.selected, request, root] {
    // The publication view separately verifies the on-disk generation.
    // Check its root release against the same administrator record used
    // for the peer. A missing approval must never gate durable STOP.
    if (request.manifest != r::kLegacyPrimary &&
        request.manifest != r::kLegacyFallback) {
      auto dir = r::Child(root, "service-publication", false);
      std::string digest;
      auto record = r::ReadOnly(dir.Get(), "policy.json", w::kMaxFrame, digest);
      const auto& policy = Member(Member(record, "state"), "policy");
      r::CheckApprovedRoot(Member(policy, "current"), request.manifest);
    }
    return Qualify(reg, request);
  };
  registration_ = snapshot.selected;
  pair_ = qualify_();
  primary_ = profiles::Binding{state, service, Member(pair_, "primary"), root};
  fallback_ = Member(pair_, "fallback");
  if (!writer_cycle.empty()) {
    Check(Text(Member(registration_, "registry"), "cycle_id") == writer_cycle,
          "expected managed version cycle required");
    journal_->Replay();
    Verify();
  }
}

void Gate::Verify() const {
  Check(!r::Exists(root_, r::kOperation), kPending);
  if (!journal_) {
    Check(!Present(root_), kChanged);
    return;
  }
  Check(History(root_, binding_, journal_->Current()).DigestOf() == history_,
        kChanged);
  journal_->Clean();
}

Json Gate::Inspect() const {
  Check(journal_ != nullptr, "managed version registration required");
  Verify();
  const auto& head = journal_->Current();
  const bool consumed = !Member(head, "switch").IsNull();
  const bool exhausted = !Member(head, "terminal_fault").IsNull();
  if (!consumed) PinProfile(primary_);
  return Object(
      {{"format", String("q4t-managed-versions-v1")},
       {"revision", Member(head, "revision")},
       {"cycle_id", Member(Member(head, "registry"), "cycle_id")},
       {"registrations", Unsigned(count_)},
       {"selected", Member(head, "selected")},
       {"launch_payload", String(consumed ? "fallback" : "primary")},
       {"pending", Boolean(consumed && Member(head, "completed").IsNull())},
       {"fallback_consumed", Boolean(consumed)},
       {"protected", Boolean(exhausted)},
       {"model_actions", Boolean(false)},
       {"role_launch_authority", Boolean(false)}});
}

void Gate::RequireCycle(const std::string& expected_cycle) const {
  Verify();
  if (!journal_) {
    Check(expected_cycle.empty(), kChanged);
    return;
  }
  const auto& head = journal_->Current();
  Check(expected_cycle == Text(Member(head, "registry"), "cycle_id"),
        "expected managed version cycle required");
  Check(Member(head, "terminal_fault").IsNull(), kProtected);
}

OwnedFd Gate::Hold(const std::string& cycle, bool dispatch) const {
  RequireCycle(cycle);
  if (!journal_) return {};
  if (dispatch) {
    Check(Same(qualify_(), pair_), kChanged);
    Verify();
  }
  return PrepareProfile(primary_, fallback_, journal_->Current(), false,
                        nullptr);
}

const Json& Gate::Snapshot() const {
  Check(journal_ != nullptr, kChanged);
  return journal_->Current();
}

Json Gate::Transact(const Json& request, const std::string& boot) {
  Verify();
  auto next = Advance(Snapshot(), request, boot);
  Json result = Object({{"state", next}});
  OwnedFd hold;
  if (Text(request, "operation") == "prepare") {
    Check(Same(qualify_(), pair_), kChanged);
    Verify();
    uint64_t revision = 0;
    hold = PrepareProfile(primary_, fallback_, next, true, &revision);
    const auto name = Text(Member(request, "args"), "payload");
    const auto& payload =
        Member(Member(Member(next, "registry"), "payloads"), name.c_str());
    result.object.emplace_back(
        "preparation",
        Object({{"payload", String(name)},
                {"manifest_sha256", Member(payload, "manifest_sha256")},
                {"binding_sha256", Member(payload, "binding_sha256")},
                {"profile_registry_sha256",
                 Member(Member(pair_, name.c_str()), "registry_sha256")},
                {"profile_revision", Unsigned(revision)}}));
  }
  journal_->Commit(next, Text(request, "id"));
  return Object({{"revision", Member(next, "revision")}, {"result", result}});
}
}  // namespace q4t::service::native::versions
