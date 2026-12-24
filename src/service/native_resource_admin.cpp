// Standalone resource installation authority. This program does not spawn
// processes or load the inference engine. Only root can invoke operations.
#include "native_resource_admin.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <filesystem>
#include <map>
#include <stdexcept>

#include "native_access.h"

namespace q4t::service::native::resources::admin {
namespace {
using profiles::Canonical;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
using Options = std::map<std::string, std::string>;
constexpr auto kInvalid = "invalid resource authority";
constexpr auto kHistory = "private installation history required";
constexpr auto kUnsafe = "unsafe resource administration path";
constexpr auto kIdentity = "resource installation identity changed";
constexpr auto kWrite = "resource record commit incomplete";
constexpr auto kPrivate = "installation.json";
constexpr auto kPublic = "resource.json";
constexpr auto kPending = "installation.json.pending";
constexpr auto kLock = "admin.lock";
constexpr auto kFormat = "q4t-resource-installation-v2";
constexpr int kRead = O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK;
constexpr uint64_t kMiB = 1 << 20;

void Put(Json& object, const char* key, Json value) {
  for (auto& [name, existing] : object.object) {
    if (name == key) {
      existing = std::move(value);
      return;
    }
  }
  object.object.emplace_back(key, std::move(value));
}

void Advance(Json& value, const char* phase) {
  const auto revision = Integer(value, "revision");
  Check(revision < INT64_MAX, kInvalid);
  Put(value, "phase", String(phase));
  Put(value, "revision", Unsigned(revision + 1));
}

Json Policy(uint64_t high, uint64_t max, uint64_t tasks) {
  Check(high >= 32 && high <= max && max <= 128 * 1024 && tasks >= 8 &&
            tasks <= 4096,
        "invalid resource limits");
  auto leaf = [](uint64_t high, uint64_t max, uint64_t tasks) {
    return Object({{"memory_high_bytes", Unsigned(high * kMiB)},
                   {"memory_max_bytes", Unsigned(max * kMiB)},
                   {"pids_max", Unsigned(tasks)}});
  };
  return Object({{"service", leaf(high, max, tasks)},
                 {"outer", leaf(384, 512, 64)},
                 {"swap_max_bytes", Unsigned(0)},
                 {"oom_group", Boolean(true)},
                 {"physical_ram_limit", Boolean(false)}});
}

Json Public(const Json& authority) {
  auto result = Object({});
  for (auto key : {"format", "service_id", "domain_id", "runtime_uid",
                   "runtime_gid", "revision", "phase", "record"})
    Put(result, key, Member(authority, key));
  Put(result, "admission_enabled",
      Boolean(Text(authority, "phase") == "ready"));
  Put(result, "model_actions", Boolean(false));
  Put(result, "device_authorized", Boolean(false));
  return result;
}

void Preflight(const Json& value, const std::string& path) {
  // Check argv bytes before passing the path to the canonical ledger encoder.
  Json parsed;
  Check(path.size() <= 4096 && w::Parse(Encode(String(path)), &parsed).ok() &&
            parsed.IsString() && parsed.str == path,
        kUnsafe);
  auto visible = Public(value);
  Put(visible, "record", LargestRecord(value));
  Put(visible, "revision", Unsigned(INT64_MAX));
  Put(visible, "phase", String("ready"));
  Put(visible, "admission_enabled", Boolean(true));
  Validate(Object({{"directory", parsed}, {"publication", visible}}));
}

void ValidateAuthority(const Json& value, const std::string& path,
                       const std::string& service) {
  const auto phase = Text(value, "phase");
  const bool renewing = phase == "renewing";
  const bool previous = value.Has("previous_record");
  Check(value.IsObject() && value.object.size() == 9u + renewing + previous &&
            value.Has("renewal") == renewing &&
            Text(value, "format") == kFormat &&
            Text(value, "service_id") == service && AccessUuid(service) &&
            AccessUuid(Text(value, "domain_id")),
        kInvalid);
  for (auto key : {"runtime_uid", "runtime_gid"}) {
    const auto id = Integer(value, key);
    Check(id && id < UINT32_MAX, kInvalid);
  }
  const auto& policy = Member(value, "policy");
  const auto& target = Member(policy, "service");
  const auto normalized = Policy(Integer(target, "memory_high_bytes") / kMiB,
                                 Integer(target, "memory_max_bytes") / kMiB,
                                 Integer(target, "pids_max"));
  Check(Canonical(normalized) == Canonical(policy), kInvalid);
  const auto& record = Member(value, "record");
  const auto revision = Integer(value, "revision");
  if (phase == "prepared") {
    Check(record.IsNull() && !revision && !previous, kInvalid);
    Preflight(value, path);
    return;
  }
  Check(phase == "ready" || renewing || phase == "revoking" ||
            phase == "empty" || phase == "removed",
        kInvalid);
  auto verify = [&](const Json& item) {
    auto visible = Public(value);
    Put(visible, "record", item);
    Put(visible, "phase", String("ready"));
    Put(visible, "admission_enabled", Boolean(true));
    Validate(Object({{"directory", String(path)}, {"publication", visible}}));
    Check(Canonical(Member(item, "policy")) == Canonical(policy), kIdentity);
  };
  verify(record);
  if (previous) {
    const auto& prior = Member(value, "previous_record");
    verify(prior);
    Check(Text(prior, "boot_id") != Text(record, "boot_id"), kIdentity);
  }
  if (renewing) {
    const auto& renewal = Member(value, "renewal");
    const auto target_boot = Text(renewal, "target_boot");
    Check(w::HasKeys(renewal, {"target_boot", "source_sha256"}) &&
              AccessUuid(target_boot) &&
              target_boot != Text(record, "boot_id") &&
              Text(renewal, "source_sha256") == Digest(Canonical(record)),
          kIdentity);
  }
}

void Regular(const struct stat& st, bool visible = false) {
  const auto mode = st.st_mode & 07777;
  Check(S_ISREG(st.st_mode) && !st.st_uid && st.st_nlink == 1 &&
            (mode == 0600 || (visible && mode == 0644)),
        kUnsafe);
}

void Named(int parent, const char* name, int fd) {
  struct stat named {};
  Check(fstatat(parent, name, &named, AT_SYMLINK_NOFOLLOW) == 0 &&
            profiles::SameFile(named, Stat(fd)),
        kIdentity);
}

Json LoadFile(int parent, const char* name, const Json* first = nullptr) {
  OwnedFd fd(openat(parent, name, kRead | O_RDONLY));
  const auto before = Stat(fd.Get());
  Regular(before);
  Check((before.st_size > 0 || first) && before.st_size <= 65536, kHistory);
  std::string raw(before.st_size + 1, '\0');
  const auto n = read(fd.Get(), raw.data(), raw.size());
  Check(n == before.st_size && profiles::SameFile(before, Stat(fd.Get())),
        kHistory);
  Named(parent, name, fd.Get());
  raw.resize(n);
  Json value;
  if (!w::Parse(raw, &value).ok()) {
    // Only the very first private temporary can predate every durable
    // authority, public record and kernel mutation. Never reset a head.
    Check(first != nullptr, kHistory);
    return *first;
  }
  return value;
}

void Store(int dir, const char* name, const Json& value, bool visible) {
  const auto raw = Canonical(value);
  Check(!raw.empty() && raw.size() <= 65536, kInvalid);
  const auto pending = std::string(name) + ".pending";
  OwnedFd fd(openat(dir, pending.c_str(), kRead | O_WRONLY | O_CREAT, 0600));
  Regular(Stat(fd.Get()), visible);
  Check(ftruncate(fd.Get(), 0) == 0, kWrite);
  for (size_t pos = 0; pos < raw.size();) {
    const auto n = write(fd.Get(), raw.data() + pos, raw.size() - pos);
    if (n < 0 && errno == EINTR) continue;
    Check(n > 0, kWrite);
    pos += n;
  }
  Check((!visible || fchmod(fd.Get(), 0644) == 0) && fsync(fd.Get()) == 0,
        kWrite);
  Named(dir, pending.c_str(), fd.Get());
  Check(renameat(dir, pending.c_str(), dir, name) == 0 && fsync(dir) == 0,
        kWrite);
}

void Mode(int fd, mode_t expected) {
  const auto st = Stat(fd);
  Check(!st.st_uid && S_ISDIR(st.st_mode) && (st.st_mode & 07777) == expected,
        kUnsafe);
}

class Installation {
 public:
  Installation(const std::string& path, const std::string& service, bool init)
      : path_(path), service_(service) {
    const std::filesystem::path absolute(path);
    Check(absolute.is_absolute() &&
              absolute.lexically_normal().string() == path &&
              !absolute.filename().empty() && path.size() <= 4096,
          kUnsafe);
    auto parent = Secure(absolute.parent_path().string());
    const auto name = absolute.filename().string();
    if (init && !Exists(parent.Get(), name))
      Check(mkdirat(parent.Get(), name.c_str(), 0755) == 0, kUnsafe);
    root_.Reset(
        openat(parent.Get(), name.c_str(), kRead | O_RDONLY | O_DIRECTORY));
    Mode(root_.Get(), 0755);
    // A crash can precede the first temporary. Only an explicit init can
    // resume this exact unpublished prefix. Never chmod an existing path.
    if (init && !Exists(root_.Get(), "admin")) {
      ExactContents(root_.Get(), {});
      Check(mkdirat(root_.Get(), "admin", 0700) == 0, kWrite);
    }
    admin_.Reset(openat(root_.Get(), "admin", kRead | O_RDONLY | O_DIRECTORY));
    Mode(admin_.Get(), 0700);
    if (!Exists(admin_.Get(), kPrivate)) {
      Check(init, kHistory);
      ExactContents(root_.Get(), {"admin"});
      ExactContents(admin_.Get(), {kLock, kPending});
      Check(fsync(root_.Get()) == 0 && fsync(parent.Get()) == 0, kWrite);
    }
    lock_.Reset(openat(admin_.Get(), kLock, kRead | O_RDWR | O_CREAT, 0600));
    Regular(Stat(lock_.Get()));
    Check(flock(lock_.Get(), LOCK_EX | LOCK_NB) == 0,
          "resource administrator busy");
    Verify();
  }

  Json Execute(const std::string& op, const Json& initial) {
    if (op != "status") Independent();
    Json value;
    if (!Exists(admin_.Get(), kPrivate)) {
      Check(op == "init", kHistory);
      ExactContents(root_.Get(), {"admin"});
      ExactContents(admin_.Get(), {kLock, kPending});
      value = Exists(admin_.Get(), kPending)
                  ? LoadFile(admin_.Get(), kPending, &initial)
                  : initial;
      Check(Text(value, "phase") == "prepared", kHistory);
      MatchInitial(value, initial);
      Commit(value);
    } else {
      value = LoadFile(admin_.Get(), kPrivate);
      ValidateAuthority(value, path_, service_);
    }
    if (op == "init") MatchInitial(value, initial);
    if (op == "status") return Status(value);
    if (op == "remove") return Revoke(value);
    const auto phase = Text(value, "phase");
    if (phase == "renewing" || op == "renew") return Renew(value);
    Check(phase == "prepared" || phase == "ready",
          "installation is being removed");
    if (phase == "prepared") {
      auto record = Create(value);
      Put(value, "record", std::move(record));
      Advance(value, "ready");
      Commit(value);
    } else {
      KernelStatus(Member(value, "record"));
      Publish(value);
    }
    return Public(value);
  }

 private:
  void Verify() const {
    auto current = Secure(path_);
    Named(current.Get(), "admin", admin_.Get());
    Check(Canonical(Identity(Stat(current.Get()))) ==
              Canonical(Identity(Stat(root_.Get()))),
          kIdentity);
    Mode(current.Get(), 0755);
    Mode(admin_.Get(), 0700);
    Named(admin_.Get(), kLock, lock_.Get());
    Regular(Stat(lock_.Get()));
  }

  void Independent() const {
    for (auto name :
         {"device-association.json", "device-association-bound.json",
          "device-association.json.published"})
      Check(!Exists(admin_.Get(), name) &&
                !Exists(admin_.Get(), std::string(name) + ".pending"),
            "use the associated device authority");
  }

  void MatchInitial(const Json& value, const Json& initial) const {
    for (auto name : {"service_id", "runtime_uid", "runtime_gid", "policy"})
      Check(Canonical(Member(value, name)) == Canonical(Member(initial, name)),
            kIdentity);
  }
  void Publish(const Json& value) {
    Verify();
    Store(root_.Get(), kPublic, Public(value), true);
  }
  void Commit(const Json& value) {
    ValidateAuthority(value, path_, service_);
    Verify();
    Store(admin_.Get(), kPrivate, value, false);
    Publish(value);
  }
  Json Status(const Json& value) {
    auto result = Public(value);
    const bool ready = Text(value, "phase") == "ready";
    const auto& record = Member(value, "record");
    const bool stale = ready && Text(record, "boot_id") != SystemId("boot_id");
    Put(result, "kernel_verified", Boolean(ready && !stale));
    if (stale) {
      Put(result, "admission_enabled", Boolean(false));
      Put(result, "renewal_required", Boolean(true));
    } else if (ready) {
      const auto state = KernelStatus(record);
      for (const auto& [name, item] : state.object)
        Put(result, name.c_str(), item);
    }
    Verify();
    return result;
  }

  Json Renew(Json& value) {
    const auto boot = SystemId("boot_id");
    const auto phase = Text(value, "phase");
    Check(phase == "ready" || phase == "renewing", "installation cannot renew");
    const auto prior = Member(value, "record");
    if (phase == "ready" && Text(prior, "boot_id") == boot) {
      // A disappeared hierarchy on the same boot is an error.
      KernelStatus(prior);
      Publish(value);
      return Public(value);
    }
    Preflight(value, path_);
    const bool checkpoint = phase == "ready" || Text(Member(value, "renewal"),
                                                     "target_boot") != boot;
    Check(Integer(value, "revision") <= uint64_t(INT64_MAX) - 1 - checkpoint,
          kInvalid);
    if (checkpoint) {
      Check(Text(prior, "boot_id") != boot && !Present(value),
            "renewal needs a new boot and absent old domain");
      Put(value, "renewal",
          Object({{"target_boot", String(boot)},
                  {"source_sha256", String(Digest(Canonical(prior)))}}));
      Advance(value, "renewing");
      Commit(value);
    }
    // Republish revocation after an interruption before recreating anything.
    Publish(value);
    auto record = Create(value);
    Check(Text(record, "boot_id") == boot, kIdentity);
    Put(value, "previous_record", prior);
    Put(value, "record", std::move(record));
    std::erase_if(value.object,
                  [](const auto& e) { return e.first == "renewal"; });
    Advance(value, "ready");
    Commit(value);
    return Public(value);
  }

  Json Revoke(Json& value) {
    auto phase = Text(value, "phase");
    Check(phase != "prepared" && phase != "renewing",
          "finish installation first");
    // Include the removed receipt even when resuming after a partial erase.
    uint64_t steps = 0;
    if (phase == "ready") steps = 3;
    if (phase == "revoking") steps = 2;
    if (phase == "empty") steps = 1;
    Check(Integer(value, "revision") <= INT64_MAX - steps, kInvalid);
    if (phase == "ready") {
      Advance(value, "revoking");
      Commit(value);
    }
    if (Text(value, "phase") == "revoking") {
      Publish(value);
      const auto& record = Member(value, "record");
      if (Text(record, "boot_id") == SystemId("boot_id")) {
        const auto proof = KernelStatus(record);
        Check(proof.GetBool("outer_empty") && proof.GetBool("service_empty"),
              "admission revoked, waiting for empty domains");
      } else {
        Check(!Present(value), kIdentity);
      }
      Advance(value, "empty");
      Commit(value);
    }
    if (Text(value, "phase") == "empty") {
      Publish(value);
      RemoveEmpty(value);
      Advance(value, "removed");
      Commit(value);
    }
    Publish(value);
    auto result = Public(value);
    Put(result, "removed", Boolean(true));
    Put(result, "history_retained", Boolean(true));
    return result;
  }

  std::string path_, service_;
  OwnedFd root_, admin_, lock_;
};

Json Dispatch(int argc, char** argv) {
  Check(argc >= 6 && (argc % 2) == 0, "expected operation and option pairs");
  const std::string op = argv[1];
  Check(op == "init" || op == "init-resume" || op == "renew" ||
            op == "status" || op == "remove",
        "unknown resource operation");
  Options args;
  for (int i = 2; i < argc; i += 2)
    Check(*argv[i + 1] && args.emplace(argv[i], argv[i + 1]).second,
          "empty or duplicate resource option");
  auto get = [&](const char* key) -> const std::string& {
    Check(args.contains(key), "required resource option missing");
    return args.at(key);
  };
  const auto& service = get("--service-id");
  const auto& directory = get("--directory");
  Check(AccessUuid(service) && args.size() == (op == "init" ? 7u : 2u),
        "invalid resource service or options");
  Json initial;
  if (op == "init") {
    const auto uid = Number(get("--runtime-uid"), UINT32_MAX - 1);
    const auto gid = Number(get("--runtime-gid"), UINT32_MAX - 1);
    const auto policy = Policy(Number(get("--memory-high-mib"), 131072),
                               Number(get("--memory-max-mib"), 131072),
                               Number(get("--tasks-max"), 4096));
    initial = Object({{"format", String(kFormat)},
                      {"service_id", String(service)},
                      {"domain_id", String(SystemId("uuid"))},
                      {"runtime_uid", Unsigned(uid)},
                      {"runtime_gid", Unsigned(gid)},
                      {"policy", policy},
                      {"phase", String("prepared")},
                      {"record", Json{}},
                      {"revision", Unsigned(0)}});
    ValidateAuthority(initial, directory, service);
  }
  return Installation(directory, service, op == "init").Execute(op, initial);
}
}  // namespace
}  // namespace q4t::service::native::resources::admin

int main(int argc, char** argv) {
  using namespace q4t::service::native;
  if (argc == 2 && std::string_view(argv[1]) == "--help") {
    std::puts(
        "q4t-resource-control init --directory DIR --service-id UUID "
        "--runtime-uid UID --runtime-gid GID --memory-high-mib MIB "
        "--memory-max-mib MIB --tasks-max COUNT\n"
        "q4t-resource-control init-resume|status|renew|remove "
        "--directory DIR --service-id UUID");
    return 0;
  }
  try {
    // The public directory is 0755 from creation. Private objects use
    // explicit 0700 and 0600 modes even before their first write.
    umask(0022);
    uid_t real, effective, saved;
    Check(getresuid(&real, &effective, &saved) == 0 && !real && !effective &&
              !saved,
          "explicit administrative identity required");
    const auto reply = resources::admin::Dispatch(argc, argv);
    std::puts(profiles::Canonical(reply).c_str());
    return 0;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "Resource operation failed. %s\n", e.what());
    return 1;
  }
}
