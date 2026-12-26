#include "native_resource.h"
#include "native_resource_join.h"

#include <fcntl.h>
#include <linux/magic.h>
#include <sys/prctl.h>
#include <sys/statfs.h>
#include <unistd.h>

#include <cerrno>
#include <charconv>
#include <filesystem>
#include <memory>

#include "native_access.h"
#include "q4t/runtime/system_memory.h"

namespace q4t::service::native::resources {
namespace {
using profiles::Canonical;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kBinding = "invalid resource binding";
constexpr auto kKernel = "resource kernel domain changed";
constexpr auto kPublication = "resource publication unavailable or changed";
constexpr auto kMember = "service resource membership required";
constexpr auto kCounter = "invalid resource counter";
constexpr auto kRead = O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK;
constexpr uint64_t kMiB = 1 << 20;
constexpr size_t kLimit = 16384;
constexpr const char* kRoles[] = {"outer", "service"};

uint64_t Decimal(std::string_view raw) {
  uint64_t value = 0;
  const auto end = raw.data() + raw.size();
  const auto result = std::from_chars(raw.data(), end, value);
  Check(raw.size() <= 20 && result.ec == std::errc{} && result.ptr == end &&
            value <= INT64_MAX,
        kCounter);
  return value;
}

bool Flag(const Json& value, const char* key) {
  const auto& item = Member(value, key);
  Check(item.IsBool(), kBinding);
  return item.boolean;
}

void Path(const std::string& name) {
  const std::filesystem::path path(name);
  Json parsed;
  Check(name.size() <= 4096 && w::Parse(Encode(String(name)), &parsed).ok() &&
            parsed.IsString() && parsed.str == name && path.is_absolute() &&
            path.lexically_normal().string() == name &&
            !path.filename().empty(),
        kBinding);
}

struct Identity {
  uint64_t device, inode;
  bool operator==(const Identity&) const = default;
};

Identity Node(const Json& value) {
  Check(value.IsArray() && value.array.size() == 2 &&
            value.array[0].IsNumber() && value.array[1].IsNumber(),
        kBinding);
  Identity node{Decimal(value.array[0].str), Decimal(value.array[1].str)};
  Check(node.device && node.inode, kBinding);
  return node;
}
Identity Node(const struct stat& info) { return {info.st_dev, info.st_ino}; }

void CheckPolicy(const Json& policy) {
  Check(w::HasKeys(policy, {"outer", "service", "swap_max_bytes", "oom_group",
                            "physical_ram_limit"}) &&
            !Integer(policy, "swap_max_bytes") && Flag(policy, "oom_group") &&
            !Flag(policy, "physical_ram_limit"),
        kBinding);
  for (auto role : kRoles) {
    const auto& limits = Member(policy, role);
    Check(w::HasKeys(limits,
                     {"memory_high_bytes", "memory_max_bytes", "pids_max"}),
          kBinding);
    const auto high = Integer(limits, "memory_high_bytes");
    const auto max = Integer(limits, "memory_max_bytes");
    const auto pids = Integer(limits, "pids_max");
    if (std::string_view(role) == "outer")
      Check(high == 384 * kMiB && max == 512 * kMiB && pids == 64, kBinding);
    else
      Check(high >= 32 * kMiB && high <= max && max <= 128 * 1024 * kMiB &&
                !(high % kMiB) && !(max % kMiB) && pids >= 8 && pids <= 4096,
            kBinding);
  }
}

struct stat Info(int fd) {
  struct stat info {};
  Check(fd >= 0 && fstat(fd, &info) == 0, kKernel);
  return info;
}

void Filesystem(int fd, long magic) {
  struct statfs info {};
  Check(fstatfs(fd, &info) == 0 && info.f_type == magic, kKernel);
}

OwnedFd SecureDirectory(const std::string& name) {
  Path(name);
  // An administrator can grant traversal without directory listing.
  constexpr int flags = O_PATH | O_NOFOLLOW | O_CLOEXEC | O_DIRECTORY;
  OwnedFd fd(open("/", flags));
  auto verify = [&] {
    const auto info = Info(fd.Get());
    Check(info.st_uid == 0 && !(info.st_mode & 0022), kKernel);
  };
  verify();
  for (auto& part : std::filesystem::path(name).relative_path()) {
    fd.Reset(openat(fd.Get(), part.c_str(), flags));
    verify();
  }
  return fd;
}

std::string Read(int fd, size_t limit) {
  std::string bytes(limit + 1, '\0');
  size_t pos = 0;
  while (pos < bytes.size()) {
    const ssize_t n = read(fd, bytes.data() + pos, bytes.size() - pos);
    if (n < 0 && errno == EINTR) continue;
    Check(n >= 0, kKernel);
    if (!n) break;
    pos += n;
  }
  Check(pos <= limit, kKernel);
  bytes.resize(pos);
  return bytes;
}

std::string Read(int parent, const char* name) {
  OwnedFd fd(openat(parent, name, kRead));
  Check(S_ISREG(Info(fd.Get()).st_mode), kKernel);
  Filesystem(fd.Get(), CGROUP2_SUPER_MAGIC);
  auto bytes = Read(fd.Get(), kLimit);
  Check(!bytes.empty() && bytes.back() == '\n', kCounter);
  return bytes;
}

void SamePath(int fd, const std::string& path) {
  auto current = SecureDirectory(path);
  Check(Node(Info(fd)) == Node(Info(current.Get())), kKernel);
}

class Publication {
 public:
  explicit Publication(const std::string& directory)
      : directory_(directory),
        root_(SecureDirectory(directory)),
        file_(openat(root_.Get(), "resource.json", kRead)),
        info_(Info(file_.Get())) {
    Check(S_ISREG(info_.st_mode) && !info_.st_uid && info_.st_nlink == 1 &&
              (info_.st_mode & 07777) == 0644 && info_.st_size > 0 &&
              info_.st_size <= 65536,
          kPublication);
    const auto raw = Read(file_.Get(), 65536);
    Json publication;
    Check(
        raw.size() == size_t(info_.st_size) && w::Parse(raw, &publication).ok(),
        kPublication);
    binding = Object({{"directory", String(directory)},
                      {"publication", std::move(publication)}});
    Verify();
  }
  void Verify() const {
    SamePath(root_.Get(), directory_);
    struct stat current {};
    Check(fstatat(root_.Get(), "resource.json", &current,
                  AT_SYMLINK_NOFOLLOW) == 0 &&
              profiles::SameFile(info_, current) &&
              profiles::SameFile(info_, Info(file_.Get())),
          kPublication);
  }
  Json binding;

 private:
  std::string directory_;
  OwnedFd root_, file_;
  struct stat info_;
};

void Permission(int fd, const char* name, uint64_t owner) {
  struct stat info {};
  Check(fstatat(fd, name, &info, AT_SYMLINK_NOFOLLOW) == 0 &&
            S_ISREG(info.st_mode) && info.st_uid == owner &&
            (owner ? (info.st_mode & 07777) == 0600 : !(info.st_mode & 0022)),
        kKernel);
}

void VerifyDirectory(int fd, const std::string& path, Identity expected,
                     uint64_t uid, bool outer, bool service) {
  Filesystem(fd, CGROUP2_SUPER_MAGIC);
  SamePath(fd, path);
  Check(Node(Info(fd)) == expected && Read(fd, "cgroup.type") == "domain\n",
        kKernel);
  Permission(fd, "cgroup.procs", outer ? 0 : uid);
  Permission(fd, "cgroup.kill", service ? uid : 0);
  for (auto name : {"cgroup.threads", "cgroup.type", "cgroup.subtree_control",
                    "cgroup.max.depth", "cgroup.max.descendants"})
    Permission(fd, name, 0);
}

void VerifyLimits(int fd, const Json& limits) {
  auto limit = [fd](const char* key, uint64_t value) {
    Permission(fd, key, 0);
    Check(Read(fd, key) == std::to_string(value) + "\n", kKernel);
  };
  limit("memory.high", Integer(limits, "memory_high_bytes"));
  limit("memory.max", Integer(limits, "memory_max_bytes"));
  limit("pids.max", Integer(limits, "pids_max"));
  limit("memory.swap.max", 0);
  limit("memory.oom.group", 1);
}

class Scope {
 public:
  explicit Scope(const Json& record)
      : record_(record),
        path_(Text(record, "root")),
        root_(SecureDirectory(path_)),
        outer_(SecureDirectory(path_ + "/outer")),
        service_(SecureDirectory(path_ + "/service")) {}
  void CheckDomain(bool member) const {
    const auto uid = Integer(record_, "runtime_uid");
    Check(SystemId("boot_id") == Text(record_, "boot_id"), kKernel);
    const auto& spaces = Member(record_, "namespaces");
    for (auto name : {"user", "cgroup"}) {
      const auto path = std::string("/proc/self/ns/") + name;
      struct stat info {};
      Check(stat(path.c_str(), &info) == 0 &&
                Node(info) == Node(Member(spaces, name)),
            kKernel);
    }
    const int root = root_.Get();
    VerifyDirectory(root, path_, Node(Member(record_, "root_identity")), uid,
                    false, false);
    const auto controllers = Read(root, "cgroup.subtree_control");
    Check((controllers == "memory pids\n" || controllers == "pids memory\n") &&
              Read(root, "cgroup.max.depth") == "1\n" &&
              Read(root, "cgroup.max.descendants") == "2\n",
          kKernel);
    for (auto role : kRoles) {
      const bool service = std::string_view(role) == "service";
      const int fd = service ? service_.Get() : outer_.Get();
      const auto id = Node(Member(Member(record_, "children"), role));
      VerifyDirectory(fd, path_ + "/" + role, id, uid, !service, service);
      VerifyLimits(fd, Member(Member(record_, "policy"), role));
    }
    if (member) CheckLeaf("service");
  }
  void CheckLeaf(const char* leaf) const {
    OwnedFd fd(open("/proc/self/cgroup", kRead));
    Filesystem(fd.Get(), PROC_SUPER_MAGIC);
    Check(Read(fd.Get(), kLimit) == "0::/q4t-resource-" +
                                        Text(record_, "domain_id") + "/" +
                                        leaf + "\n",
          kMember);
  }
  void Join() const {
    CheckDomain(false);
    CheckLeaf("outer");
    constexpr auto file = "cgroup.procs";
    OwnedFd fd(openat(service_.Get(), file, O_WRONLY | O_NOFOLLOW | O_CLOEXEC));
    Filesystem(fd.Get(), CGROUP2_SUPER_MAGIC);
    const auto held = Info(fd.Get());
    struct stat named {};
    Check(fd.Get() >= 3 && S_ISREG(held.st_mode) && held.st_uid == geteuid() &&
              (held.st_mode & 07777) == 0600 &&
              !fstatat(service_.Get(), file, &named, AT_SYMLINK_NOFOLLOW) &&
              held.st_dev == named.st_dev && held.st_ino == named.st_ino,
          kMember);
    Check(write(fd.Get(), "0\n", 2) == 2, "cannot enter resource group");
    CheckDomain(true);
  }
  bool Empty(bool service) const {
    const int fd = service ? service_.Get() : outer_.Get();
    const auto value =
        Integer(Counters(Read(fd, "cgroup.events")), "populated");
    Check(value <= 1, kCounter);
    return value == 0;
  }
  Json Sample(const profiles::Domain& domain) const {
    // Date the sample before touching counters. Delay cannot make an old
    // sample appear new or give it credit past a receipt it predates.
    const auto start = Now();
    const int fd = service_.Get();
    auto usage = Object({});
    for (auto key : {"memory.current", "memory.peak", "memory.swap.current",
                     "pids.current"}) {
      auto value = Read(fd, key);
      value.pop_back();
      usage.object.emplace_back(key, Unsigned(Decimal(value)));
    }
    const auto events = Counters(Read(fd, "memory.events"));
    const auto pids = Counters(Read(fd, "pids.events"));
    for (auto key : {"high", "max", "oom", "oom_kill"}) Integer(events, key);
    Integer(pids, "max");
    const auto physical = runtime::ReadSystemMemory();
    Check(physical.valid, "host memory unavailable");
    return Object(
        {{"format", String("q4t-native-resource-memory-v1")},
         {"binding_sha256", String(domain.binding_sha256)},
         {"sampled_monotonic_ns", Unsigned(start)},
         {"memcg", std::move(usage)},
         {"memory_events", events},
         {"pids_events", pids},
         {"physical_ram_limit", Boolean(false)},
         {"physical",
          Object({{"total_bytes", Unsigned(physical.total_bytes)},
                  {"available_bytes", Unsigned(physical.available_bytes)}})},
         {"high_bytes", Unsigned(domain.high_bytes)},
         {"max_bytes", Unsigned(domain.max_bytes)}});
  }

 private:
  const Json& record_;
  std::string path_;
  OwnedFd root_, outer_, service_;
};
void RuntimeIdentity(const Json& value, const std::string& service_id) {
  uid_t real, saved, effective;
  gid_t group, saved_group, effective_group;
  Check(Text(value, "service_id") == service_id &&
            getresuid(&real, &effective, &saved) == 0 && real == effective &&
            real == saved &&
            getresgid(&group, &effective_group, &saved_group) == 0 &&
            group == effective_group && group == saved_group &&
            real == Integer(value, "runtime_uid") &&
            group == Integer(value, "runtime_gid"),
        kBinding);
}

Json RuntimeBinding(const std::string& directory, const std::string& service,
                    const std::string& expected, bool member) {
  Publication publication(directory);
  const auto domain = Validate(publication.binding);
  const auto& value = Member(publication.binding, "publication");
  RuntimeIdentity(value, service);
  Check(domain.binding_sha256 == expected, kBinding);
  Scope scope(Member(value, "record"));
  scope.CheckDomain(member);
  publication.Verify();
  return std::move(publication.binding);
}
}  // namespace

profiles::Domain Validate(const Json& binding) {
  Check(w::HasKeys(binding, {"directory", "publication"}), kBinding);
  Path(Text(binding, "directory"));
  const auto& value = Member(binding, "publication");
  Check(w::HasKeys(value, {"format", "service_id", "domain_id", "runtime_uid",
                           "runtime_gid", "revision", "phase", "record",
                           "admission_enabled", "model_actions",
                           "device_authorized"}) &&
            Text(value, "format") == "q4t-resource-installation-v2" &&
            Text(value, "phase") == "ready" &&
            Flag(value, "admission_enabled") && !Flag(value, "model_actions") &&
            !Flag(value, "device_authorized"),
        kBinding);
  Integer(value, "revision");
  const auto uid = Integer(value, "runtime_uid");
  const auto gid = Integer(value, "runtime_gid");
  const auto& record = Member(value, "record");
  Check(w::HasKeys(record, {"format", "service_id", "domain_id", "runtime_uid",
                            "boot_id", "root", "root_identity", "children",
                            "namespaces", "policy"}) &&
            Text(record, "format") == "q4t-resource-kernel-v2" && uid && gid &&
            uid < UINT32_MAX && gid < UINT32_MAX &&
            Integer(record, "runtime_uid") == uid &&
            AccessUuid(Text(record, "boot_id")) &&
            Text(record, "root") ==
                "/sys/fs/cgroup/q4t-resource-" + Text(value, "domain_id"),
        kBinding);
  for (auto key : {"domain_id", "service_id"})
    Check(AccessUuid(Text(value, key)) && Text(value, key) == Text(record, key),
          kBinding);
  Node(Member(record, "root_identity"));
  const auto& children = Member(record, "children");
  const auto& spaces = Member(record, "namespaces");
  Check(w::HasKeys(children, {"outer", "service"}) &&
            w::HasKeys(spaces, {"user", "cgroup"}),
        kBinding);
  for (auto role : kRoles) Node(Member(children, role));
  for (auto name : {"user", "cgroup"}) Node(Member(spaces, name));
  const auto& policy = Member(record, "policy");
  CheckPolicy(policy);
  const auto& limits = Member(policy, "service");
  const auto bytes = Canonical(binding);
  Check(bytes.size() <= 8192, kBinding);
  return {Digest(bytes), Integer(limits, "memory_high_bytes"),
          Integer(limits, "memory_max_bytes"), Integer(limits, "pids_max")};
}

Json Counters(std::string_view bytes) {
  Check(bytes.size() <= kLimit && !bytes.empty() && bytes.back() == '\n',
        kCounter);
  auto result = Object({});
  while (!bytes.empty()) {
    const auto end = bytes.find('\n');
    const auto line = bytes.substr(0, end);
    const auto sep = line.find(' ');
    Check(sep > 0 && sep <= 64 && result.object.size() < 32, kCounter);
    const std::string name(line.substr(0, sep));
    Check(!result.Has(name) &&
              name.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNO"
                                     "PQRSTUVWXYZ0123456789_.-") ==
                  std::string::npos,
          kCounter);
    result.object.emplace_back(name, Unsigned(Decimal(line.substr(sep + 1))));
    bytes.remove_prefix(end + 1);
  }
  return result;
}

Json KernelStatus(const Json& record) {
  Scope scope(record);
  scope.CheckDomain(false);
  auto result = Object({{"outer_empty", Boolean(scope.Empty(false))},
                        {"service_empty", Boolean(scope.Empty(true))}});
  scope.CheckDomain(false);
  return result;
}

void JoinService(const Json& record) {
  uid_t real, effective, saved;
  Check(!getresuid(&real, &effective, &saved) && real && real == effective &&
            real == saved && real == Integer(record, "runtime_uid") &&
            prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) == 1,
        kMember);
  Scope(record).Join();
}

void Outer(const Json& binding, const std::string& service, bool admission) {
  Validate(binding);
  const auto& value = Member(binding, "publication");
  RuntimeIdentity(value, service);
  Check(prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) == 1, kMember);
  Scope scope(Member(value, "record"));
  scope.CheckDomain(false);
  scope.CheckLeaf("outer");
  Check(scope.Empty(true), "service domain still populated");
  if (admission) MatchPublic(binding);
}

void Service(const Json& binding, const std::string& service) {
  Validate(binding);
  const auto& value = Member(binding, "publication");
  RuntimeIdentity(value, service);
  Check(prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) == 1, kMember);
  Scope(Member(value, "record")).CheckDomain(true);
  MatchPublic(binding);
}

void MatchPublic(const Json& binding) {
  Validate(binding);
  Publication publication(Text(binding, "directory"));
  Check(Canonical(binding) == Canonical(publication.binding), kPublication);
  publication.Verify();
}

std::function<bool()> PinAdmission(const Json& binding) {
  Validate(binding);
  try {
    auto held = std::make_shared<Publication>(Text(binding, "directory"));
    Check(Canonical(held->binding) == Canonical(binding), kPublication);
    return [held = std::move(held)]() noexcept {
      try {
        // Recheck path and metadata only. No sampling or parsing on the
        // launch barrier, and no file access on a healthy serving tick.
        held->Verify();
        return true;
      } catch (...) {
        return false;
      }
    };
  } catch (const std::exception&) {
    return [] { return false; };
  }
}

Json Bind(const std::string& directory, const std::string& service,
          const std::string& expected) {
  Check(AccessHash(expected), kBinding);
  return RuntimeBinding(directory, service, expected, false);
}

void Successor(const Json& previous, const Json& current,
               const std::string& actual_boot) {
  Validate(previous);
  Validate(current);
  const auto& old = Member(previous, "publication");
  const auto& next = Member(current, "publication");
  const auto& before = Member(old, "record");
  const auto& after = Member(next, "record");
  Check(Text(previous, "directory") == Text(current, "directory") &&
            Text(before, "boot_id") != actual_boot &&
            Text(after, "boot_id") == actual_boot &&
            Integer(next, "revision") > Integer(old, "revision") &&
            Canonical(Member(before, "policy")) ==
                Canonical(Member(after, "policy")),
        kBinding);
  for (auto key : {"service_id", "domain_id", "runtime_uid", "runtime_gid"})
    Check(Canonical(Member(old, key)) == Canonical(Member(next, key)),
          kBinding);
}

std::string Admission(const Settings& settings, const std::string& expected) {
  const auto& saved = settings.resource;
  if (saved.IsNull()) {
    Check(expected.empty(), kBinding);
    return {};
  }
  Check(AccessHash(expected) && prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) == 1,
        kMember);
  auto current =
      RuntimeBinding(Text(saved, "directory"), settings.id, expected, true);
  if (Canonical(current) != Canonical(saved))
    Successor(saved, current, SystemId("boot_id"));
  return Validate(current).binding_sha256;
}

Json Inspect(const std::string& directory, const std::string& service_id,
             const std::string& expected_sha256) {
  const bool sample = !expected_sha256.empty();
  Check(AccessUuid(service_id) && (!sample || AccessHash(expected_sha256)),
        kBinding);
  Publication publication(directory);
  const auto domain = Validate(publication.binding);
  const auto& value = Member(publication.binding, "publication");
  RuntimeIdentity(value, service_id);
  Check(!sample || domain.binding_sha256 == expected_sha256, kBinding);
  Scope scope(Member(value, "record"));
  scope.CheckDomain(sample);
  auto result =
      sample ? scope.Sample(domain)
             : Object({{"format", String("q4t-resource-verification-v1")},
                       {"binding_sha256", String(domain.binding_sha256)},
                       {"revision", Member(value, "revision")},
                       {"kernel_verified", Boolean(true)},
                       {"outer_empty", Boolean(scope.Empty(false))},
                       {"service_empty", Boolean(scope.Empty(true))},
                       {"physical_ram_limit", Boolean(false)},
                       {"high_bytes", Unsigned(domain.high_bytes)},
                       {"max_bytes", Unsigned(domain.max_bytes)},
                       {"pids_max", Unsigned(domain.max_tasks)},
                       {"model_actions", Boolean(false)},
                       {"device_authorized", Boolean(false)}});
  scope.CheckDomain(sample);
  publication.Verify();
  if (sample)
    Check(Now() - Integer(result, "sampled_monotonic_ns") <= 2'000'000'000,
          "resource observation expired");
  return result;
}
}  // namespace q4t::service::native::resources
