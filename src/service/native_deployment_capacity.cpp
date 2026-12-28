// Explicit, stopped retirement of one obsolete entry per full v28 pool.
// Nothing is deleted. An operator supplies the digest of the reviewed plan.
// The same inventory is reconstructed on either side of every atomic move.
#include "native_repair.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>

#include "native_access.h"
#include "native_approval.h"

namespace q4t::service::native::registration {
namespace {
constexpr auto kArchive = "native-deployment-archive";
constexpr auto kIntents = "service-publication-intents";
constexpr auto kPrivate = ".q4t-publication";
constexpr auto kSlots = "generations";
constexpr auto kBase = "version-registrations";
constexpr auto kReserve = "version-registrations-reserve";
constexpr auto kBusy = "pending publication requires exact resume";
constexpr auto kFull = "no retired record outside the protected history";
constexpr auto kStale = "deployment retirement plan changed";

struct Action {
  std::string pool, name, slot;
  Json match;
  Json Row() const {
    return Object({{"pool", String(pool)},
                   {"name", String(name)},
                   {"slot", String(slot)},
                   {"match", match}});
  }
};

Json Stamp(int fd, const std::string& name, const std::string& digest) {
  struct stat st {};
  Check(!fstatat(fd, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) &&
            st.st_uid == geteuid(),
        kChanged);
  return Object({{"device", Unsigned(st.st_dev)},
                 {"inode", Unsigned(st.st_ino)},
                 {"sha256", String(digest)}});
}

std::string RegistrationPool(const versions::detail::Record& row) {
  return row.pool == "version-checkpoints" ? kBase : kReserve;
}

void CheckRequest(const Json& row, const std::string& file,
                  const Authority& owner) {
  const auto v = Integer(row, "version");
  const auto id = Text(row, "request_id");
  const auto& before = Member(row, "base");
  const auto& desc = Member(row, "deployment");
  Check(
      (v == 1 || v == 2) && row.object.size() == (v == 1 ? 8u : 9u) &&
          Text(row, "format") ==
              "q4t-publication-intent-v" + std::to_string(v) &&
          Member(row, "rollback").IsBool() && AccessUuid(id) &&
          file == id + ".json" &&
          Same(Member(row, "binding"), owner.Binding()) &&
          Text(before, "root") == owner.req.root &&
          Text(desc, "package") == Text(Member(before, "current"), "package") &&
          Sha(desc, "manifest_sha256") ==
              Sha(Member(before, "current"), "manifest_sha256"),
      kInvalid);
  if (v == 2) {
    const auto& extra = Member(row, "model_history");
    const auto& target = Member(extra, "descriptor");
    const auto& proof = Member(extra, "acceptance");
    Check(w::HasKeys(extra, {"descriptor", "acceptance"}) &&
              w::HasKeys(target, {"package", "manifest_sha256"}) &&
              Text(target, "package").starts_with('/') &&
              w::HasKeys(proof, {"release", "decision", "content_report",
                                 "upstream_index"}),
          kInvalid);
    Sha(target, "manifest_sha256");
    for (const auto& [_, v] : proof.object) {
      Check(w::HasKeys(v, {"path", "sha256"}) &&
                Text(v, "path").starts_with('/') &&
                Text(v, "path").size() <= 4096,
            kInvalid);
      Sha(v, "sha256");
    }
  }
  deployment::Descriptor(desc, owner.req.service);
  ValidatePhase(before, owner.req.service, true);
  Check(Text(before, "phase") != "prepared", kBusy);
  // Validate the target as a stable snapshot without replaying any intent.
  auto copy = before;
  Set(copy, "revision", Unsigned(2));
  Set(copy, "history",
      List({Object({{"previous", Member(before, "current")},
                    {"selected", Member(row, "target")},
                    {"request_id", String(id)},
                    {"rollback", Member(row, "rollback")}})}));
  Set(copy, "fresh", Boolean(false));
  Set(copy, "phase", String("stable"));
  Set(copy, "current", Member(row, "target"));
  deployment::Stable(copy, owner.req.service, true);
}

class Inventory {
 public:
  Inventory(const Authority& a, const Stopped& view, const Json& policy)
      : owner(a),
        stopped(view),
        req(a.req),
        state(a.Root()),
        head(policy),
        rows(versions::detail::History(state, owner.Binding(), head)) {
    Check(Text(Member(head, "registry"), "cycle_id") == req.cycle, kChanged);
    versions::detail::Qualify(rows.selected, req);
    auto root = profiles::Directory(req.root);
    priv = Child(root.Get(), kPrivate, false);
    pools[kSlots] = Child(priv.Get(), kSlots, false);
    for (auto name : {kBase, kReserve, kIntents})
      if (Exists(state, name)) pools[name] = Child(state, name, false);
    Check(pools.contains(kBase) && pools.contains(kIntents), kInvalid);
    if (!req.plan.empty() && Exists(state, kArchive)) {
      auto base = Child(state, kArchive, false);
      if (Exists(base.Get(), req.plan)) {
        archive = Child(base.Get(), req.plan, false);
        if (Exists(archive.Get(), "plan.json")) {
          saved = ReadJson(archive.Get(), "plan.json");
          Check(Digest(Canonical(saved)) == req.plan, kStale);
        } else
          Check(Names(archive.Get(), 0).empty(), kChanged);
      }
    }
    for (const auto& [pool, dir] : pools) {
      size_t bound = pool == kIntents ? 128
                     : pool == kSlots ? 32
                     : pool == kBase  ? 16
                                      : 2;
      auto& live = names[pool];
      live = Names(dir.Get(), bound);
      if (saved.IsNull()) continue;
      for (const auto& action : Member(saved, "moves").array) {
        if (Text(action, "pool") != pool) continue;
        auto name = Text(action, "name"), slot = Text(action, "slot");
        Check((slot == "generation" || slot == "intent" || slot == "cycle") &&
                  !name.contains('/') && !name.contains('\0') && name != "." &&
                  name != "..",
              kInvalid);
        bool retired = Exists(archive.Get(), slot);
        Check(retired != live.contains(name), kStale);
        if (retired) {
          live.insert(name);
          parked[{pool, name}] = slot;
        }
      }
      Check(live.size() <= bound, kStale);
    }
  }

  Json Review() {
    const auto& pub = stopped.current;
    auto protect = [&](const Json& item) {
      generations.insert(Sha(item, "generation_sha256"));
      roots.insert(Sha(item, "manifest_sha256"));
    };
    protect(Member(pub, "current"));
    for (const auto& row : Member(pub, "history").array) {
      protect(Member(row, "previous"));
      protect(Member(row, "selected"));
      requests.insert(Text(row, "request_id"));
    }
    const auto deployed = stopped.deployment.Current();
    for (const auto& row : Member(deployed, "history").array)
      roots.insert(Sha(row, "manifest_sha256"));
    // A retained backup may be older than the publication history. It
    // cannot be retired and then registered as an untried primary.
    roots.insert(
        Sha(Member(Member(Member(head, "registry"), "payloads"), "fallback"),
            "manifest_sha256"));
    RequestSlot();
    CycleSlot();
    GenerationSlot();
    if (!moves.empty()) {
      CheckMounts();
      CheckReferences();
    }
    auto list = List();
    for (const auto& item : moves) list.array.push_back(item.Row());
    return Object({{"format", String("q4t-native-deployment-plan-v1")},
                   {"binding", owner.Binding()},
                   {"root", String(req.root)},
                   {"revision", Unsigned(req.revision)},
                   {"cycle_id", String(req.cycle)},
                   {"publication_sha256", String(Digest(Canonical(pub)))},
                   {"head_sha256", String(Digest(Canonical(head)))},
                   {"inventory_sha256", String(Digest(inventory))},
                   {"moves", list}});
  }

  void Apply(const Json& plan, bool restore);
  Json Describe(const Json& plan) const;

 private:
  using Location = std::pair<int, std::string>;
  Location Find(const std::string& pool, const std::string& name) const {
    auto it = parked.find({pool, name});
    return it == parked.end() ? Location{pools.at(pool).Get(), name}
                              : Location{archive.Get(), it->second};
  }
  void CheckMounts() const;
  void CheckReferences() const;
  void RequestSlot();
  void GenerationSlot();
  void CycleSlot();
  Json Match(int parent, const std::string& name, const std::string& slot,
             const std::string& original) const;
  const Authority& owner;
  const Stopped& stopped;
  const Request& req;
  int state;
  const Json& head;
  versions::detail::Snapshot rows;
  OwnedFd priv, archive;
  Json saved;
  std::map<std::string, OwnedFd> pools;
  std::map<std::string, std::set<std::string>> names;
  std::map<std::pair<std::string, std::string>, std::string> parked;
  std::set<std::string> requests, roots, generations;
  std::vector<Action> moves;
  std::string inventory;
};

// A bind mount can have the same device number yet reject renameat2
// with EXDEV. Check every parent and entry before committing to a plan.
// A partially applied operation must never strand the stopped service.
void Inventory::CheckMounts() const {
  constexpr auto error = "retirement requires one writable mount";
  auto mount = [&](int dir, const char* name = "") {
    struct statx info {};
    Check(!statx(dir, name, AT_EMPTY_PATH | AT_SYMLINK_NOFOLLOW, STATX_MNT_ID,
                 &info) &&
              (info.stx_mask & STATX_MNT_ID),
          error);
    return info.stx_mnt_id;
  };
  const auto expected = mount(state);
  if (Exists(state, kArchive)) {
    auto home = Child(state, kArchive, false);
    Check(mount(home.Get()) == expected, error);
    if (archive.Get() >= 0) Check(mount(archive.Get()) == expected, error);
  }
  for (const auto& item : moves) {
    const auto [parent, name] = Find(item.pool, item.name);
    Check(mount(pools.at(item.pool).Get()) == expected &&
              mount(parent) == expected &&
              mount(parent, name.c_str()) == expected,
          error);
  }
}

// History rows contain snapshots, but a path in a live state or release
// can still reference a retired file. Walk only private, pinned directories.
void Inventory::CheckReferences() const {
  std::vector<std::string> paths;
  for (const auto& item : moves) {
    auto base = item.pool == kSlots ? req.root + "/" + kPrivate : req.state;
    paths.push_back(base + "/" + item.pool + "/" + item.name);
  }
  auto inspect = [&](auto&& visit, const Json& value) -> void {
    if (value.IsString()) {
      for (const auto& path : paths)
        Check(value.str != path && !value.str.starts_with(path + "/"),
              "retired entry is still referenced");
    }
    for (const auto& row : value.array) visit(visit, row);
    for (const auto& [_, row] : value.object) visit(visit, row);
  };
  size_t bytes = 32 * 1024 * 1024;
  size_t entries = 4096;
  auto scan = [&](int fd, const std::string& name) {
    struct stat st {};
    Check(!fstatat(fd, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) &&
              S_ISREG(st.st_mode) && st.st_size > 0 &&
              size_t(st.st_size) <= bytes && st.st_size <= 4 * 1024 * 1024,
          kChanged);
    bytes -= st.st_size;
    std::string hash;
    inspect(inspect, ReadOnly(fd, name, st.st_size, hash));
  };
  auto walk = [&](auto&& visit, int dir, int depth) -> void {
    Check(depth < 16, kInvalid);
    auto files = Names(dir, entries);
    entries -= files.size();
    for (const auto& file : files) {
      if (depth == 0 &&
          (file == "runs" || file == kIntents || file == kArchive))
        continue;
      struct stat st {};
      Check(!fstatat(dir, file.c_str(), &st, AT_SYMLINK_NOFOLLOW), kChanged);
      if (S_ISDIR(st.st_mode))
        visit(visit, Child(dir, file, false).Get(), depth + 1);
      else if (file.ends_with(".json"))
        scan(dir, file);
    }
  };
  walk(walk, state, 0);
  for (const auto& name : generations) {
    auto dir = Child(pools.at(kSlots).Get(), name, false);
    auto data = ReadJson(dir.Get(), "generation.json");
    Check(Digest(Canonical(data)) == name, kChanged);
    // Sealed v28 metadata can be mode 0400. Journal reads still require 0600.
    constexpr auto key = "service.release.json";
    OwnedFd file(
        openat(dir.Get(), key, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
    struct stat st {};
    Check(!fstat(file.Get(), &st) && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
              st.st_uid == geteuid() &&
              ((st.st_mode & 07777) == 0400 || (st.st_mode & 07777) == 0600),
          kChanged);
    std::string raw;
    profiles::VerifyFile(file.Get(), st, Sha(Member(data, "files"), key),
                         std::min<size_t>(bytes, 4 * 1024 * 1024), &raw);
    bytes -= raw.size();
    inspect(inspect, Decode(raw));
  }
}

void Inventory::RequestSlot() {
  auto& files = names[kIntents];
  std::string oldest;
  auto revision = req.revision;
  for (const auto& file : files) {
    const auto [fd, name] = Find(kIntents, file);
    std::string hash;
    auto row = ReadOnly(fd, name, 96 * 1024, hash);
    CheckRequest(row, file, owner);
    const auto& base = Member(row, "base");
    const auto before = Integer(base, "revision");
    // A request may be durable before the first journal write. Finish it
    // before changing the set of protected directories or version roots.
    Check(before < req.revision, kBusy);
    inventory += file + hash;
    if (before < revision && !requests.contains(Text(row, "request_id"))) {
      revision = before;
      oldest = file;
    }
  }
  if (files.size() < 128) return;
  Check(!oldest.empty(), kFull);
  auto [fd, name] = Find(kIntents, oldest);
  moves.push_back(
      {kIntents, oldest, "intent", Match(fd, name, "intent", oldest)});
}

void Inventory::CycleSlot() {
  const auto count = names[kBase].size() + names[kReserve].size();
  // A successor may carry the sole final outcome of a retained root.
  // Keep that evidence even if the successor itself left public history.
  std::set<std::string> witnesses;
  for (const auto& [id, row] : rows.cycles) {
    const auto& previous = Member(row.intent, "previous");
    if (!previous.IsNull() && roots.contains(Sha(Member(previous, "registry"),
                                                 "root_manifest_sha256")))
      witnesses.insert(id);
  }
  std::string pool, chosen;
  auto revision = Integer(head, "revision");
  for (auto family : {kBase, kReserve}) {
    for (const auto& file : names[family]) {
      auto [fd, name] = Find(family, file);
      std::string hash;
      const auto row = ReadOnly(fd, name, 64 * 1024, hash);
      const auto id = file.substr(0, 36);
      Check(AccessUuid(id) && file == id + ".json", kInvalid);
      const auto& candidate = Member(row, "candidate");
      const auto before = Integer(candidate, "revision");
      const auto& root = Member(Member(row, "registration"), "root");
      Check(Text(Member(candidate, "registry"), "cycle_id") == id &&
                Same(Member(row, "binding"), owner.Binding()) &&
                Sha(root, "manifest_sha256") ==
                    Sha(Member(candidate, "registry"), "root_manifest_sha256"),
            kInvalid);
      inventory += std::string(family) + file + hash;
      if (name == file) {
        const auto& live = rows.cycles.at(id);
        Check(live.digest == hash && RegistrationPool(live) == family,
              kChanged);
        // Any checkpoint, including one referenced by a transfer receipt,
        // stays online even if the publication already rolled out of history.
        if (!live.checkpoint.IsNull()) continue;
      } else {
        Check(!rows.cycles.contains(id) && !rows.revisions.contains(before),
              kStale);
      }
      if (id == req.cycle || witnesses.contains(id) ||
          roots.contains(Sha(root, "manifest_sha256")) || before >= revision)
        continue;
      pool = family;
      chosen = file;
      revision = before;
    }
  }
  if (count < 18) return;
  Check(!chosen.empty(), kFull);
  auto [fd, name] = Find(pool, chosen);
  moves.push_back({pool, chosen, "cycle", Match(fd, name, "cycle", chosen)});
}

void Inventory::GenerationSlot() {
  const auto& files = names[kSlots];
  std::string choice;
  for (const auto& key : files) {
    Check(AccessHash(key), kInvalid);
    const auto [fd, name] = Find(kSlots, key);
    auto dir = Child(fd, name, false);
    auto gen = ReadJson(dir.Get(), "generation.json");
    Check(Digest(Canonical(gen)) == key && Text(gen, "root") == req.root &&
              Text(gen, "service_id") == req.service,
          kChanged);
    inventory += key;
    if (!generations.contains(key) &&
        !roots.contains(Sha(gen, "manifest_sha256")) && choice.empty())
      choice = key;
  }
  if (files.size() < 32) return;
  Check(!choice.empty(), kFull);
  auto [fd, name] = Find(kSlots, choice);
  moves.push_back(
      {kSlots, choice, "generation", Match(fd, name, "generation", choice)});
}

Json Inventory::Match(int parent, const std::string& name,
                      const std::string& slot,
                      const std::string& original) const {
  if (slot != "generation") {
    std::string digest;
    ReadOnly(parent, name, 96 * 1024, digest);
    return Stamp(parent, name, digest);
  }
  auto dir = Child(parent, name, false);
  const int fd = dir.Get();
  auto data = ReadJson(fd, "generation.json");
  const auto& files = Member(data, "files");
  Check(
      Same(data, ReadJson(fd, "intent.json")) &&
          Text(data, "format") == "q4t-default-generation-v1" &&
          Integer(data, "version") == 1 && Text(data, "root") == req.root &&
          Text(data, "service_id") == req.service &&
          Digest(Canonical(data)) == original &&
          w::HasKeys(files, {"q4t", "q4t.release.json", "service.release.json",
                             "service.acceptance.json"}),
      kChanged);
  CheckLink(fd, "service", Text(data, "package"));
  const auto entries = Names(fd, 8);
  const bool shell = entries.contains("hosted-shell");
  if (shell) CheckLink(fd, "hosted-shell", "service/engine/hosted-shell");
  Check(entries.size() == (shell ? 8u : 7u), kChanged);
  for (auto key : {"q4t", "q4t.release.json", "service.release.json",
                   "service.acceptance.json"}) {
    OwnedFd file(
        openat(fd, key, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
    struct stat st {};
    Check(!fstat(file.Get(), &st) && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
              st.st_uid == geteuid() && !(st.st_mode & 0077) && st.st_size > 0,
          kChanged);
    std::string bytes;
    profiles::VerifyFile(file.Get(), st, Sha(files, key), 512 * 1024 * 1024,
                         &bytes);
  }
  return Stamp(parent, name, original);
}

void Inventory::Apply(const Json& plan, bool restore) {
  Check(!moves.empty() && Digest(Canonical(plan)) == req.plan &&
            (saved.IsNull() || Same(saved, plan)),
        kStale);
  stopped.Verify();
  if (saved.IsNull()) {
    Check(!restore, kStale);
    auto base = Child(state, kArchive, true);
    archive = Child(base.Get(), req.plan, true);
    CheckMounts();
    Create(archive.Get(), "plan.json", plan);
  }
  owner.BeginOperation();
  for (const auto& item : moves) {
    int active = pools.at(item.pool).Get();
    const int retired = archive.Get();
    const auto& slot = item.slot;
    const auto& file = item.name;
    bool moved = Exists(retired, slot);
    Check(moved != Exists(active, file), kStale);
    auto check = [&](int fd, const std::string& key) {
      Check(Same(Match(fd, key, slot, file), item.match), kStale);
    };
    check(moved ? retired : active, moved ? slot : file);
    if (restore == moved) {
      stopped.Verify();
      const int source = restore ? retired : active,
                destination = restore ? active : retired;
      const auto& before = restore ? slot : file;
      const auto& after = restore ? file : slot;
      Check(!renameat2(source, before.c_str(), destination, after.c_str(),
                       RENAME_NOREPLACE),
            kSync);
    }
    Sync(active);
    Sync(retired);
    check(restore ? active : retired, restore ? file : slot);
  }
  stopped.Verify();
  Inventory final(owner, stopped, head);
  Check(Same(final.Review(), plan) &&
            final.parked.size() == (restore ? 0 : moves.size()),
        kStale);
}

Json Inventory::Describe(const Json& plan) const {
  Json choices = List();
  for (const auto& item : moves)
    choices.array.push_back(
        Object({{"pool", String(item.pool)}, {"name", String(item.name)}}));
  return Object({{"format", String("q4t-native-deployment-capacity-v1")},
                 {"revision", Unsigned(req.revision)},
                 {"version_revision", Member(head, "revision")},
                 {"desired", String("STOPPED")},
                 {"model_actions", Boolean(false)},
                 {"automatic_start", Boolean(false)},
                 {"intents", Unsigned(names.at(kIntents).size())},
                 {"generations", Unsigned(names.at(kSlots).size())},
                 {"registrations",
                  Unsigned(names.at(kBase).size() + names.at(kReserve).size())},
                 {"plan_sha256", String(Digest(Canonical(plan)))},
                 {"entries", choices}});
}
}  // namespace

Json Capacity(const Authority& owner, const std::string& action) {
  Stopped stopped(owner);
  if (!owner.req.retire.empty())
    CheckApprovedRoot(Member(stopped.current, "current"), kRev798Primary,
                      kRev798Approval);
  Journal version(owner, Kind::Version);
  version.Clean();
  auto policy = version.Current();
  Inventory inventory(owner, stopped, policy);
  auto plan = inventory.Review();
  auto result = inventory.Describe(plan);
  const bool restore = action == "managed-restore";
  bool apply = action != "managed-deployment-plan";
  if (apply) inventory.Apply(plan, restore);
  stopped.Verify();
  version.Clean();
  if (apply) owner.FinishOperation();
  result.object.emplace_back("archived", Boolean(apply && !restore));
  result.object.emplace_back("restored", Boolean(restore));
  return result;
}
}  // namespace q4t::service::native::registration
