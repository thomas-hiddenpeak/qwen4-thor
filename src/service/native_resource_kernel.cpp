// Administrative cgroup v2 operations for one privately recorded installation.
#include "native_resource_admin.h"

#include <dirent.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <sys/statfs.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <filesystem>
#include <sstream>

#include "native_access.h"

namespace q4t::service::native::resources::admin {
namespace {
using profiles::Canonical;
using profiles::Member;
using w::Object;
using w::String;
using w::Unsigned;
constexpr int kRead = O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW;
constexpr auto kUnsafe = "resource path or identity changed";
constexpr auto kConflict = "conflicting resource hierarchy";
constexpr auto kBusy = "resource domain has active tasks";
constexpr auto kBase = "/sys/fs/cgroup";

std::string Name(const Json& value) {
  const auto domain = Text(value, "domain_id");
  Check(AccessUuid(domain), kUnsafe);
  return "q4t-resource-" + domain;
}

Json KernelRecord(const Json& authority, const Json& boot, const Json& root,
                  const Json& children, const Json& spaces) {
  return Object({{"format", String("q4t-resource-kernel-v2")},
                 {"service_id", Member(authority, "service_id")},
                 {"domain_id", Member(authority, "domain_id")},
                 {"runtime_uid", Member(authority, "runtime_uid")},
                 {"boot_id", boot},
                 {"root", String(std::string(kBase) + "/" + Name(authority))},
                 {"root_identity", root},
                 {"children", children},
                 {"namespaces", spaces},
                 {"policy", Member(authority, "policy")}});
}

Json Namespaces(const std::string& pid) {
  auto result = Object({});
  for (auto name : {"user", "cgroup"}) {
    const auto path = "/proc/" + pid + "/ns/" + name;
    struct stat st {};
    Check(stat(path.c_str(), &st) == 0, kUnsafe);
    result.object.emplace_back(name, Identity(st));
  }
  return result;
}

void Filesystem(int fd) {
  struct statfs st {};
  Check(fstatfs(fd, &st) == 0 && st.f_type == CGROUP2_SUPER_MAGIC, kUnsafe);
}

std::string Read(int fd, const char* name) {
  OwnedFd input(openat(fd, name, kRead));
  Filesystem(input.Get());
  std::array<char, 16385> bytes;
  const auto n = read(input.Get(), bytes.data(), bytes.size());
  // A fresh cgroup has no enabled subtree controllers and reads zero bytes.
  if (!n && std::string_view(name) == "cgroup.subtree_control") return {};
  Check(n > 0 && size_t(n) < bytes.size() && bytes[n - 1] == '\n', kConflict);
  return std::string(bytes.data(), n);
}

void Write(int fd, const char* name, const std::string& value) {
  OwnedFd file(openat(fd, name, O_WRONLY | O_NOFOLLOW | O_CLOEXEC));
  Filesystem(file.Get());
  const auto info = Stat(file.Get());
  Check(info.st_uid == 0 && !(info.st_mode & 0022) && S_ISREG(info.st_mode),
        kUnsafe);
  const auto bytes = value + "\n";
  Check(write(file.Get(), bytes.data(), bytes.size()) == ssize_t(bytes.size()),
        "resource controller write failed");
}

OwnedFd Base() {
  auto base = Secure(kBase);
  Filesystem(base.Get());
  Check(Stat(base.Get()).st_ino == 1 &&
            Canonical(Namespaces("self")) == Canonical(Namespaces("1")),
        "complete host resource namespace required");
  return base;
}

void Empty(int fd) {
  Check(!Integer(Counters(Read(fd, "cgroup.events")), "populated"), kBusy);
}

OwnedFd Directory(int parent, const std::string& name) {
  OwnedFd result(openat(parent, name.c_str(), kRead | O_DIRECTORY));
  const auto st = Stat(result.Get());
  Filesystem(result.Get());
  Check(!st.st_uid && !(st.st_mode & 0022), kUnsafe);
  return result;
}

OwnedFd Unpublished(int parent, const std::string& name) {
  Check(mkdirat(parent, name.c_str(), 0755) == 0 || errno == EEXIST, kConflict);
  auto dir = Directory(parent, name);
  const auto mode = Stat(dir.Get()).st_mode & 07777;
  Check(mode == 0700 || mode == 0755, kConflict);
  Empty(dir.Get());
  Check(fchmod(dir.Get(), 0755) == 0, kUnsafe);
  return dir;
}

void Limit(int fd, const char* key, uint64_t value,
           const char* initial = "max\n") {
  const auto before = Read(fd, key);
  const auto expected = std::to_string(value);
  Check(before == initial || before == expected + "\n", kConflict);
  Write(fd, key, expected);
  Check(Read(fd, key) == expected + "\n", kConflict);
}

void Delegate(int parent, const char* name, uid_t uid) {
  struct stat st {};
  Check(fstatat(parent, name, &st, AT_SYMLINK_NOFOLLOW) == 0 &&
            S_ISREG(st.st_mode) && !(st.st_mode & 0022) &&
            (!st.st_uid || st.st_uid == uid),
        kUnsafe);
  Check(fchownat(parent, name, uid, 0, AT_SYMLINK_NOFOLLOW) == 0 &&
            fchmodat(parent, name, 0600, 0) == 0,
        kUnsafe);
}

void VerifyNode(int fd, const Json& identity) {
  Check(Canonical(Identity(Stat(fd))) == Canonical(identity), kUnsafe);
}
void Remove(int parent, const std::string& name, const Json& identity) {
  auto dir = Directory(parent, name);
  VerifyNode(dir.Get(), identity);
  Empty(dir.Get());
  Check(unlinkat(parent, name.c_str(), AT_REMOVEDIR) == 0,
        "resource removal incomplete");
}

void Membership(const Json& record, const char* role) {
  OwnedFd self(open("/proc/self/cgroup", kRead));
  struct statfs fs {};
  Check(fstatfs(self.Get(), &fs) == 0 && fs.f_type == PROC_SUPER_MAGIC,
        kUnsafe);
  const auto expected = "0::/" + Name(record) + "/" + role + "\n";
  std::array<char, 256> buf;
  const auto n = read(self.Get(), buf.data(), buf.size());
  Check(n > 0 && std::string_view(buf.data(), n) == expected, kUnsafe);
}

void Join(const Json& record, const char* role, uid_t owner) {
  KernelStatus(record);
  auto base = owner ? Secure(kBase) : Base();
  Filesystem(base.Get());
  auto root = Directory(base.Get(), Name(record));
  VerifyNode(root.Get(), Member(record, "root_identity"));
  auto leaf = Directory(root.Get(), role);
  VerifyNode(leaf.Get(), Member(Member(record, "children"), role));
  constexpr auto file = "cgroup.procs";
  OwnedFd fd(openat(leaf.Get(), file, O_WRONLY | O_NOFOLLOW | O_CLOEXEC));
  Filesystem(fd.Get());
  const auto held = Stat(fd.Get());
  struct stat named {};
  Check(fd.Get() >= 3 && S_ISREG(held.st_mode) && held.st_uid == owner &&
            !(held.st_mode & 0022) &&
            fstatat(leaf.Get(), file, &named, AT_SYMLINK_NOFOLLOW) == 0 &&
            held.st_dev == named.st_dev && held.st_ino == named.st_ino,
        kUnsafe);
  Check(write(fd.Get(), "0\n", 2) == 2, "cannot enter resource group");
  Membership(record, role);
  KernelStatus(record);
}
}  // namespace

void JoinOuter(const Json& record) {
  Check(geteuid() == 0, kUnsafe);
  Join(record, "outer", 0);
}

void JoinService(const Json& record) {
  uid_t real, effective, saved;
  Check(getresuid(&real, &effective, &saved) == 0 && real &&
            real == effective && real == saved &&
            real == Integer(record, "runtime_uid"),
        kUnsafe);
  Membership(record, "outer");
  Join(record, "service", real);
}

struct stat Stat(int fd) {
  struct stat info {};
  Check(fd >= 0 && fstat(fd, &info) == 0, kUnsafe);
  return info;
}
Json Identity(const struct stat& info) {
  Json pair;
  pair.type = Json::Type::kArray;
  pair.array = {Unsigned(info.st_dev), Unsigned(info.st_ino)};
  return pair;
}
bool Exists(int parent, const std::string& name) {
  struct stat st {};
  if (fstatat(parent, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) == 0) return true;
  Check(errno == ENOENT, kUnsafe);
  return false;
}

OwnedFd Secure(const std::string& absolute) {
  const std::filesystem::path path(absolute);
  Check(path.is_absolute() && path.lexically_normal().string() == absolute &&
            absolute.size() <= 4096,
        kUnsafe);
  OwnedFd dir(open("/", kRead | O_DIRECTORY));
  auto verify = [&] {
    const auto st = Stat(dir.Get());
    Check(!st.st_uid && !(st.st_mode & 0022), kUnsafe);
  };
  verify();
  for (const auto& part : path.relative_path()) {
    dir.Reset(openat(dir.Get(), part.c_str(), kRead | O_DIRECTORY));
    verify();
  }
  return dir;
}

void ExactContents(int fd, std::initializer_list<std::string_view> allowed,
                   bool directories_only) {
  OwnedFd copy(openat(fd, ".", kRead | O_DIRECTORY));
  DIR* entries = fdopendir(copy.Get());
  Check(entries, kUnsafe);
  copy.Release();
  bool valid = true;
  for (;;) {
    errno = 0;
    const auto* item = readdir(entries);
    if (!item) {
      valid = !errno;
      break;
    }
    const std::string_view name = item->d_name;
    if (name == "." || name == "..") continue;
    if (directories_only && item->d_type == DT_REG) continue;
    if (std::find(allowed.begin(), allowed.end(), name) == allowed.end()) {
      valid = false;
      break;
    }
  }
  Check(closedir(entries) == 0 && valid, kConflict);
}

bool Present(const Json& authority) {
  auto base = Base();
  return Exists(base.Get(), Name(authority));
}

Json LargestRecord(const Json& authority) {
  // Used only for sizing. Every accepted identity has at most 19 digits.
  Json pair;
  pair.type = Json::Type::kArray;
  pair.array = {Unsigned(INT64_MAX), Unsigned(INT64_MAX)};
  return KernelRecord(authority, Member(authority, "domain_id"), pair,
                      Object({{"outer", pair}, {"service", pair}}),
                      Object({{"user", pair}, {"cgroup", pair}}));
}

Json Create(const Json& authority) {
  auto base = Base();
  // The host administrator must already have enabled these controllers.
  bool memory = false, pids = false;
  std::istringstream stream(Read(base.Get(), "cgroup.subtree_control"));
  for (std::string item; stream >> item;) {
    memory |= item == "memory";
    pids |= item == "pids";
  }
  Check(memory && pids, "host memory and pids controllers required");
  const auto name = Name(authority);
  const auto uid = Integer(authority, "runtime_uid");
  Check(uid && uid < UINT32_MAX, kUnsafe);
  auto root = Unpublished(base.Get(), name);
  const int fd = root.Get();
  ExactContents(fd, {"outer", "service"}, true);
  Limit(fd, "cgroup.max.depth", 1);
  Limit(fd, "cgroup.max.descendants", 2);
  std::istringstream enabled(Read(fd, "cgroup.subtree_control"));
  for (std::string item; enabled >> item;)
    Check(item == "memory" || item == "pids", kConflict);
  Write(fd, "cgroup.subtree_control", "+memory +pids");
  Delegate(fd, "cgroup.procs", uid);
  auto children = Object({});
  const auto& policy = Member(authority, "policy");
  for (auto role : {"outer", "service"}) {
    auto child = Unpublished(fd, role);
    const auto& spec = Member(policy, role);
    const int leaf = child.Get();
    Limit(leaf, "memory.high", Integer(spec, "memory_high_bytes"));
    Limit(leaf, "memory.max", Integer(spec, "memory_max_bytes"));
    Limit(leaf, "pids.max", Integer(spec, "pids_max"));
    Limit(leaf, "memory.swap.max", 0);
    Limit(leaf, "memory.oom.group", 1, "0\n");
    children.object.emplace_back(role, Identity(Stat(leaf)));
    if (std::string_view(role) == "service") {
      Delegate(leaf, "cgroup.procs", uid);
      Delegate(leaf, "cgroup.kill", uid);
    }
  }
  auto record = KernelRecord(authority, String(SystemId("boot_id")),
                             Identity(Stat(fd)), children, Namespaces("self"));
  const auto proof = KernelStatus(record);
  Check(proof.GetBool("outer_empty") && proof.GetBool("service_empty"), kBusy);
  return record;
}

void RemoveEmpty(const Json& authority) {
  Check(Text(authority, "phase") == "empty", kUnsafe);
  auto base = Base();
  const auto name = Name(authority);
  if (!Exists(base.Get(), name)) return;
  const auto& record = Member(authority, "record");
  Check(SystemId("boot_id") == Text(record, "boot_id") &&
            Canonical(Namespaces("self")) ==
                Canonical(Member(record, "namespaces")),
        kUnsafe);
  auto root = Directory(base.Get(), name);
  const auto& identity = Member(record, "root_identity");
  VerifyNode(root.Get(), identity);
  ExactContents(root.Get(), {"outer", "service"}, true);
  Empty(root.Get());
  const auto& children = Member(record, "children");
  for (auto role : {"outer", "service"}) {
    if (Exists(root.Get(), role)) {
      auto child = Directory(root.Get(), role);
      VerifyNode(child.Get(), Member(children, role));
      Empty(child.Get());
    }
  }
  for (auto role : {"outer", "service"})
    if (Exists(root.Get(), role))
      Remove(root.Get(), role, Member(children, role));
  Remove(base.Get(), name, identity);
}
}  // namespace q4t::service::native::resources::admin
