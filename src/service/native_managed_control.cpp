// Native operator client for the existing managed v1 control protocol.
#include "native_managed_control.h"

#include <dirent.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/sysmacros.h>
#include <sys/un.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <algorithm>
#include <cstring>
#include <sstream>

#include "native_outer.h"
#include "native_recovery.h"

namespace q4t::service::native {
namespace {
using profiles::Flag;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;

constexpr auto kChanged = "managed control identity changed";
constexpr auto kUnavailable = "managed control unavailable";
constexpr auto kUnconfirmed = "managed stop unconfirmed";

// A UUID can be copied between installations. Require that a peer actually
// holds an exclusive whole-file flock on this installation's lock. The PID
// displayed by fdinfo may be the parent of a Guardian with an inherited fd.
bool Exclusive(const std::string& path, const struct stat& lock) {
  OwnedFd info(open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
  if (info.Get() < 0) return false;
  std::array<char, 8192> data;
  const auto n = read(info.Get(), data.data(), data.size());
  if (n <= 0 || size_t(n) == data.size()) return false;
  std::istringstream lines(std::string(data.data(), n));
  std::string line;
  while (std::getline(lines, line)) {
    if (!line.starts_with("lock:")) continue;
    std::istringstream fields(line);
    std::array<std::string, 9> cols;
    for (auto& col : cols) fields >> col;
    std::string extra;
    if (fields >> extra || cols[2] != "FLOCK" || cols[3] != "ADVISORY" ||
        cols[4] != "WRITE" || cols[7] != "0" || cols[8] != "EOF")
      continue;
    std::istringstream identity(cols[6]);
    unsigned major_id, minor_id;
    uint64_t ino;
    char first, second;
    if (identity >> std::hex >> major_id >> first >> minor_id >> second >>
            std::dec >> ino &&
        first == ':' && second == ':' && identity.eof() &&
        major_id == major(lock.st_dev) && minor_id == minor(lock.st_dev) &&
        ino == lock.st_ino)
      return true;
  }
  return false;
}

class InstanceLock {
 public:
  InstanceLock(int root, const char* name, bool optional = false)
      : root_(root), name_(name) {
    fd_.Reset(openat(root, name, O_RDWR | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
    if (optional && fd_.Get() < 0 && errno == ENOENT) return;
    Check(fd_.Get() >= 0 && fstat(fd_.Get(), &file_) == 0 &&
              S_ISREG(file_.st_mode) && file_.st_nlink == 1 &&
              file_.st_uid == geteuid() && (file_.st_mode & 07777) == 0600,
          kChanged);
    Verify();
  }
  void Verify() const {
    struct stat named {};
    auto rc = fstatat(root_, name_, &named, AT_SYMLINK_NOFOLLOW);
    Check(fd_.Get() < 0 ? rc < 0 && errno == ENOENT
                        : rc == 0 && profiles::SameFile(file_, named),
          kChanged);
  }
  int Fd() const { return fd_.Get(); }
  bool Acquire() const {
    Verify();
    if (fd_.Get() < 0 || flock(fd_.Get(), LOCK_EX | LOCK_NB) == 0) return true;
    Check(errno == EWOULDBLOCK || errno == EAGAIN, kUnavailable);
    return false;
  }
  void RequirePeer(pid_t pid) const {
    Verify();
    const auto base = "/proc/" + std::to_string(pid) + "/";
    auto close = [](DIR* dir) { closedir(dir); };
    std::unique_ptr<DIR, decltype(close)> entries(
        opendir((base + "fd").c_str()), close);
    Check(fd_.Get() >= 0 && entries, kUnavailable);
    size_t count = 0;
    while (const auto* entry = readdir(entries.get())) {
      Check(++count <= 8192, kUnavailable);
      if (entry->d_name[0] == '.') continue;
      struct stat st {};
      if (fstatat(dirfd(entries.get()), entry->d_name, &st, 0) == 0 &&
          st.st_dev == file_.st_dev && st.st_ino == file_.st_ino &&
          Exclusive(base + "fdinfo/" + entry->d_name, file_))
        return;
    }
    throw std::runtime_error(kChanged);
  }

 private:
  int root_;
  const char* name_;
  OwnedFd fd_;
  struct stat file_ {};
};

class Client {
 public:
  Client(const std::string& path, const std::string& id,
         const std::string& package, const std::string& approved)
      : path_(path),
        id_(id),
        root_(recovery::StateRoot(path)),
        runtime_(root_.Get(), "outer-runtime.lock", true),
        instance_(root_.Get(), "guardian.lock"),
        outer_(!runtime_.Acquire()),
        live_(outer_ || !instance_.Acquire()),
        installed_(outer::Installed(root_.Get())),
        view_(path, root_.Get(), id, package, approved,
              deployment::Mode::kPublished,
              live_ ? deployment::Hold::kLiveControl : deployment::Hold::kAll) {
  }

  Json Run(bool stop) {
    if (!live_) return Offline(stop);
    const auto status = Live(Request(false));
    if (!stop) return status;
    // Reconnect to the same pinned peer. Never fall back to another
    // endpoint or an offline write after a live command was attempted.
    const auto deadline = Now() + 55'000'000'000ULL;
    const auto reply = Request(true);
    Check(Flag(reply, "stop_requested") || Flag(reply, "stop_durable"),
          kUnconfirmed);
    pollfd exited{peer_.Get(), POLLIN, 0};
    const auto now = Now();
    Check(now < deadline &&
              poll(&exited, 1, (deadline - now) / 1'000'000) == 1 &&
              (exited.revents & POLLIN),
          kUnconfirmed);
    Check(runtime_.Acquire() && instance_.Acquire(), kUnconfirmed);
    return Offline(false);
  }

 private:
  void Verify() const {
    view_.Verify();
    Check(outer::Installed(root_.Get()) == installed_, kChanged);
    runtime_.Verify();
    instance_.Verify();
  }

  Json Request(bool stop) {
    Verify();
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    const auto name = (outer_ ? "q4t-outer-" : "q4t-") +
                      std::to_string(geteuid()) + "-" + id_;
    Check(name.size() + 1 < sizeof(address.sun_path), kChanged);
    std::memcpy(address.sun_path + 1, name.data(), name.size());
    OwnedFd fd(
        socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
    Check(fd.Get() >= 0 &&
              connect(fd.Get(), reinterpret_cast<sockaddr*>(&address),
                      offsetof(sockaddr_un, sun_path) + 1 + name.size()) == 0,
          kUnavailable);
    ucred cred{};
    socklen_t size = sizeof(cred);
    ProcessRecord record;
    Check(getsockopt(fd.Get(), SOL_SOCKET, SO_PEERCRED, &cred, &size) == 0 &&
              size == sizeof(cred) && cred.uid == geteuid() && cred.pid > 0 &&
              ReadProcess(cred.pid, &record).ok(),
          kChanged);
    if (!stop) {
      identity_ = record.identity;
      Check(OpenProcess(identity_, &peer_).ok(), kChanged);
    }
    Check(record.identity == identity_, kChanged);
    if (outer_) runtime_.RequirePeer(cred.pid);
    instance_.RequirePeer(cred.pid);
    bool gone = false;
    Check(ProcessExited(peer_.Get(), &gone).ok() && !gone, kChanged);
    Send(fd.Get(), Object({{"version", Unsigned(1)},
                           {"service_id", String(id_)},
                           {"op", String(stop ? "stop" : "status")}}));
    auto reply = Receive(fd.Get(), stop && !outer_ ? 45'000 : 3'000);
    Check(Integer(reply, "version") == 1 && Text(reply, "service_id") == id_ &&
              Integer(reply, outer_ ? "outer_pid" : "guardian_pid") ==
                  uint64_t(identity_.pid) &&
              (outer_ ? Flag(reply, "outer_supervised")
                      : Integer(reply, "guardian_start_ticks") ==
                            identity_.start_ticks),
          kChanged);
    return reply;
  }

  Json Live(const Json& reply) const;
  Json Offline(bool stop) const;

  const std::string path_, id_;
  OwnedFd root_;
  InstanceLock runtime_, instance_;
  const bool outer_, live_, installed_;
  deployment::View view_;
  ProcessIdentity identity_;
  OwnedFd peer_;
};

Json Client::Live(const Json& reply) const {
  Verify();
  bool gone = false;
  Check(ProcessExited(peer_.Get(), &gone).ok() && !gone, kChanged);
  auto state = Text(reply, "state");
  const bool stopping = Flag(reply, "stop_requested");
  const bool ready = Flag(reply, "business_ready") && !stopping;
  const Json* guardian = &reply;
  if (outer_) {
    guardian = reply.Find("guardian");
    if (stopping && state != "PROTECTED") state = "DRAINING";
    if (state == "ATTACHED") {
      Check(guardian && Text(*guardian, "service_id") == id_, kChanged);
      state = Text(*guardian, "state");
    }
  }
  // Forward only the public state vocabulary and selected scalars. An
  // in-progress live reply never certifies exit or reconciliation.
  constexpr std::string_view states[] = {
      "READY",    "READY_DEGRADED", "RECOVERING",      "QUARANTINED",
      "DRAINING", "STOPPED",        "WAIT_DEPENDENCY", "STARTING",
      "WAITING",  "CIRCUIT_OPEN",   "VERIFYING",       "PROTECTED",
      "DISABLED", "UNKNOWN"};
  Check(std::ranges::find(states, state) != std::end(states), kChanged);
  if (ready) {
    Check(guardian && Flag(*guardian, "business_ready") &&
              (state == "READY" || state == "READY_DEGRADED" ||
               state == "RECOVERING"),
          kChanged);
    if (outer_) {
      const auto pid = Integer(*guardian, "guardian_pid");
      ProcessRecord root;
      Check(pid && pid <= INT32_MAX && ReadProcess(pid, &root).ok() &&
                root.identity.start_ticks ==
                    Integer(*guardian, "guardian_start_ticks"),
            kChanged);
      instance_.RequirePeer(root.identity.pid);
    }
  }
  // The supervisor can cache the last Guardian reply. Only the idle
  // path verifies the journal independently under the instance lock.
  if (state == "STOPPED") state = "DRAINING";
  auto result =
      Object({{"state", String(state)},
              {"owner", String(outer_ ? "outer" : "guardian")},
              {"owner_pid", Unsigned(identity_.pid)},
              {"live_control", Boolean(true)},
              {"business_ready", Boolean(ready)},
              {"stop_requested", Boolean(stopping)},
              {"reported_stop_durable", Boolean(Flag(reply, "stop_durable"))},
              {"stop_durable", Boolean(false)},
              {"cleanup_confirmed", Boolean(false)}});
  const auto* version = guardian ? guardian->Find("version_recovery") : nullptr;
  if (version && !version->IsNull()) {
    const auto& selected = Member(*version, "selected");
    Check(selected.IsNull() ||
              (selected.IsString() &&
               (selected.str == "primary" || selected.str == "fallback")),
          kChanged);
    auto summary = Object({{"selected", selected}});
    for (const auto* key :
         {"pending", "fallback_consumed", "protected", "state_available"})
      summary.object.emplace_back(key, Boolean(Flag(*version, key)));
    result.object.emplace_back("version_recovery", std::move(summary));
  }
  return result;
}

Json Client::Offline(bool stop) const {
  Verify();
  if (stop) {
    outer::StopOffline(path_, id_, root_.Get(), instance_.Fd(), view_,
                       installed_);
  }
  const auto snapshot = installed_ ? outer::Inspect(path_, id_, root_.Get())
                                   : recovery::Inspect(path_, id_, root_.Get());
  Check(Flag(snapshot, "service_contract_v2"), kChanged);
  const auto* policy = snapshot.Find("outer");
  const auto& roles = Member(snapshot, "roles");
  const bool stopped = Text(snapshot, "desired") == "STOPPED";
  bool cleanup = !policy || !Flag(*policy, "unresolved_attempt");
  for (auto role : {"model", "controller", "gateway"})
    cleanup &= !Flag(Member(roles, role), "active");
  Verify();
  auto result = Object(
      {{"state", String(!stopped  ? "INACTIVE"
                        : cleanup ? "STOPPED"
                                  : "DRAINING")},
       {"desired", Member(snapshot, "desired")},
       {"owner", String("none")},
       {"live_control", Boolean(false)},
       {"business_ready", Boolean(false)},
       {"stop_durable", Boolean(stopped)},
       {"cleanup_confirmed", Boolean(cleanup && stopped)},
       {"reconciliation_required", Boolean(!cleanup)},
       {"revision", Member(snapshot, "revision")},
       {"quarantined", Boolean(!Member(snapshot, "quarantine").IsNull())}});
  if (policy) {
    result.object.emplace_back("outer_revision", Member(*policy, "revision"));
    result.object.emplace_back("charged_total",
                               Member(*policy, "charged_total"));
    result.object.emplace_back("protected", Member(*policy, "protected"));
  }
  return result;
}
}  // namespace

Json ManagedControl(const std::string& state, const std::string& service,
                    const std::string& package, const std::string& approved,
                    bool stop) {
  Client client(state, service, package, approved);
  return client.Run(stop);
}
}  // namespace q4t::service::native
