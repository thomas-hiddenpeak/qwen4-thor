// Explicit admission for a pinned native manager. Only this single-threaded
// process moves, first into outer, then as the runtime user into service.
#include "native_resource_admin.h"

#include <fcntl.h>
#include <grp.h>
#include <linux/capability.h>
#include <pwd.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <map>
#include <set>

#include "native_access.h"
#include "native_resource_pin.h"

namespace q4t::service::native::resources::admin {
namespace {
using profiles::Member;
constexpr auto kIdentity = "invalid runtime user or device groups";
constexpr auto kDrop = "cannot establish permanent service identity";
constexpr auto kImage = "matching native engine required";
constexpr auto kInput = "invalid resource entry arguments";
constexpr auto kLease = "invalid inherited service lease";

std::vector<gid_t> Assigned(uid_t uid, gid_t gid) {
  std::array<char, 65536> buffer;
  passwd account{}, *found = nullptr;
  Check(!getpwuid_r(uid, &account, buffer.data(), buffer.size(), &found) &&
            found && account.pw_uid == uid && account.pw_name &&
            *account.pw_name && std::string_view(account.pw_name).size() <= 256,
        kIdentity);
  std::array<gid_t, 256> groups;
  int count = groups.size();
  Check(getgrouplist(account.pw_name, account.pw_gid, groups.data(), &count) >=
                0 &&
            count > 0 && count <= static_cast<int>(groups.size()),
        kIdentity);
  std::set<gid_t> result;
  for (auto name : {"video", "render"}) {
    group entry{}, *selected = nullptr;
    Check(!getgrnam_r(name, &entry, buffer.data(), buffer.size(), &selected),
          kIdentity);
    if (!selected) continue;
    const auto id = entry.gr_gid;
    Check(id && id < UINT32_MAX, kIdentity);
    if (id != gid && std::find(groups.begin(), groups.begin() + count, id) !=
                         groups.begin() + count)
      result.insert(id);
  }
  return {result.begin(), result.end()};
}

void Drop(uid_t uid, gid_t gid) {
  const auto groups = Assigned(uid, gid);
  Check(prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0 &&
            prctl(PR_SET_KEEPCAPS, 0, 0, 0, 0) == 0 &&
            setgroups(groups.size(), groups.data()) == 0 &&
            setresgid(gid, gid, gid) == 0 && setresuid(uid, uid, uid) == 0,
        kDrop);
  __user_cap_header_struct header{_LINUX_CAPABILITY_VERSION_3, 0};
  __user_cap_data_struct caps[2]{};
  Check(syscall(SYS_capset, &header, caps) == 0 &&
            syscall(SYS_capget, &header, caps) == 0,
        kDrop);
  for (const auto& part : caps)
    Check(!part.effective && !part.permitted && !part.inheritable, kDrop);
  uid_t real, effective, saved;
  gid_t g, e, s;
  std::vector<gid_t> got(groups.size());
  Check(getresuid(&real, &effective, &saved) == 0 && real == uid &&
            effective == uid && saved == uid && getresgid(&g, &e, &s) == 0 &&
            g == gid && e == gid && s == gid &&
            getgroups(got.size(), got.data()) == static_cast<int>(got.size()) &&
            got == groups && prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) == 1,
        kDrop);
}

// A developer lease may already be held. The manager verifies both its
// exact path and the lock on this open description before granting a start.
int CloseInherited(bool check) {
  for (int i = 0; i < 3; ++i) Check(fcntl(i, F_GETFD) >= 0, kInput);
  const auto* raw = std::getenv("Q4T_MANAGED_LEASE_FD");
  const int lease = raw ? static_cast<int>(Number(raw, 1000000)) : -1;
  Check(!raw || (!check && lease >= 3 && fcntl(lease, F_GETFD) >= 0), kLease);
  Check(clearenv() == 0 && chdir("/") == 0, kInput);
  if (lease > 3) Check(close_range(3, lease - 1, 0) == 0, kInput);
  Check(close_range(lease < 0 ? 3 : lease + 1, ~0U, 0) == 0, kInput);
  return lease;
}

void Execute(int argc, char** argv) {
  uid_t real, effective, saved;
  Check(getresuid(&real, &effective, &saved) == 0 && !real && !effective &&
            !saved,
        "explicit administrator identity required");
  Check(argc >= 2, kInput);
  std::string op = argv[1];
  const bool reconcile = op == "managed-reconcile";
  const bool managed =
      reconcile || op == "managed-run" || op == "managed-resume";
#ifdef Q4T_MANAGED_ONLY
  Check(managed, kInput);
#endif
  const bool daemon = managed && !reconcile && argc > 2 &&
                      std::string_view(argv[2]) == "--daemon";
  const int extra_count = argc - 22 - daemon;
  Check(managed ? (reconcile ? argc == 18
                             : extra_count >= 0 && extra_count % 2 == 0 &&
                                   extra_count <= (daemon ? 4 : 2))
                : argc == 10 && (op == "check" || op == "start" || op == "run"),
        kInput);
  const auto lease = CloseInherited(op == "check" || reconcile);
  std::map<std::string, std::string> options;
  for (int i = daemon ? 3 : 2; i < argc; i += 2)
    Check(*argv[i + 1] && std::string_view(argv[i + 1]).size() <= 4096 &&
              options.emplace(argv[i], argv[i + 1]).second,
          kInput);
  for (auto name :
       {"--directory", "--service-id", "--binding-sha256", "--state"})
    Check(options.contains(name), kInput);
  std::vector<const char*> extra{"--package", "--manifest-sha256",
                                 "--expected-revision",
                                 "--expected-outer-revision"};
  if (managed && !reconcile)
    extra.insert(extra.end(), {"--model-dir", "--lease"});
  if (managed && !reconcile && options.contains("--version-cycle-id")) {
    Check(AccessUuid(options.at("--version-cycle-id")), kInput);
    extra.push_back("--version-cycle-id");
  }
  if (daemon && options.contains("--startup-timeout-ms")) {
    Check(Number(options.at("--startup-timeout-ms"), 600'000),
          kInput);
    extra.push_back("--startup-timeout-ms");
  }
  if (managed) {
    Check(options.size() == 4 + extra.size(), kInput);
    for (const auto* key : extra) Check(options.contains(key), kInput);
    Check(options.at("--package").front() == '/', kInput);
    if (!reconcile)
      for (auto key : {"--model-dir", "--lease"})
        Check(options.at(key).front() == '/', kInput);
    Check(AccessHash(options.at("--manifest-sha256")), kInput);
    for (auto key : {"--expected-revision", "--expected-outer-revision"})
      Number(options.at(key), INT64_MAX);
  }
  auto& state = options.at("--state");
  auto& expected = options.at("--binding-sha256");
  const auto& directory = options.at("--directory");
  const auto& service = options.at("--service-id");
  Check(AccessHash(expected) && AccessUuid(service) && state.front() == '/',
        kInput);
  const auto path =
      std::filesystem::canonical("/proc/self/exe").parent_path() / "q4t";
  // EnterOuter releases the private descriptors only after self-entry.
  const auto binding = EnterOuter(directory, service, expected);
  const auto& value = Member(binding, "publication");
  const auto uid = Integer(value, "runtime_uid");
  Drop(uid, Integer(value, "runtime_gid"));
  std::string inherited;
  if (lease >= 0) {
    const auto info = Stat(lease);
    Check(S_ISREG(info.st_mode) && info.st_uid == uid && info.st_nlink == 1 &&
              (fcntl(lease, F_GETFL) & O_ACCMODE) == O_RDWR &&
              fcntl(lease, F_SETFD, 0) == 0,
          kLease);
    inherited = "Q4T_MANAGED_LEASE_FD=" + std::to_string(lease);
  }
  MatchPublic(binding);
  // Keep the managed supervisor outside the model's pressure domain.
  // Its single authorized child enters service before spawning any role.
  if (!managed) JoinService(Member(value, "record"));
  // Open and verify the same file used by fexecve. No pathname execution.
  OwnedFd image(
      open(path.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
  const auto before = Stat(image.Get());
  Check(S_ISREG(before.st_mode) && !(before.st_mode & 06022) &&
            Hash("/proc/self/fd/" + std::to_string(image.Get())) ==
                kEntryEngineSha256 &&
            profiles::SameFile(before, Stat(image.Get())),
        kImage);
  MatchPublic(binding);
  std::vector<std::string> command{"q4t", "service", op};
  if (daemon) command.push_back("--daemon");
  command.insert(command.end(),
                 {"--state", state, "--resource-binding-sha256", expected});
  if (managed) {
    command.insert(command.end(), {"--resource-directory", directory,
                                   "--service-id", service});
    for (const auto* key : extra)
      command.insert(command.end(), {key, options.at(key)});
  }
  std::vector<char*> args;
  for (auto& arg : command) args.push_back(arg.data());
  args.push_back(nullptr);
  char search[] = "PATH=/nonexistent", locale[] = "LANG=C.UTF-8";
  char* env[] = {search, locale, inherited.empty() ? nullptr : inherited.data(),
                 nullptr};
  fexecve(image.Get(), args.data(), env);
  Check(false, kImage);
}
}  // namespace
}  // namespace q4t::service::native::resources::admin

int main(int argc, char** argv) {
  if (argc == 2 && std::string_view(argv[1]) == "--help") {
    std::puts(
#ifndef Q4T_MANAGED_ONLY
        "q4t-resource-enter check|start|run --directory DIR "
        "--service-id UUID --binding-sha256 SHA --state DIR\n"
#endif
        "q4t-resource-enter managed-reconcile --directory DIR "
        "--service-id UUID --binding-sha256 SHA --state DIR --package DIR "
        "--manifest-sha256 SHA --expected-revision N --expected-outer-revision "
        "N\n"
        "q4t-resource-enter managed-run|managed-resume [--daemon "
        "[--startup-timeout-ms N]] --directory DIR "
        "--service-id UUID --binding-sha256 SHA --state DIR --package DIR "
        "--manifest-sha256 SHA --model-dir DIR --lease FILE "
        "[--version-cycle-id UUID] "
        "--expected-revision N --expected-outer-revision N");
    return 0;
  }
  try {
    umask(0077);
    q4t::service::native::resources::admin::Execute(argc, argv);
  } catch (const std::exception& e) {
    std::fprintf(stderr, "Resource entry failed. %s\n", e.what());
  }
  return 1;
}
