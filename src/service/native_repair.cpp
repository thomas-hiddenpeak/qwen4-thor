// Only a stopped operator can create a new recovery budget. Runtime workers
// never receive this authority, and a transfer always reuses its checkpoint.
#include "native_repair.h"

#include <fcntl.h>
#include <unistd.h>

#include "native_access.h"
#include "native_approval.h"
#include "native_package_format.h"

namespace q4t::service::native::registration {
void Create(int dir, const std::string& name, const Json& value) {
  auto data = Canonical(value);
  Check(data.size() <= w::kMaxFrame, kInvalid);
  if (Exists(dir, name)) {
    Check(Same(ReadJson(dir, name), value), kConflict);
  } else {
    OwnedFd fd(openat(dir, ".", O_TMPFILE | O_WRONLY | O_CLOEXEC, 0600));
    Check(fd.Get() >= 0 && write(fd.Get(), data.data(), data.size()) ==
                               static_cast<ssize_t>(data.size()),
          kSync);
    Sync(fd.Get());
    auto path = "/proc/self/fd/" + std::to_string(fd.Get());
    Check(!linkat(AT_FDCWD, path.c_str(), dir, name.c_str(), AT_SYMLINK_FOLLOW),
          kSync);
  }
  Sync(dir);
}

Json Authority::Operation() const {
  Check(AccessHash(req.operation), kConflict);
  return Object({{"format", String("q4t-native-deployment-operation-v1")},
                 {"binding", Binding()},
                 {"request_sha256", String(req.operation)}});
}
void Authority::BeginOperation() const {
  Verify();
  Create(Root(), kOperation, Operation());
  Verify();
}
void Authority::FinishOperation() const {
  Verify();
  if (Exists(Root(), kOperation)) {
    Check(!unlinkat(Root(), kOperation, 0), kSync);
    Sync(Root());
  }
}
Stopped::Stopped(const Authority& custody)
    : owner(custody),
      writer(owner.req.state, owner.req.service, owner.Root(),
             recovery::RecoveryMode::kCleanManaged),
      outer(owner, Kind::Outer),
      keys(owner, Kind::Access),
      limits(owner, Kind::Limits),
      usage(owner, Kind::Usage),
      selection(owner, Kind::Selection),
      deployment(owner, Kind::Deployment),
      publication(owner, Kind::Publication),
      desc(ReadJson(owner.Root(), "service.json")),
      current(publication.Current()) {
  Verify();
}
void Stopped::Verify() const {
  owner.Verify();
  auto root = owner.Root();
  for (auto name :
       {"ledger.pending", "ledger.contract.pending", "service.switch",
        "initialization.pending", "initialization.json.new", "service.json.new",
        "service-publication.json.pending", "service-deployment.json.pending"})
    Check(!Exists(root, name), kConflict);
  const auto& req = owner.req;
  const auto& core = writer.ManagedSnapshot();
  Check(Text(core, "desired") == "STOPPED" &&
            Member(outer.Current(), "pending").IsNull(),
        kConflict);
  for (const auto& row : Member(core, "active").object)
    Check(row.second.IsNull(), kConflict);
  for (const auto* journal : {&outer, &keys, &limits, &usage}) journal->Clean();
  if (!req.replay) selection.Clean();
  deployment.Agree(publication);
  deployment::Descriptor(desc, req.service);
  Check(Same(ReadJson(root, "service.json"), desc) &&
            Same(Member(deployment.Current(), "current"), desc) &&
            Text(desc, "package") == req.package &&
            Sha(desc, "manifest_sha256") == req.manifest &&
            Text(current, "root") == req.root &&
            Text(current, "phase") == "stable" &&
            Integer(current, "revision") == req.revision &&
            Same(publication.Current(), current),
        kConflict);
  deployment::Generation(req.state, root, desc, current).Verify();
  if (Exists(root, "initialization.json")) {
    auto init = ReadJson(root, "initialization.json");
    Check(Text(init, "phase") == "complete" &&
              Same(Member(init, "binding"), owner.Binding()),
          kChanged);
  }
}

// Finish only already staged runtime writes under the original cycle.
// A new deployment cannot grant itself authority over this predecessor.
Json ReplayVersion(const Authority& owner, const Bundle& bundle) {
  const auto& req = owner.req;
  Stopped stopped(owner);
  bundle.Clients(stopped.keys.Current(), stopped.limits.Current());
  Journal version(owner, Kind::Version);
  auto& profile = stopped.selection;
  const auto prior = version.Current();
  Check(Text(Member(prior, "registry"), "cycle_id") == req.cycle, kConflict);
  auto rows = versions::detail::History(owner.Root(), owner.Binding(), prior);
  const auto pair = versions::detail::Qualify(rows.selected, req);
  const auto& primary = Member(pair, "primary");
  const auto& fallback = Member(pair, "fallback");
  const auto current = profile.Current();
  const bool migrated =
      Sha(current, "registry_sha256") == Sha(fallback, "registry_sha256");
  const auto& source = migrated ? fallback : primary;
  profiles::CheckBindings(current, source);
  const auto& intent = Member(prior, "switch");
  Check((!migrated || !intent.IsNull()) &&
            (migrated || Member(prior, "completed").IsNull()),
        kConflict);

  // Both pending envelopes and both identities must validate before writing
  // either head. In particular an uncommitted debit cannot authorize a move.
  auto receipt = [](const Json& entry) {
    return Text(Member(Member(entry, "state"), "receipts").array.back(), "id");
  };
  const auto staged = version.Pending();
  const auto capacity = profile.Pending();
  const auto next =
      staged.IsNull() ? prior : Member(Member(staged, "state"), "policy");
  if (!staged.IsNull()) {
    versions::Transition(prior, next, receipt(staged));
    version.CheckCommit(next, receipt(staged));
    Check(migrated || Member(next, "completed").IsNull(), kConflict);
    versions::detail::History(owner.Root(), owner.Binding(), next);
  }
  if (!capacity.IsNull()) {
    const auto& target = Member(Member(capacity, "state"), "policy");
    const auto id = receipt(capacity);
    if (Sha(current, "registry_sha256") == Sha(target, "registry_sha256")) {
      profiles::CheckBindings(target, source);
      profiles::CheckTransition(current, target);
    } else {
      Check(!migrated && !intent.IsNull() &&
                Member(prior, "completed").IsNull() &&
                id == Transaction(Text(intent, "request_id"),
                                  "version-profile-migration") &&
                Same(target, Rebind(current, primary, fallback)),
            kConflict);
    }
    profile.CheckCommit(target, id);
  }
  stopped.Verify();
  if (!staged.IsNull()) version.Commit(next, receipt(staged));
  version.Clean();
  Check(Same(version.Current(), next), kChanged);
  if (!capacity.IsNull())
    profile.Commit(Member(Member(capacity, "state"), "policy"),
                   receipt(capacity));
  profile.Clean();
  stopped.Verify();
  return Object({{"desired", String("STOPPED")},
                 {"version_replayed", Boolean(!staged.IsNull())},
                 {"profile_replayed", Boolean(!capacity.IsNull())},
                 {"version_revision", Member(next, "revision")},
                 {"profile_revision", Member(profile.Current(), "revision")},
                 {"cycle_id", String(req.cycle)},
                 {"model_actions", Boolean(false)},
                 {"automatic_start", Boolean(false)}});
}

Json Register(const Authority& owner, const Bundle& bundle) {
  const auto& req = owner.req;
  const int root = owner.Root();
  Stopped stopped(owner);
  bundle.Clients(stopped.keys.Current(), stopped.limits.Current());
  if (package::Native(bundle.manifest))
    CheckApprovedRoot(Member(stopped.current, "current"), bundle.digest);
  const std::string pool = "version-registrations";
  const std::string name = req.id + ".json";
  constexpr auto bootstrap = versions::detail::kBootstrap;
  const bool exists = Exists(root, bootstrap);
  auto old = exists ? ReadJson(root, bootstrap) : Json{};
  const bool issued = exists && Text(old, "phase") == "complete";
  const auto value = versions::detail::NewIntent(
      owner, {}, exists ? Member(old, "intent") : Json{});
  auto record = Object({{"phase", String(issued ? "complete" : "prepared")},
                        {"publication", stopped.current},
                        {"intent", value}});
  if (exists)
    Check(Same(record, old), kConflict);
  else
    Check(!versions::Present(root), kConflict);
  if (!issued) {
    profiles::CheckBindings(stopped.selection.Current(), bundle.bindings);
    Check(Text(stopped.usage.Current(), "phase") != "active", kConflict);
    for (auto key :
         {"version-registrations-reserve", "version-checkpoints",
          "version-checkpoints-reserve", "root-version-transfer.json",
          "root-version-transfer.json.new", "version-selection.json.pending"})
      Check(!Exists(root, key), kConflict);
    if (Exists(root, pool)) {
      for (auto& entry : Names(Child(root, pool, false).Get(), 1))
        Check(entry == name, kConflict);
    }
    stopped.Verify();
    Create(root, bootstrap, record);
    versions::detail::InstallIntent(owner, value, pool);
    Journal::Seed(owner, Kind::Version, Member(value, "candidate"), true);
  }
  Journal version(owner, Kind::Version);
  version.Clean();
  const auto policy = version.Current();
  const auto snapshot = versions::detail::History(root, owner.Binding(), policy,
                                                  issued ? nullptr : &req);
  Check(Same(snapshot.selected, Member(value, "registration")) &&
            Same(snapshot.cycles.at(req.id).intent, value),
        kChanged);
  stopped.Verify();
  if (!issued) {
    auto done = record;
    Set(done, "phase", String("complete"));
    Persist(root, bootstrap, Canonical(done), &record);
  }
  return Object({{"registered", Boolean(true)},
                 {"replayed", Boolean(issued)},
                 {"cycle_id", String(req.id)},
                 {"revision", Member(policy, "revision")},
                 {"intent_sha256", String(Digest(Canonical(value)))},
                 {"desired", String("STOPPED")},
                 {"automatic_start", Boolean(false)},
                 {"model_actions", Boolean(false)}});
}
}  // namespace q4t::service::native::registration

namespace q4t::service::native::versions::detail {
using namespace registration;
Json NewIntent(const Authority& owner, const Json& previous,
               const Json& saved) {
  const auto boot =
      saved.IsNull() ? SystemId("boot_id")
                     : Text(Member(saved, "registration"), "bootstrap_boot_id");
  Check(AccessUuid(boot), kInvalid);
  const auto reg = Prepare(owner.req, boot);
  auto initial = Object(
      {{"format", String("q4t-version-selection-v1")},
       {"revision",
        Unsigned(previous.IsNull() ? 0 : Integer(previous, "revision") + 1)},
       {"registry", Member(reg, "registry")},
       {"boot_id", String(boot)},
       {"selected", String("primary")},
       {"faults", List()},
       {"switch", Json{}},
       {"completed", Json{}},
       {"terminal_fault", Json{}}});
  Validate(initial);
  auto row = Object({{"format", String("q4t-version-registration-intent-v1")},
                     {"binding", owner.Binding()},
                     {"registration", reg},
                     {"previous", previous},
                     {"candidate", initial}});
  Check(Canonical(reg).size() <= 16 * 1024 &&
            Canonical(row).size() <= 64 * 1024 &&
            (saved.IsNull() || Same(saved, row)),
        kConflict);
  return row;
}

void InstallIntent(const Authority& owner, const Json& row,
                   const std::string& pool) {
  owner.Verify();
  auto directory = Child(owner.Root(), pool, true);
  auto name = owner.req.id + ".json";
  Create(directory.Get(), name, row);
  Check(Same(ReadJson(directory.Get(), name), row), kChanged);
}
}  // namespace q4t::service::native::versions::detail
