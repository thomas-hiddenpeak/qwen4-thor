// STOPPED default publication. The immutable intent fixes both journals,
// the selected descriptor and the exact generation. Only that request may
// complete an interrupted prepare, migration, link switch or finish.
#include "native_registration.h"

#include <fcntl.h>
#include <unistd.h>

#include <algorithm>

#include "native_access.h"
#include "native_approval.h"
#include "native_recovery.h"
#include "native_version_history.h"

namespace q4t::service::native::registration {
namespace {
constexpr auto kIntents = "service-publication-intents";
constexpr auto kPrivate = ".q4t-publication";
constexpr auto kAliases = {"q4t", "q4t.release.json", "service",
                           "service.release.json"};

Json Append(Json history, const Json& row) {
  Check(history.IsArray() && history.array.size() <= 16, kInvalid);
  if (history.array.size() == 16) history.array.erase(history.array.begin());
  history.array.push_back(row);
  return history;
}
Json Initial(const Request& req, const Json& snapshot) {
  return Object({{"version", Unsigned(1)},
                 {"revision", Unsigned(0)},
                 {"root", String(req.root)},
                 {"phase", String("unpublished")},
                 {"current", snapshot},
                 {"target", Json{}},
                 {"request_id", Json{}},
                 {"rollback", Boolean(false)},
                 {"fresh", Boolean(true)},
                 {"history", List()}});
}
Json Prepare(const Request& req, Json policy, const Json& target,
             bool publish) {
  Set(policy, "revision", Unsigned(Integer(policy, "revision") + 1));
  Set(policy, "phase", String("prepared"));
  Set(policy, "target", target);
  Set(policy, publish ? "request_id" : "request", String(req.id));
  if (publish) Set(policy, "rollback", Boolean(!req.rollback.empty()));
  return policy;
}
Json Before(Json prepared, bool publish) {
  const auto revision = Integer(prepared, "revision");
  Check(revision && revision % 2 && Text(prepared, "phase") == "prepared",
        kInvalid);
  Set(prepared, "revision", Unsigned(revision - 1));
  Set(prepared, "phase",
      String(publish && revision == 1 ? "unpublished" : "stable"));
  Set(prepared, "target", Json{});
  Set(prepared, publish ? "request_id" : "request", Json{});
  if (publish) Set(prepared, "rollback", Boolean(false));
  return prepared;
}
Json Finish(const Json& prepared, bool publish) {
  const auto& current = Member(prepared, "current");
  const auto& target = Member(prepared, "target");
  Json receipt = current;
  if (publish) {
    receipt = Object({{"request_id", Member(prepared, "request_id")},
                      {"previous", current},
                      {"selected", target},
                      {"rollback", Member(prepared, "rollback")}});
  }
  auto stable = Before(prepared, publish);
  Set(stable, "revision", Unsigned(Integer(prepared, "revision") + 1));
  Set(stable, "phase", String("stable"));
  Set(stable, "history", Append(Member(prepared, "history"), receipt));
  Set(stable, "current", target);
  if (publish) Set(stable, "fresh", Boolean(false));
  return stable;
}
Json Target(const Request& req, const Json& previous) {
  auto desc = previous;
  Set(desc, "package", String(req.package));
  Set(desc, "manifest_sha256", String(req.manifest));
  Set(desc, "deployment_id", String(req.id));
  Set(desc, "deployment_revision",
      Unsigned(Integer(previous, "deployment_revision") + 1));
  deployment::Descriptor(desc, req.service);
  return desc;
}
void Matches(const Json& selected, const Json& desc) {
  Check(Text(selected, "package") == Text(desc, "package") &&
            Sha(selected, "manifest_sha256") == Sha(desc, "manifest_sha256"),
        kConflict);
}

class Defaults {
 public:
  explicit Defaults(const Authority& owner)
      : owner_(owner), req_(owner.req), root_(profiles::Directory(req_.root)) {}

  void Bind(bool bootstrap, const std::string& staged = {}) {
    const auto binding = Object({{"version", Unsigned(1)},
                                 {"root", String(req_.root)},
                                 {"service_id", String(req_.service)},
                                 {"state", owner_.Binding()},
                                 {"root_identity", Identity(root_.Get())}});
    Check(!Same(Identity(root_.Get()), Identity(owner_.Root())), kConflict);
    if (bootstrap) {
      for (auto alias : kAliases) Check(!Exists(root_.Get(), alias), kConflict);
    }
    private_ = Child(root_.Get(), kPrivate, bootstrap);
    const int dir = private_.Get();
    if (!Exists(dir, "owner.json")) {
      Check(bootstrap, kChanged);
      for (auto& entry : Names(dir, 1))
        Check(entry == "owner.json.new", kChanged);
      Persist(dir, "owner.json", Canonical(binding));
    }
    Check(Same(ReadJson(dir, "owner.json"), binding) &&
              !Exists(dir, "owner.json.new"),
          kChanged);
    if (bootstrap)
      Check(!Exists(dir, "current") && !Exists(dir, "current.new"), kChanged);
    if (Exists(dir, "current.new")) {
      Check(!staged.empty(), kConflict);
      CheckLink(dir, "current.new", "generations/" + staged);
    }
    generations_ = Child(dir, "generations", bootstrap);
  }

  void Verify() const {
    owner_.Verify();
    auto root = profiles::Directory(req_.root);
    auto priv = Child(root.Get(), kPrivate, false);
    Check(Same(Identity(root.Get()), Identity(root_.Get())) &&
              Same(Identity(priv.Get()), Identity(private_.Get())) &&
              Same(Identity(Child(priv.Get(), "generations", false).Get()),
                   Identity(generations_.Get())),
          kChanged);
  }

  Json Stage(const Bundle& bundle, bool bootstrap) {
    const auto release = File(req_.release, req_.release_hash);
    const auto metadata = Decode(release);
    const auto& files = Member(bundle.engine, "files");
    const auto acceptance = Sha(metadata, "acceptance_sha256");
    Check(Flag(metadata, "recovery_accepted") &&
              Text(metadata, "service_id") == req_.service &&
              Text(metadata, "state") == req_.state &&
              Text(metadata, "package") == req_.package &&
              Sha(metadata, "manifest_sha256") == req_.manifest &&
              Sha(metadata, "engine_binary_sha256") == Sha(files, "q4t") &&
              Sha(metadata, "engine_release_sha256") ==
                  Sha(files, "q4t.release.json"),
          kChanged);
    const auto decision = File(Text(metadata, "acceptance_record"), acceptance);
    auto content =
        Object({{"q4t", Member(files, "q4t")},
                {"q4t.release.json", Member(files, "q4t.release.json")},
                {"service.release.json", String(req_.release_hash)},
                {"service.acceptance.json", String(acceptance)}});
    auto value = Object({{"version", Unsigned(1)},
                         {"format", String("q4t-default-generation-v1")},
                         {"root", String(req_.root)},
                         {"service_id", String(req_.service)},
                         {"package", String(req_.package)},
                         {"manifest_sha256", String(req_.manifest)},
                         {"files", content}});
    const auto id = Digest(Canonical(value));
    auto snapshot =
        Object({{"generation_sha256", String(id)},
                {"package", String(req_.package)},
                {"manifest_sha256", String(req_.manifest)},
                {"engine_binary_sha256", Member(files, "q4t")},
                {"engine_release_sha256", Member(files, "q4t.release.json")},
                {"service_release_sha256", String(req_.release_hash)},
                {"service_acceptance_sha256", String(acceptance)}});
    // Reject a failed decision before consuming a generation slot.
    deployment::CheckAcceptance(req_.state, value, snapshot, metadata,
                                Decode(decision));
    Bind(bootstrap);
    Verify();
    const int generations = generations_.Get();
    if (!Exists(generations, id)) Names(generations, 31);
    auto dir = Child(generations, id, true);
    const int fd = dir.Get();
    if (!Exists(fd, "generation.json")) {
      if (!Exists(fd, "intent.json"))
        for (auto& name : Names(fd, 1))
          Check(name == "intent.json.new", kChanged);
      Persist(fd, "intent.json", Canonical(value));
      Persist(fd, "q4t",
              File(req_.package + "/engine/q4t", Sha(files, "q4t"), true),
              nullptr, true);
      Persist(fd, "q4t.release.json",
              File(req_.package + "/engine/q4t.release.json",
                   Sha(files, "q4t.release.json")));
      Persist(fd, "service.release.json", release);
      Persist(fd, "service.acceptance.json", decision);
      Link(fd, "service", req_.package);
      if (bundle.engine.Has("hosted_shell"))
        Link(fd, "hosted-shell", "service/engine/hosted-shell");
      Persist(fd, "generation.json", Canonical(value));
    }
    Sync(fd);
    Sync(generations);
    return snapshot;
  }

  void Select(const Json& base, const Json& target, bool already) const {
    Verify();
    const auto from =
        "generations/" + Sha(Member(base, "current"), "generation_sha256");
    const auto to = "generations/" + Sha(target, "generation_sha256");
    const bool fresh = Flag(base, "fresh");
    const int dir = private_.Get();
    for (auto name : kAliases) {
      const auto alias = std::string(kPrivate) + "/current/" + name;
      if (fresh && !already)
        Link(root_.Get(), name, alias);
      else
        CheckLink(root_.Get(), name, alias);
    }
    Sync(root_.Get());
    if (fresh && !already) {
      Check(from == to, kChanged);
      Link(dir, "current", to);
    } else if (!already && from != to) {
      char buf[96];
      const auto n = readlinkat(dir, "current", buf, sizeof(buf));
      if (n == static_cast<ssize_t>(from.size()) &&
          std::string_view(buf, from.size()) == from)
        Link(dir, "current", to, from);
    }
    CheckLink(dir, "current", to);
    Check(!Exists(dir, "current.new"), kChanged);
    Sync(dir);
    Verify();
  }

 private:
  const Authority& owner_;
  const Request& req_;
  OwnedFd root_, private_, generations_;
};

Json History(const Request& req, const Json& base) {
  Json result;
  for (const auto& row : Member(base, "history").array)
    for (auto key : {"previous", "selected"}) {
      const auto& item = Member(row, key);
      if (Sha(item, "generation_sha256") != req.rollback) continue;
      Check(result.IsNull() || Same(result, item), kChanged);
      result = item;
    }
  Check(!result.IsNull(), "rollback generation is not retained");
  return result;
}

// The operator never credits downtime or resets either profile's history.
// A completed migration on a retry must still be the last receipt.
Json Migration(const Journal& journal, const Json& old, const Json& next,
               const std::string& id, bool may_have_run, bool finished) {
  auto policy = journal.Current();
  const auto from = Sha(old, "registry_sha256");
  const auto to = Sha(next, "registry_sha256");
  if (from == to || Sha(policy, "registry_sha256") == to) {
    Check(from == to || (may_have_run && journal.Last(id)), kConflict);
    journal.Clean();
    profiles::CheckBindings(policy, next);
    return {};
  }
  Check(!finished, kConflict);
  auto value = Rebind(policy, old, next);
  journal.CheckCommit(value, id);
  return value;
}
}  // namespace

Json Rebind(const Json& policy, const Json& source, const Json& target) {
  const auto from = Sha(source, "registry_sha256");
  const auto to = Sha(target, "registry_sha256");
  profiles::CheckBindings(policy, source);
  const auto& clock = Member(policy, "clock");
  auto value = profiles::Resume(
      policy, {Text(clock, "boot_id"), Integer(clock, "monotonic_ns")});
  // The reviewed v7 extension migrates v1 history with its original
  // qualifications, including the unexecuted tail. A v1 permit keeps it.
  if (from == kRev794 && Text(policy, "format") == "q4t-profile-selection-v1") {
    auto proof = Object({});
    for (const auto& row : Member(policy, "history").array) {
      Json execution;
      if (!Same(row, Member(policy, "pending"))) {
        execution = Object({{"registry_sha256", String(from)},
                            {"capacity_sha256", Member(row, "target_sha256")},
                            {"generation", Json{}}});
      }
      proof.object.emplace_back(
          Text(row, "request_id"),
          Object({{"registry_sha256", String(from)},
                  {"profiles", Member(policy, "profiles")},
                  {"execution", execution}}));
    }
    Set(value, "format", String("q4t-profile-selection-v2"));
    value.object.emplace_back("history_bindings", std::move(proof));
  }
  Set(value, "registry_sha256", String(to));
  const auto& config = Member(value, "configuration");
  auto wait = Integer(value, "not_before_ns");
  auto preserve = [&](uint64_t since, const char* key) {
    uint64_t delay = Integer(config, key) * 1'000'000'000;
    Check(since <= INT64_MAX - delay, kInvalid);
    wait = std::max(wait, since + delay);
  };
  const auto& history = Member(value, "history").array;
  if (!history.empty())
    preserve(Integer(history.back(), "at_logical_ns"), "cooldown_seconds");
  if (!Member(value, "light_since_ns").IsNull())
    preserve(Integer(value, "light_since_ns"), "minimum_light_seconds");
  Set(value, "not_before_ns", Unsigned(wait));
  profiles::CheckBindings(value, target);
  return value;
}

void ValidatePhase(const Json& policy, const std::string& service,
                   bool publish) {
  const auto revision = Integer(policy, "revision");
  const bool prepared = revision % 2;
  const auto base = prepared ? Before(policy, publish) : policy;
  if (publish && revision < 2) {
    Request req{};
    req.root = Text(base, "root");
    Check(Same(base, Initial(req, Member(base, "current"))), kInvalid);
  } else {
    deployment::Stable(base, service, publish);
  }
  if (prepared) {
    const auto request = Text(policy, publish ? "request_id" : "request");
    const auto& target = Member(policy, "target");
    Check(AccessUuid(request) && Canonical(policy).size() <= 96 * 1024,
          kInvalid);
    if (!publish) Check(Text(target, "deployment_id") == request, kInvalid);
    deployment::Stable(Finish(policy, publish), service, publish);
  }
}

Json Publish(const Authority& owner, const Bundle& target) {
  const auto& req = owner.req;
  const int root = owner.Root();
  Check(!Exists(root, "ledger.pending") &&
            !Exists(root, "ledger.contract.pending") &&
            !Exists(root, "service.switch") &&
            !Exists(root, "initialization.pending") &&
            !Exists(root, "initialization.json.new") &&
            !Exists(root, "service-deployment.json.pending") &&
            !Exists(root, "service-publication.json.pending"),
        kConflict);
  recovery::Writer writer(req.state, req.service, root,
                          recovery::RecoveryMode::kExistingManaged);
  const auto& core = writer.ManagedSnapshot();
  Check(Text(core, "desired") == "STOPPED", "durable STOPPED required");
  for (const auto& slot : Member(core, "active").object)
    Check(slot.second.IsNull(), "managed cleanup required");
  Journal outer(owner, Kind::Outer), keys(owner, Kind::Access),
      limits(owner, Kind::Limits), usage(owner, Kind::Usage),
      selection(owner, Kind::Selection), deployment(owner, Kind::Deployment);
  Check(Member(outer.Current(), "pending").IsNull() &&
            (!req.cycle.empty() || Text(usage.Current(), "phase") != "active"),
        kConflict);
  target.Clients(keys.Current(), limits.Current());
  const auto actual = ReadJson(root, "service.json");
  deployment::Descriptor(actual, req.service);
  if (Exists(root, "initialization.json")) {
    const auto init = ReadJson(root, "initialization.json");
    Check(Text(init, "phase") == "complete" &&
              Same(Member(init, "binding"), owner.Binding()),
          kChanged);
  }
  const auto current = deployment.Current();
  const auto name = req.id + ".json";
  const bool fresh = req.revision == 0;
  const bool retained = !req.rollback.empty();
  const bool has_dir = Exists(root, kIntents);
  auto intents = has_dir ? Child(root, kIntents, false) : OwnedFd{};
  const bool saved = has_dir && Exists(intents.Get(), name);
  const auto intent = saved ? ReadJson(intents.Get(), name) : Json{};
  const auto previous = saved ? Member(intent, "deployment") : actual;
  deployment::Descriptor(previous, req.service);
  Check(Sha(previous, "manifest_sha256") == req.expected &&
            Integer(previous, "version") == 2 &&
            Text(previous, "deployment_id") != req.id,
        kConflict);
  const auto desc = Target(req, previous);
  const bool switched = Same(actual, desc);
  Check(Same(actual, previous) || (saved && switched), kConflict);
  if (fresh) {
    Matches(desc, previous);
    Check(!retained, kInvalid);
    // Absence of the publication journal alone is never proof that this
    // service was not published. A retry may already own the next two steps.
    CheckInitial(owner, previous);
    Check(Integer(current, "revision") == 0 ||
              (saved && Integer(current, "revision") <= 2),
          kConflict);
  }
  const auto source = Same(Member(desc, "manifest_sha256"),
                           Member(previous, "manifest_sha256")) &&
                              Text(desc, "package") == Text(previous, "package")
                          ? target
                          : Bundle(req, previous);
  const bool check_release = CheckPublication(req, source, target);
  const bool marked = Exists(root, "service-publication.json");
  Check(marked || (fresh && !switched && Text(current, "phase") == "stable" &&
                   (!Exists(root, "service-publication") || saved)),
        "missing established publication");
  std::unique_ptr<Journal> publication;
  if (marked) publication = std::make_unique<Journal>(owner, Kind::Publication);
  Json base, snapshot;
  if (saved) {
    base = Member(intent, "base");
    snapshot = Member(intent, "target");
  } else {
    Check(!Exists(root, "service.json.new") &&
              Same(Member(current, "current"), previous) &&
              Text(current, "phase") == "stable",
          kConflict);
    deployment.Clean();
    selection.Clean();
    if (req.cycle.empty())
      profiles::CheckBindings(selection.Current(), source.bindings);
    if (fresh) {
      Check(!marked, kChanged);
      if (has_dir)
        for (const auto& item : Names(intents.Get(), 1))
          Check(item == name + ".new", kConflict);
    } else {
      base = publication->Current();
      deployment.Agree(*publication);
      Check(Text(base, "phase") == "stable" && Text(base, "root") == req.root &&
                Integer(base, "revision") == req.revision,
            kConflict);
      deployment::Generation(req.state, root, previous, base).Verify();
    }
    if (has_dir && !Exists(intents.Get(), name + ".new"))
      Names(intents.Get(), 127);
  }
  // Recheck the actual previous release, including on replay. The version
  // intent separately pins the alternate's business receipt.
  if (source.retired)
    CheckApprovedRoot(Member(base, "current"), kRev798Primary, kRev798Approval);
  std::unique_ptr<versions::Transfer> transfer;
  if (!req.cycle.empty() && !saved) {
    // Reject a stale cycle, a lost checkpoint or a foreign capacity before
    // consuming one of the bounded default-generation slots.
    transfer = std::make_unique<versions::Transfer>(
        owner, Prepare(req, current, desc, false), previous, desc, false);
    transfer->CheckUsage(usage.Current(), core);
    Migration(selection, transfer->Source(selection.Current()),
              transfer->Target(), Transaction(req.id, "profile-migration"),
              false, false);
  }
  Defaults defaults(owner);
  if (saved || retained) {
    std::string stage;
    if (saved && switched && !fresh && Text(current, "phase") == "prepared" &&
        Text(current, "request") == req.id &&
        Same(Member(current, "target"), desc))
      stage = Sha(snapshot, "generation_sha256");
    defaults.Bind(false, stage);
  }
  if (!saved) {
    snapshot = retained ? History(req, base) : defaults.Stage(target, fresh);
    if (fresh) base = Initial(req, snapshot);
  }
  Check(Text(base, "root") == req.root &&
            Integer(base, "revision") == req.revision,
        kConflict);
  if (fresh)
    Check(Same(base, Initial(req, snapshot)), kConflict);
  else
    deployment::Stable(base, req.service, true);
  Matches(Member(base, "current"), previous);
  Matches(snapshot, desc);
  if (check_release) CheckApprovedRoot(snapshot, target.digest);
  if (retained)
    Check(Same(snapshot, History(req, base)), kConflict);
  else
    Check(Sha(snapshot, "service_release_sha256") == req.release_hash,
          kConflict);
  const auto frozen = Object({{"version", Unsigned(1)},
                              {"format", String("q4t-publication-intent-v1")},
                              {"request_id", String(req.id)},
                              {"binding", owner.Binding()},
                              {"base", base},
                              {"target", snapshot},
                              {"rollback", Boolean(retained)},
                              {"deployment", previous}});
  Check(Canonical(frozen).size() <= w::kMaxFrame &&
            (!saved || Same(frozen, intent)),
        kConflict);
  const auto prepared = Prepare(req, base, snapshot, true);
  const auto finished = Finish(prepared, true);
  deployment::Stable(finished, req.service, true);
  deployment::Generation::CheckStaged(req.state, root, previous, base);
  deployment::Generation::CheckStaged(req.state, root, desc, finished);
  auto save_intent = [&] {
    if (!has_dir) intents = Child(root, kIntents, true);
    Persist(intents.Get(), name, Canonical(frozen));
  };
  if (req.cycle.empty()) save_intent();
  if (!publication) {
    Journal::Seed(owner, Kind::Publication, base, true);
    publication = std::make_unique<Journal>(owner, Kind::Publication);
  }
  const auto prepare_id = Transaction(req.id, "prepare");
  const auto finish_id = Transaction(req.id, "finish");
  const auto migration = Transaction(req.id, "profile-migration");
  const auto status = publication->Current();
  const bool started = Same(status, prepared) && publication->Last(prepare_id);
  const bool complete = Same(status, finished) && publication->Last(finish_id);
  Check(started || complete || Same(status, base), kConflict);
  const bool pending = Text(current, "phase") == "prepared";
  const bool deployed = !pending && Same(Member(current, "current"), desc);
  Check((!pending && !deployed) || started || complete, kConflict);
  Check((!switched || pending || deployed) && (!complete || deployed),
        kConflict);
  Json task, done;
  if (deployed) {
    const auto& history = Member(current, "history").array;
    Check(switched && !history.empty() && Same(history.back(), previous) &&
              deployment.Last(finish_id),
          kConflict);
    deployment.Clean();
  } else {
    const auto before = pending ? Before(current, false) : current;
    Check(Same(Member(before, "current"), previous), kConflict);
    task = Prepare(req, before, desc, false);
    done = Finish(task, false);
    deployment::Stable(done, req.service, false);
    if (pending)
      Check(Same(task, current) && deployment.Last(prepare_id), kConflict);
    else
      deployment.CheckCommit(task, prepare_id);
  }
  if (!started && !complete) publication->CheckCommit(prepared, prepare_id);
  if (!req.cycle.empty() && saved) {
    transfer = std::make_unique<versions::Transfer>(owner, task, previous, desc,
                                                    complete);
    if (deployed && !req.repair)
      Check(Same(Finish(transfer->Task(), false), current), kConflict);
  }
  if (transfer) transfer->CheckUsage(usage.Current(), core);
  const auto& destination = transfer ? transfer->Target() : target.bindings;
  Json change;
  if (complete) {
    // A later run can legitimately advance the selection receipt. Only the
    // two finished, agreeing journals prove this is now a read-only replay.
    deployment.Agree(*publication);
    selection.Clean();
    profiles::CheckBindings(selection.Current(), destination);
  } else {
    const auto origin =
        transfer ? transfer->Source(selection.Current()) : source.bindings;
    change = Migration(selection, origin, destination, migration,
                       pending || deployed, deployed);
  }
  Check(!switched || change.IsNull(), kConflict);
  if (!fresh && !switched)
    deployment::Generation(req.state, root, previous, base).Verify();
  if (transfer) {
    if (req.repair && !complete) owner.BeginOperation();
    save_intent();
    if (deployed) transfer->Verify();
  }
  auto verify = [&] {
    defaults.Verify();
    writer.ManagedSnapshot();
    for (const auto* journal : {&outer, &keys, &limits, &usage})
      journal->Clean();
    Check(Same(ReadJson(intents.Get(), name), frozen), kChanged);
  };
  verify();
  if (!started && !complete) publication->Commit(prepared, prepare_id);
  if (!deployed) {
    if (!pending) deployment.Commit(task, prepare_id);
    if (transfer) transfer->Save();
    if (!change.IsNull()) selection.Commit(change, migration);
    profiles::CheckBindings(selection.Current(), destination);
    selection.Clean();
    if (transfer) transfer->Commit();
    verify();
    Persist(root, "service.json", Canonical(desc), &previous);
  }
  defaults.Select(base, snapshot, deployed);
  auto selected = [&] {
    verify();
    if (transfer) transfer->Verify();
    Check(Same(ReadJson(root, "service.json"), desc), kChanged);
    deployment::Generation(req.state, root, desc, finished).Verify();
  };
  selected();
  if (!deployed) deployment.Commit(done, finish_id);
  if (!complete) publication->Commit(finished, finish_id);
  deployment.Agree(*publication);
  selected();
  auto result =
      Object({{"published", Boolean(true)},
              {"durable", Boolean(true)},
              {"replayed", Boolean(complete)},
              {"rollback", Boolean(retained)},
              {"revision", Member(finished, "revision")},
              {"generation_sha256", Member(snapshot, "generation_sha256")},
              {"manifest_sha256", String(req.manifest)},
              {"desired", String("STOPPED")},
              {"automatic_start", Boolean(false)},
              {"model_actions", Boolean(false)}});
  if (req.repair) {
    owner.FinishOperation();
    result.object.emplace_back("registered", Boolean(true));
    result.object.emplace_back("cycle_id", String(req.id));
    result.object.emplace_back("version_revision",
                               Unsigned(req.version_revision + 1));
  }
  return result;
}
}  // namespace q4t::service::native::registration
