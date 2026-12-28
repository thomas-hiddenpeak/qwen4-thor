// A stopped publication preserves a whole version outcome. No new cycle,
// role permit or extra fault budget is created by changing the control root.
#include "native_version_history.h"

#include "native_approval.h"

namespace q4t::service::native::versions {
namespace {
namespace r = registration;
using detail::Extends;
using detail::History;
using detail::kReceipt;
using detail::Record;
using detail::Snapshot;
using r::Canonical;
using r::Member;
using r::Object;
using r::Same;
using r::Sha;
using r::String;
using r::Unsigned;
constexpr auto kChanged = "version transfer identity changed";
constexpr auto kIncomplete = "retained version checkpoint required";
constexpr auto kConflict = "conflicting version transfer";

std::string Cycle(const Json& state) {
  return Text(Member(state, "registry"), "cycle_id");
}
const Json& Reg(const Record& row) {
  return Member(row.intent, "registration");
}
bool Matches(const Record& row, const Json& desc) {
  const auto& root = Member(Reg(row), "root");
  return Text(root, "package") == Text(desc, "package") &&
         Sha(root, "manifest_sha256") == Sha(desc, "manifest_sha256");
}
const Record& Lookup(const Snapshot& rows, const std::string& id) {
  Check(rows.cycles.contains(id), kIncomplete);
  return rows.cycles.at(id);
}
void LatestRegistration(const Snapshot& rows, const Json& desc,
                        const Record& selected) {
  Check(Matches(selected, desc), kChanged);
  for (const auto& [_, row] : rows.cycles) {
    if (Matches(row, desc))
      Check(Integer(Member(row.intent, "candidate"), "revision") <=
                Integer(Member(selected.intent, "candidate"), "revision"),
            kChanged);
  }
}

// A seed is not a final outcome. The original registrar records the prior
// head in the following registration. Transfers also store a bound snapshot.
Json Latest(const Snapshot& rows, const Record& target) {
  auto saved = target.checkpoint;
  for (const auto& [_, row] : rows.cycles) {
    const auto& previous = Member(row.intent, "previous");
    if (previous.IsNull() ||
        !Same(Member(previous, "registry"), Member(Reg(target), "registry")))
      continue;
    if (saved.IsNull() ||
        Integer(previous, "revision") > Integer(saved, "revision")) {
      if (!saved.IsNull()) Extends(saved, previous);
      saved = previous;
    } else {
      Extends(previous, saved);
    }
  }
  Check(!saved.IsNull(), kIncomplete);
  Extends(Member(target.intent, "candidate"), saved);
  return saved;
}

Json Receipt(const Snapshot& rows, const Json& binding, const Json& task,
             const Json& before, const Json& saved) {
  Validate(before);
  Validate(saved);
  r::ValidatePhase(task, Text(binding, "service_id"), false);
  const auto& current = Member(task, "current");
  const auto& target = Member(task, "target");
  const auto source_id = Cycle(before), target_id = Cycle(saved);
  const auto& a = Lookup(rows, source_id);
  const auto& b = Lookup(rows, target_id);
  Check(Text(task, "phase") == "prepared" && Matches(a, current) &&
            Matches(b, target) &&
            Sha(current, "manifest_sha256") != Sha(target, "manifest_sha256") &&
            Same(Member(Reg(a), "registry"), Member(before, "registry")) &&
            Same(Member(Reg(b), "registry"), Member(saved, "registry")) &&
            Sha(Member(before, "registry"), "root_manifest_sha256") ==
                Sha(current, "manifest_sha256") &&
            Sha(Member(saved, "registry"), "root_manifest_sha256") ==
                Sha(target, "manifest_sha256") &&
            Integer(saved, "revision") <= Integer(before, "revision"),
        kChanged);
  Extends(Member(a.intent, "candidate"), before);
  Extends(Member(b.intent, "candidate"), saved);
  auto candidate = saved;
  r::Set(candidate, "revision", Unsigned(Integer(before, "revision") + 1));
  Validate(candidate);
  auto transfer =
      Object({{"format", String("q4t-root-version-transfer-v1")},
              {"deployment", task},
              {"before", before},
              {"checkpoint", saved},
              {"target_registry", Member(saved, "registry")},
              {"checkpoint_sha256", String(Digest(Canonical(saved)))},
              {"candidate", candidate}});
  Check(Canonical(transfer).size() <= 64 * 1024, kConflict);
  return Object({{"format", String("q4t-root-version-transaction-v1")},
                 {"binding", binding},
                 {"transfer", transfer},
                 {"source_sha256", String(a.digest)},
                 {"target_sha256", String(b.digest)}});
}
const Json& Part(const Json& receipt, const char* key) {
  return Member(Member(receipt, "transfer"), key);
}
}  // namespace

void detail::CheckReceipt(const Snapshot& rows, const Json& binding,
                          const Json& head, bool replay) {
  const auto& value = rows.receipt;
  const auto& before = Part(value, "before");
  const auto& candidate = Part(value, "candidate");
  Check(Same(value, Receipt(rows, binding, Part(value, "deployment"), before,
                            Part(value, "checkpoint"))),
        kChanged);
  if (replay) return;
  for (const auto* outcome : {&before, &candidate}) {
    const auto cycle = Cycle(*outcome);
    const auto& row = Lookup(rows, cycle);
    Check(!row.checkpoint.IsNull(), kIncomplete);
    Extends(*outcome, row.checkpoint);
  }
  Check(Integer(head, "revision") >= Integer(candidate, "revision"),
        kIncomplete);
  if (Cycle(head) == Cycle(candidate)) Extends(candidate, head);
}

Transfer::Transfer(const r::Authority& owner, const Json& task,
                   const Json& previous, const Json& target, bool complete)
    : owner_(owner),
      journal_(owner, r::Kind::Version),
      binding_(owner.Binding()),
      current_(journal_.Current()),
      id_(r::Transaction(owner.req.id, "preserve-root-version-cycle")) {
  const auto& req = owner.req;
  history_ =
      History(owner.Root(), binding_, current_, complete ? nullptr : &req);
  if (req.repair) {
    Repair(previous, target, complete);
    return;
  }
  const auto& a = Lookup(history_, req.cycle);
  const auto& b = Lookup(history_, req.target_cycle);
  LatestRegistration(history_, previous, a);
  LatestRegistration(history_, target, b);
  auto source = req;
  source.package = Text(previous, "package");
  source.manifest = Sha(previous, "manifest_sha256");
  source_ = detail::Qualify(Reg(a), source);
  auto destination = detail::Qualify(Reg(b), req);
  const auto& prior = history_.receipt;
  if (!prior.IsNull() && Text(Part(prior, "deployment"), "request") == req.id) {
    receipt_ = prior;
    Check((task.IsNull() || Same(Task(), task)) &&
              Same(Member(Task(), "current"), previous) &&
              Same(Member(Task(), "target"), target),
          kConflict);
  } else {
    Check(!complete && !task.IsNull() && Cycle(current_) == req.cycle,
          kConflict);
    if (!prior.IsNull())
      Check(Integer(Member(Part(prior, "deployment"), "target"),
                    "deployment_revision") <=
                Integer(previous, "deployment_revision"),
            kConflict);
    receipt_ = Receipt(history_, binding_, task, current_, Latest(history_, b));
  }
  const auto& before = Part(receipt_, "before");
  const auto& candidate = Part(receipt_, "candidate");
  Check(Cycle(before) == req.cycle && Cycle(candidate) == req.target_cycle,
        kConflict);
  if (complete) {
    journal_.Clean();
    Extends(candidate, current_);
  } else if (Same(current_, before)) {
    Check(Same(Latest(history_, b), Part(receipt_, "checkpoint")), kChanged);
    journal_.CheckCommit(candidate, id_);
  } else {
    Check(Same(current_, candidate) && journal_.Last(id_), kConflict);
    journal_.Clean();
  }
  target_ = Member(destination,
                   Member(complete ? current_ : candidate, "switch").IsNull()
                       ? "primary"
                       : "fallback");
}
void Transfer::Repair(const Json& previous, const Json& target, bool complete) {
  const auto& req = owner_.req;
  const auto& origin = Lookup(history_, req.cycle);
  LatestRegistration(history_, previous, origin);
  auto from = req;
  from.package = Text(previous, "package");
  from.manifest = Sha(previous, "manifest_sha256");
  source_ = detail::Qualify(Reg(origin), from);
  // v28 repairs retain the old root as their automatic fallback. During
  // the one-way upgrade the legacy root is only a STOPPED checkpoint.
  // The new automatic fallback must be the independently approved peer.
  if (req.fallback_manifest != from.manifest || req.fallback != from.package)
    r::CheckUpgrade(req, from.manifest);
  Check(from.manifest != req.manifest &&
            Text(target, "deployment_id") == req.id &&
            Text(target, "package") == req.package &&
            Sha(target, "manifest_sha256") == req.manifest,
        kConflict);
  // A retained version must use its checkpoint. A different UUID does not
  // turn a rollback or a copy of a known root into a repair.
  for (const auto& [cycle, row] : history_.cycles)
    Check(cycle == req.id ||
              Sha(Member(Reg(row), "root"), "manifest_sha256") != req.manifest,
          "use retained recovery cycle");
  const bool advanced = Cycle(current_) == req.id;
  Check(advanced || (!complete && Cycle(current_) == req.cycle), kConflict);
  Json saved;
  for (auto name : {"version-registrations", "version-registrations-reserve"}) {
    const size_t limit =
        std::string_view(name) == "version-registrations" ? 16 : 2;
    if (!r::Exists(owner_.Root(), name)) {
      if (pool_.empty()) pool_ = name;
      continue;
    }
    auto dir = r::Child(owner_.Root(), name, false);
    auto names = r::Names(dir.Get(), limit);
    if (names.contains(req.id + ".json")) {
      Check(saved.IsNull(), kConflict);
      saved = r::ReadJson(dir.Get(), req.id + ".json");
      pool_ = name;
    } else if (pool_.empty() && names.size() < limit)
      pool_ = name;
  }
  Check(!pool_.empty() && (!advanced || !saved.IsNull()),
        "version registration capacity reached");
  const auto& before = advanced ? Member(saved, "previous") : current_;
  Check(Cycle(before) == req.cycle &&
            Integer(before, "revision") == req.version_revision,
        kConflict);
  Extends(Member(origin.intent, "candidate"), before);
  if (!origin.checkpoint.IsNull()) Extends(origin.checkpoint, before);
  repair_ = detail::NewIntent(owner_, before, saved);
  const auto& candidate = Member(repair_, "candidate");
  const auto& registration = Member(repair_, "registration");
  Check(
      Sha(Member(Member(Member(Reg(origin), "payloads"), "primary"), "binding"),
          "binary_sha256") !=
          Sha(Member(Member(Member(registration, "payloads"), "primary"),
                     "binding"),
              "binary_sha256"),
      kConflict);
  // The v28 intent retains the complete old policy. There is no root
  // transfer receipt for a fresh cycle.
  receipt_ = Object(
      {{"transfer", Object({{"before", before}, {"candidate", candidate}})}});
  id_ = req.id;
  if (advanced) {
    journal_.Clean();
    Extends(candidate, current_);
    Check(complete || (Same(current_, candidate) && journal_.Last(id_)),
          kConflict);
  } else
    journal_.CheckCommit(candidate, id_);
  target_ = Member(detail::Qualify(registration, req),
                   Member(advanced ? current_ : candidate, "switch").IsNull()
                       ? "primary"
                       : "fallback");
}

const Json& Transfer::Task() const { return Part(receipt_, "deployment"); }
void Transfer::CheckUsage(const Json& usage, const Json& core) const {
  if (Text(usage, "phase") != "active") return;
  // The process may have crashed without a final snapshot. Only a bound,
  // retired generation with a recorded fault can keep this window unsealed.
  // The next Begin still treats its usage as unknown.
  const auto& owner = Member(usage, "owner");
  const auto boot = Text(owner, "boot_id");
  const auto generation = Integer(usage, "generation");
  const auto& generations = Member(core, "generations");
  const auto pid = Integer(owner, "pid");
  Check(generation <= Integer(generations, "model") && pid > 1 &&
            pid <= INT32_MAX,
        kConflict);
  if (boot == SystemId("boot_id")) {
    ProcessRecord live;
    bool gone = false;
    const auto read = ReadProcess(pid, &live, &gone);
    Check(gone || (read.ok() &&
                   live.identity.start_ticks != Integer(owner, "start_ticks")),
          kConflict);
  }
  const auto latest = Integer(generations, "model");
  auto at_current_role = [&](const Json& event) {
    return Integer(event, "generation") ==
           Integer(generations, Text(event, "role").c_str());
  };
  auto faulted = [&](const Json& value) {
    const auto& intent = Member(value, "switch");
    if (intent.IsNull()) return false;
    const auto& first = Member(intent, "fault");
    const auto& terminal = Member(value, "terminal_fault");
    const auto& initial = Member(intent, "generations");
    for (const char* role : {"model", "controller", "gateway"})
      if (Integer(initial, role) > Integer(generations, role)) return false;
    const auto old = Integer(initial, "model");
    if (!terminal.IsNull() && !at_current_role(terminal)) return false;
    if (generation == old) {
      // A grant can advance every role before the replacement's first
      // usage Begin. Validate() binds the primary fault to the original
      // grants and requires a newer role for the terminal fault. Only
      // the latter must match the current generation of its role.
      if (!Member(value, "completed").IsNull() ||
          boot != Text(first, "boot_id"))
        return false;
      if (!terminal.IsNull()) return true;
      if (latest == generation) return at_current_role(first);
      // Core quarantine may have preempted the second attribution.
      if (!Member(core, "quarantine").IsNull())
        for (const auto& row : Member(core, "failures").array)
          if (Integer(row, "generation") == latest) return true;
      return false;
    }
    return generation == latest && generation > old && !terminal.IsNull() &&
           boot == Text(terminal, "boot_id");
  };
  if (faulted(Part(receipt_, "before")) || faulted(Part(receipt_, "candidate")))
    return;
  // Core quarantine has priority over a second model attribution.
  if (generation == latest && !Member(core, "quarantine").IsNull() &&
      Text(Member(core, "clock"), "boot_id") == boot) {
    for (const auto& row : Member(core, "failures").array)
      if (Integer(row, "generation") == generation) return;
  }
  Check(false, kConflict);
}

Json Transfer::Source(const Json& policy) const {
  // A debit can survive shutdown before profile migration. Accept only
  // the old primary or the exact authorized migrated profile in that gap.
  const auto& before = Part(receipt_, "before");
  bool backup = !Member(before, "switch").IsNull();
  if (backup && Member(before, "completed").IsNull() &&
      Sha(policy, "registry_sha256") ==
          Sha(Member(source_, "primary"), "registry_sha256"))
    backup = false;
  return Member(source_, backup ? "fallback" : "primary");
}

void Transfer::Checkpoint(const Json& value) {
  owner_.Verify();
  const auto cycle = Cycle(value);
  const auto& row = Lookup(history_, cycle);
  auto dir = r::Child(owner_.Root(), row.pool, true);
  const auto identity = Object({{"format", String("q4t-version-checkpoint-v1")},
                                {"binding", binding_},
                                {"cycle_id", String(cycle)},
                                {"registration_sha256", String(row.digest)}});
  const auto record = [&](const Json& snapshot) {
    return Object({{"identity", identity}, {"snapshot", snapshot}});
  };
  r::Persist(dir.Get(), cycle + ".bound", Canonical(identity));
  const auto bytes = Canonical(record(value));
  Check(bytes.size() <= 24 * 1024, kConflict);
  if (row.checkpoint.IsNull()) {
    r::Persist(dir.Get(), cycle + ".json", bytes);
  } else {
    Extends(row.checkpoint, value);
    const auto old = record(row.checkpoint);
    r::Persist(dir.Get(), cycle + ".json", bytes, &old);
  }
}

void Transfer::Save() {
  owner_.Verify();
  if (!repair_.IsNull()) {
    detail::InstallIntent(owner_, repair_, pool_);
    return;
  }
  const auto& old = history_.receipt;
  r::Persist(owner_.Root(), kReceipt, Canonical(receipt_),
             old.IsNull() ? nullptr : &old);
  Checkpoint(Part(receipt_, "before"));
}

void Transfer::Commit() {
  const auto& candidate = Part(receipt_, "candidate");
  if (!Same(current_, candidate)) journal_.Commit(candidate, id_);
  if (repair_.IsNull()) Checkpoint(candidate);
  Verify();
}

void Transfer::Verify() const {
  owner_.Verify();
  journal_.Clean();
  const auto head = journal_.Current();
  Extends(Part(receipt_, "candidate"), head);
  const auto final = History(owner_.Root(), binding_, head);
  if (!repair_.IsNull()) {
    Check(Same(final.receipt, history_.receipt) &&
              Same(Lookup(final, id_).intent, repair_) &&
              final.cycles.size() ==
                  history_.cycles.size() + !history_.cycles.contains(id_),
          kChanged);
  } else {
    Check(Same(final.receipt, receipt_) &&
              final.cycles.size() == history_.cycles.size(),
          kChanged);
  }
  for (const auto& [id, row] : history_.cycles) {
    const auto& after = Lookup(final, id);
    Check(row.digest == after.digest && row.pool == after.pool, kChanged);
    if (id != owner_.req.cycle && id != owner_.req.target_cycle)
      Check(Same(row.checkpoint, after.checkpoint), kChanged);
  }
}
}  // namespace q4t::service::native::versions
