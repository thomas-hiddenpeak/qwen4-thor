// The only process allowed to replace a managed Guardian. The owner remains
// single threaded. It never kills a root on a timeout or a missing heartbeat.
#include "native_managed_owner.h"

#include <dirent.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#include <array>
#include <cstring>
#include <memory>
#include <optional>

#include "native_access.h"
#include "native_custody.h"
#include "native_managed_access.h"
#include "native_managed_limits.h"
#include "native_managed_selection.h"
#include "native_managed_usage.h"
#include "native_managed_version.h"
#include "native_recovery.h"
#include "native_resource.h"
#include "native_resource_join.h"

namespace q4t::service::native::managed {
namespace {
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kInvalid = "managed supervisor identity unavailable";
constexpr uint64_t kSecond = 1'000'000'000;
volatile sig_atomic_t interrupted = 0;
void Interrupt(int) { interrupted = 1; }
constexpr std::array kStopSignals{SIGINT, SIGTERM, SIGHUP};

void OwnerSignals() {
  struct sigaction action {};
  action.sa_handler = Interrupt;
  sigemptyset(&action.sa_mask);
  sigset_t stops;
  sigemptyset(&stops);
  for (const auto sig : kStopSignals) {
    Check(!sigaction(sig, &action, nullptr), kInvalid);
    sigaddset(&stops, sig);
  }
  Check(!sigprocmask(SIG_UNBLOCK, &stops, nullptr), kInvalid);
}

ProcessIdentity Identify(pid_t pid) {
  ProcessRecord record;
  Check(pid > 1 && ReadProcess(pid, &record).ok(), kInvalid);
  return record.identity;
}

ucred Peer(int channel) {
  ucred peer{};
  socklen_t size = sizeof(peer);
  Check(!getsockopt(channel, SOL_SOCKET, SO_PEERCRED, &peer, &size) &&
            size == sizeof(peer) && peer.uid == geteuid() && peer.pid > 1,
        kInvalid);
  return peer;
}

OwnedFd Endpoint(const std::string& id, bool outer) {
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  const auto name =
      (outer ? "q4t-outer-" : "q4t-") + std::to_string(geteuid()) + "-" + id;
  Check(AccessUuid(id) && name.size() + 1 < sizeof(address.sun_path), kInvalid);
  std::memcpy(address.sun_path + 1, name.data(), name.size());
  auto* addr = reinterpret_cast<sockaddr*>(&address);
  auto size = offsetof(sockaddr_un, sun_path) + 1 + name.size();
  OwnedFd fd(socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  Check(fd.Get() >= 3 &&
            (outer ? !bind(fd.Get(), addr, size) && !listen(fd.Get(), 16)
                   : !connect(fd.Get(), addr, size)),
        "managed endpoint unavailable");
  return fd;
}

OwnedFd RuntimeLock(int root) {
  OwnedFd lock(openat(root, "outer-runtime.lock",
                      O_RDWR | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_CREAT,
                      0600));
  struct stat st {};
  Check(lock.Get() >= 3 && !fstat(lock.Get(), &st) && S_ISREG(st.st_mode) &&
            st.st_uid == geteuid() && st.st_nlink == 1 &&
            (st.st_mode & 07777) == 0600 &&
            !flock(lock.Get(), LOCK_EX | LOCK_NB),
        "outer supervisor busy");
  return lock;
}

// Keep the directory descriptor until the original subreaper certifies exit.
// Remove only known ephemeral inputs. Never follow a replacement path.
class Run {
 public:
  Run(int root, const std::string& state)
      : root_(root),
        name_("managed-" + SystemId("uuid")),
        path_(state + "/" + name_) {
    Check(!mkdirat(root_, name_.c_str(), 0700), kInvalid);
    fd_ = recovery::StateRoot(path_);
    Check(Bound(), kInvalid);
  }
  ~Run() {
    if (!dispatched_) {
      try {
        Clean();
      } catch (...) {
        // Preserve the original failure and the private directory.
      }
    }
  }
  void Dispatch() { dispatched_ = true; }
  const std::string& Path() const { return path_; }
  int Fd() const { return fd_.Get(); }

  void Clean() const {
    Check(Bound(), kInvalid);
    auto close = [](DIR* p) { closedir(p); };
    std::unique_ptr<DIR, decltype(close)> entries(
        fdopendir(fcntl(Fd(), F_DUPFD_CLOEXEC, 3)), close);
    Check(entries != nullptr, kInvalid);
    while (auto* entry = readdir(entries.get())) {
      const std::string name(entry->d_name);
      const bool gateway = name.starts_with("gateway-");
      const size_t prefix = gateway ? 8 : 6;
      if ((!gateway && !name.starts_with("model-")) || name.size() <= prefix ||
          name.find_first_not_of("0123456789", prefix) != std::string::npos)
        continue;
      OwnedFd dir(openat(Fd(), name.c_str(),
                         O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW | O_RDONLY));
      Check(dir.Get() >= 3, kInvalid);
      unlinkat(dir.Get(), gateway ? "ingress.json" : "client-policy.json", 0);
      Check(!unlinkat(Fd(), name.c_str(), AT_REMOVEDIR), kInvalid);
    }
    unlinkat(Fd(), "gateway.json", 0);
    Check(Bound() && !unlinkat(root_, name_.c_str(), AT_REMOVEDIR), kInvalid);
  }

 private:
  bool Bound() const {
    struct stat st {
    }, named{};
    return !fstat(Fd(), &st) &&
           !fstatat(root_, name_.c_str(), &named, AT_SYMLINK_NOFOLLOW) &&
           st.st_dev == named.st_dev && st.st_ino == named.st_ino;
  }
  bool dispatched_ = false;
  int root_;
  const std::string name_, path_;
  OwnedFd fd_;
};

// The explicit daemon request authorizes an independent owner. Only this
// private socket carries its first ready observation. Drop both lock
// copies in the waiting client before receiving any reply.
int Detach(OwnedFd& lease, OwnedFd& runtime, OwnedFd& notify,
           const std::string& id, const std::string& manifest, int timeout) {
  int pair[2];
  Check(timeout > 0 &&
            !socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK,
                        0, pair),
        kInvalid);
  OwnedFd client(pair[0]);
  notify.Reset(pair[1]);
  Check(client.Get() >= 3 && notify.Get() >= 3 && lease.Get() >= 3, kInvalid);
  // Before setsid the child still belongs to the terminal's process group.
  // Discard terminal signals in that window. Blocking alone could deliver
  // a pending hangup as an operator stop after the session split.
  struct sigaction ignore {};
  ignore.sa_handler = SIG_IGN;
  sigemptyset(&ignore.sa_mask);
  std::array<struct sigaction, kStopSignals.size()> saved{};
  for (size_t i = 0; i < saved.size(); ++i)
    Check(!sigaction(kStopSignals[i], &ignore, &saved[i]), kInvalid);
  const auto pid = fork();
  Check(pid >= 0, kInvalid);
  if (pid == 0) {
    client.Reset();
    OwnedFd null(open("/dev/null", O_RDWR | O_NOFOLLOW | O_CLOEXEC));
    if (setsid() < 0 || null.Get() < 3) _exit(1);
    for (int fd = 0; fd < 3; ++fd)
      if (dup2(null.Get(), fd) != fd) _exit(1);
    OwnerSignals();
    return -1;
  }
  notify.Reset();
  runtime.Reset();
  lease.Reset();
  for (size_t i = 0; i < saved.size(); ++i)
    Check(!sigaction(kStopSignals[i], &saved[i], nullptr), kInvalid);
  bool confirmed = false;
  std::string state = "UNKNOWN";
  try {
    const auto value = Receive(client.Get(), timeout);
    const auto phase = Text(value, "state");
    Check(Text(value, "service_id") == id &&
              Text(value, "manifest") == manifest &&
              Integer(value, "owner_pid") == uint64_t(pid) &&
              (phase == "READY" || phase == "READY_DEGRADED") &&
              getsid(pid) == pid && waitpid(pid, nullptr, WNOHANG) == 0,
          kInvalid);
    confirmed = true;
    state = phase;
  } catch (const std::exception&) {
    // Disconnection and timeout never signal a potentially healthy owner.
  }
  const auto reply =
      Object({{"daemon_start", Boolean(true)},
              {"startup_confirmed", Boolean(confirmed)},
              {"startup_receipt", String(confirmed ? "READY" : "UNKNOWN")},
              {"business_ready", Boolean(confirmed)},
              {"state", String(state)},
              {"owner_pid", Unsigned(confirmed ? pid : 0)}});
  Check(std::puts(Encode(reply).c_str()) >= 0 && !std::fflush(stdout),
        "daemon startup response lost");
  return confirmed ? 0 : 1;
}

class Operator {
 public:
  Operator(std::string id, std::string manifest, OwnedFd notify)
      : id_(std::move(id)),
        manifest_(std::move(manifest)),
        listener_(Endpoint(id_, true)),
        notify_(std::move(notify)) {}
  bool Stopping() const { return stop_ || interrupted; }

  void Observe(ProcessIdentity owner) {
    if (Now() < next_) return;
    next_ = Now() + kSecond / 2;
    try {
      auto fd = Endpoint(id_, false);
      const auto pid = Peer(fd.Get()).pid;
      Check(pid == owner.pid && Identify(pid) == owner, kInvalid);
      Send(fd.Get(), Object({{"version", Unsigned(1)},
                             {"service_id", String(id_)},
                             {"op", String(attached_ ? "outer-heartbeat"
                                                     : "outer-adopt")}}));
      auto value = Receive(fd.Get(), 150);
      Check(Text(value, "service_id") == id_ &&
                Integer(value, "guardian_pid") == uint64_t(owner.pid) &&
                Integer(value, "guardian_start_ticks") == owner.start_ticks,
            kInvalid);
      stop_ |= value.GetBool("stop_requested") || value.GetBool("stop_durable");
      attached_ = value.GetBool("outer_observation_accepted");
      guardian_ = std::move(value);
    } catch (const std::exception&) {
      // This is an observation failure. Only waitid can establish root death.
      Reset();
    }
    if (notify_.Get() < 0 || !attached_ || Stopping() ||
        !guardian_.GetBool("business_ready"))
      return;
    try {
      const auto phase = Text(guardian_, "state");
      if (phase != "READY" && phase != "READY_DEGRADED") return;
      Send(notify_.Get(), Object({{"service_id", String(id_)},
                                  {"manifest", String(manifest_)},
                                  {"owner_pid", Unsigned(getpid())},
                                  {"state", String(phase)}}));
    } catch (const std::exception&) {
      // The startup observer may have exited. Preserve the live service.
    }
    notify_.Reset();
  }

  void Reset() {
    guardian_ = Json{};
    attached_ = false;
  }

  void Poll(const char* state, int timeout = 50, bool protect = false) {
    pollfd item{listener_.Get(), POLLIN, 0};
    if (poll(&item, 1, timeout) != 1) return;
    OwnedFd client(accept4(listener_.Get(), nullptr, nullptr,
                           SOCK_CLOEXEC | SOCK_NONBLOCK));
    if (client.Get() < 0) return;
    try {
      Peer(client.Get());
      auto msg = Receive(client.Get(), 50);
      Check(w::HasKeys(msg, {"version", "service_id", "op"}) &&
                Integer(msg, "version") == 1 && Text(msg, "service_id") == id_,
            kInvalid);
      const auto op = Text(msg, "op");
      Check(op == "status" || op == "stop", kInvalid);
      stop_ |= op == "stop";
      const bool ready =
          attached_ && !Stopping() && guardian_.GetBool("business_ready");
      Send(client.Get(),
           Object({{"version", Unsigned(1)},
                   {"service_id", String(id_)},
                   {"outer_pid", Unsigned(getpid())},
                   {"outer_supervised", Boolean(true)},
                   {"state", String(protect ? "PROTECTED"
                                    : Stopping()  ? "DRAINING"
                                    : attached_ ? "ATTACHED"
                                                : state)},
                   {"business_ready", Boolean(ready)},
                   {"stop_requested", Boolean(Stopping())},
                   {"stop_durable", Boolean(guardian_.GetBool("stop_durable"))},
                   {"guardian", guardian_}}));
    } catch (const std::exception&) {
      // A disconnected operator cannot cancel an already accepted stop.
    }
  }

 private:
  const std::string id_, manifest_;
  OwnedFd listener_, notify_;
  bool stop_ = false, attached_ = false;
  uint64_t next_ = 0;
  Json guardian_;
};

// No live tree during bootstrap or cooldown. An accepted stop still needs
// its original locks until the writer has confirmed durable STOPPED.
int FinishStop(outer::Tree& tree, Operator& control) {
  for (;;) {
    try {
      if (tree.RequestStop()) return 0;
    } catch (const std::exception&) {
      // The writer may be busy or a previously staged rename may need replay.
    }
    control.Poll("DRAINING", 200, true);
  }
}

// Keep both owner locks and continue accepting stops during a temporary
// conflict. Each retry opens the original journals and verifies them anew.
template <class Action>
bool WaitForJournal(Operator& control, Action action) {
  while (!control.Stopping()) {
    try {
      action();
      return true;
    } catch (const recovery::JournalBusy&) {
      control.Poll("WAITING", 200, true);
    }
  }
  return false;
}

Json Descriptor(const std::string& state, const std::string& id,
                const std::string& package, const std::string& manifest) {
  auto row = ReadPrivate(state + "/service.json");
  deployment::Descriptor(row, id);
  Check(Text(row, "package") == package &&
            Text(row, "manifest_sha256") == manifest,
        kInvalid);
  return row;
}
}  // namespace

int Supervise(int argc, char** argv) {
  const std::string_view op(argv[1]);
  const bool daemon =
      op == "--managed-daemon" || op == "--managed-resume-daemon";
  if (daemon) --argc;  // A final bounded wait belongs to the caller only.
  const bool replay = std::string_view(argv[1]) == "--managed-replay";
  const bool offline =
      replay || std::string_view(argv[1]) == "--managed-reconcile";
  const bool resume =
      op == "--managed-resume" || op == "--managed-resume-daemon";
  const auto timeout = daemon ? argv[argc] : nullptr;
  std::string cycle;
  if (!offline && (argc == 12 || argc == 14)) {
    cycle = argv[--argc];
    Check(AccessUuid(cycle), kInvalid);
  }
  const bool bound = !replay && argc == (offline ? 10 : 13);
  Check(bound || argc == (replay ? 6 : offline ? 8 : 11), kInvalid);
  if (!daemon) OwnerSignals();
  const std::string state = argv[2], id = argv[3], package = argv[4],
                    manifest = argv[5];
  const auto core = replay ? 0 : Number(argv[argc - 2], INT64_MAX);
  auto revision = replay ? 0 : Number(argv[argc - 1], INT64_MAX);
  const auto lease_path = ManagedProfiles::ProcessLease(
      package, manifest, ManagedProfiles::Actor::kGuardian);
  const auto descriptor = Descriptor(state, id, package, manifest);
  std::optional<Json> domain;
  if (bound) {
    domain = resources::Bind(argv[argc - 4], id, argv[argc - 3]);
    resources::Outer(*domain, id, true);
  }
  if (offline) {
    auto root = recovery::StateRoot(state);
    auto runtime = RuntimeLock(root.Get());
    outer::Tree tree(state, descriptor);
    const auto result =
        replay ? tree.Replay() : tree.Recover(core, revision, false, domain);
    Check(std::puts(Encode(result).c_str()) >= 0 && !std::fflush(stdout),
          kInvalid);
    return 0;
  }
  const std::string model = argv[6];
  Check(lease_path == argv[7], kInvalid);
  OwnedFd lease(Number(argv[8], 1'000'000));
  auto device = [&] {
    Check(CheckInheritedLease(lease.Get(), lease_path).ok() &&
              RecoveryClear(lease_path),
          kInvalid);
  };
  device();
  Check(!fcntl(lease.Get(), F_SETFD, FD_CLOEXEC), kInvalid);
  auto root = recovery::StateRoot(state);
  // Acquire before fork. Even a one-millisecond timeout cannot leave a
  // gap for an offline stop to report success ahead of a delayed owner.
  auto runtime = RuntimeLock(root.Get());
  OwnedFd notify;
  if (daemon) {
    const auto rc = Detach(lease, runtime, notify, id, manifest,
                           Number(timeout, 600'000));
    if (rc >= 0) return rc;
    device();
    Check(CheckInheritedLease(runtime.Get(), state + "/outer-runtime.lock").ok(),
          kInvalid);
    if (domain) resources::Outer(*domain, id, true);
  }
  outer::Tree tree(state, descriptor);
  Operator control(id, manifest, std::move(notify));
  managed_access::Inspect(state, id);
  managed_limits::Inspect(state, id);
  managed_usage::Inspect(state, id);
  // Validate the model and all published inputs before setting intent.
  bool first = true;
  while (!control.Stopping()) {
    versions::Gate gate(root.Get(), state, id, package, manifest, model, cycle);
    gate.RequireCycle(cycle);
    Run run(root.Get(), state);
    const Source source{package, manifest,   model,      id,
                        state,   run.Path(), root.Get(), run.Fd()};
    const auto inputs = PublishedInputs::Prepare(source, Identify(getpid()), 1);
    const auto& pin = inputs.Binding();
    std::unique_ptr<Run> backup;
    Json versions;
    if (!cycle.empty()) {
      const auto& reg = gate.Registration();
      const auto& alt =
          Member(Member(Member(reg, "payloads"), "fallback"), "descriptor");
      backup = std::make_unique<Run>(root.Get(), state);
      Source second{Text(alt, "package"),
                    Text(alt, "manifest_sha256"),
                    model,
                    id,
                    state,
                    backup->Path(),
                    root.Get(),
                    backup->Fd()};
      auto payload = PublishedInputs::Prepare(
          second, Identify(getpid()), 1, std::nullopt,
          RootPin{package, manifest, inputs.Plan().engine});
      const auto& b = payload.Binding();
      versions = Object({{"registry", Member(reg, "registry")},
                         {"payloads", Member(reg, "payloads")},
                         {"engine", String(inputs.Plan().engine)},
                         {"probe", String(gate.Probe())},
                         {"run", String(backup->Path())},
                         {"gateway", String(b.gateway)},
                         {"publication", String(b.publication)},
                         {"device", Unsigned(b.device)},
                         {"inode", Unsigned(b.inode)}});
    }
    device();
    if (!first) control.Poll("STARTING", 0);
    if (control.Stopping()) {
      break;
    }
    if (domain) resources::Outer(*domain, id, true);
    if (first && resume) {
      auto profile = gate.Hold(cycle, false);
      const auto receipt = tree.Recover(core, revision, true, domain);
      revision = Integer(receipt, "outer_revision");
    } else if (first) {
      auto profile = gate.Hold(cycle, false);
      tree.Activate(core, revision);
    } else if (!WaitForJournal(control, [&] {
                   auto profile = gate.Hold(cycle, false);
                   tree.Rearm(revision);
                 })) {
      return FinishStop(tree, control);
    }
    first = false;
    for (;;) {
      control.Poll("WAITING", 0);
      if (control.Stopping()) return FinishStop(tree, control);
      std::string reason;
      try {
        device();
        OwnedFd profile;
        auto before_charge = [&] {
          profile = gate.Hold(cycle, true);
          if (!cycle.empty()) {
            control.Poll("WAITING", 0);
            if (control.Stopping()) return false;
            device();
          }
          return true;
        };
        reason = tree.Start(revision, lease.Get(), &revision,
                            domain ? &*domain : nullptr, before_charge);
      } catch (const outer::Tree::DispatchFailed&) {
        // This attempted start is spent. Reap the child if fork succeeded.
        break;
      } catch (const recovery::JournalBusy&) {
        control.Poll("WAITING", 200, true);
        continue;
      }
      if (reason == "stop_requested") return FinishStop(tree, control);
      if (reason.empty()) break;
      if (reason != "cooldown") {
        if (reason == "operator_intent") return 0;
        std::fprintf(stderr, "Managed start withheld (%s)\n", reason.c_str());
        return 1;
      }
      const auto until = Now() + kSecond;
      while (Now() < until && !control.Stopping()) control.Poll("WAITING");
    }
    gate.Release();
    run.Dispatch();
    if (backup) backup->Dispatch();
    bool sent = false;
    if (tree.Recorded() && !control.Stopping()) {
      try {
        Send(tree.Channel(), Object({{"id", String(id)},
                                     {"state", String(state)},
                                     {"package", String(package)},
                                     {"manifest", String(manifest)},
                                     {"model", String(model)},
                                     {"lease", String(lease_path)},
                                     {"domain", String(bound ? argv[10] : "")},
                                     {"run", String(run.Path())},
                                     {"gateway", String(pin.gateway)},
                                     {"publication", String(pin.publication)},
                                     {"device", Unsigned(pin.device)},
                                     {"inode", Unsigned(pin.inode)},
                                     {"versions", versions}}));
        sent = true;
      } catch (const std::exception&) {
        // Never resend a bootstrap after a lost acknowledgement.
      }
    }
    if (!sent && tree.Channel() >= 0) shutdown(tree.Channel(), SHUT_RDWR);
    while (tree.Identity().pid > 0 && !tree.Exited()) {
      if (sent) control.Observe(tree.Identity());
      control.Poll("STARTING");
      if (control.Stopping()) {
        try {
          tree.RequestStop();
        } catch (const std::exception&) {
          // An exit race or a busy writer must not orphan the tree.
        }
      }
    }
    control.Reset();
    for (;;) {
      const auto result = tree.PollRetire(control.Stopping(), sent);
      if (result == outer::Tree::Cleanup::kConfirmed) break;
      const bool protect = result == outer::Tree::Cleanup::kProtected;
      control.Poll("DRAINING", protect ? 200 : 50, protect);
    }
    run.Clean();
    if (backup) backup->Clean();
    if (control.Stopping()) break;
    // A failed bootstrap is never resent. A replacement requires a new
    // charged ticket with the normal cooldown and circuit breaker.
    Json status;
    if (!WaitForJournal(control, [&] {
          status = outer::Inspect(state, id, root.Get());
        }))
      break;
    if (Text(status, "desired") == "STOPPED") return 0;
    Check(Member(status, "quarantine").IsNull(), "managed restart quarantined");
    revision = Integer(Member(status, "outer"), "revision");
  }
  // A cancelled startup with unverified revisions cannot change intent.
  return first ? 1 : FinishStop(tree, control);
}

Bootstrap OpenRoot(int argc, char** argv) {
  Check(argc == 5, kInvalid);
  Bootstrap out;
  out.instance_fd = Number(argv[2], 1'000'000);
  OwnedFd channel(Number(argv[3], 1'000'000));
  out.lease_fd = Number(argv[4], 1'000'000);
  Check(channel.Get() >= 3 && out.instance_fd != out.lease_fd, kInvalid);
  out.launcher = Identify(getppid());
  CheckPeer(channel.Get(), out.launcher);
  const auto msg = Receive(channel.Get(), 10'000);
  out.state = Text(msg, "state");
  out.id = Text(msg, "id");
  out.lease = Text(msg, "lease");
  const auto dir = Text(msg, "run");
  const auto package = Text(msg, "package");
  const auto manifest = Text(msg, "manifest");
  const auto model = Text(msg, "model");
  out.digest = Text(msg, "gateway");
  out.file = dir + "/gateway.json";
  Check(
      CheckInheritedLease(out.instance_fd, out.state + "/guardian.lock").ok() &&
          CheckInheritedLease(out.lease_fd, out.lease).ok(),
      kInvalid);
  auto root = recovery::StateRoot(out.state);
  const auto domain = outer::Tree::VerifyChild(out.state, out.id, root.Get(),
                                               out.launcher, manifest);
  const auto digest = profiles::Member(msg, "domain");
  Check(digest.IsString(), kInvalid);
  if (!domain.IsNull()) {
    Check(resources::Validate(domain).binding_sha256 == Text(msg, "domain"),
          kInvalid);
    resources::Outer(domain, out.id, true);
    resources::JoinService(Member(Member(domain, "publication"), "record"));
    resources::Service(domain, out.id);
  } else {
    Check(digest.str.empty(), kInvalid);
  }
  CheckPeer(channel.Get(), out.launcher);
  out.controller = {"/proc/self/exe",
                    "--managed-controller",
                    package,
                    manifest,
                    model,
                    out.id,
                    out.state,
                    dir,
                    out.digest,
                    Text(msg, "publication"),
                    std::to_string(Integer(msg, "device")),
                    std::to_string(Integer(msg, "inode"))};
  if (!domain.IsNull()) {
    out.controller.push_back(Text(domain, "directory"));
    out.controller.push_back(Text(msg, "domain"));
  }
  const auto& versions = Member(msg, "versions");
  if (!versions.IsNull()) {
    const auto& registry = Member(versions, "registry");
    auto list = [](const std::vector<std::string>& command) {
      Json result;
      result.type = Json::Type::kArray;
      for (const auto& value : command) result.array.push_back(String(value));
      return result;
    };
    const auto hash = Hash("/proc/self/exe");
    auto commands = [&](const char* name, const Json& pin, bool alternate) {
      const auto& row = Member(Member(versions, "payloads"), name);
      const auto& desc = Member(row, "descriptor");
      auto controller = out.controller;
      if (alternate) {
        controller[2] = Text(desc, "package");
        controller[3] = Text(desc, "manifest_sha256");
        controller[7] = Text(pin, "run");
        controller[8] = Text(pin, "gateway");
        controller[9] = Text(pin, "publication");
        controller[10] = std::to_string(Integer(pin, "device"));
        controller[11] = std::to_string(Integer(pin, "inode"));
        controller.insert(
            controller.end(),
            {"--version-payload", package, manifest, Text(versions, "engine")});
      }
      return Object({{"binding", Member(row, "binding")},
                     {"controller", list(controller)},
                     {"gateway", list({"/proc/self/exe", "--managed-gateway",
                                       hash, Text(pin, "gateway"), "--config",
                                       Text(pin, "run") + "/gateway.json"})}});
    };
    out.versions = Object(
        {{"registry", registry},
         {"journal", Member(registry, "cycle_id")},
         {"cuda_probe", String(package + "/bin/q4t-cuda-probe")},
         {"probe_sha256", Member(versions, "probe")},
         {"payloads",
          Object({{"primary", commands("primary", msg, false)},
                  {"fallback", commands("fallback", versions, true)}})}});
  }
  return out;
}
}  // namespace q4t::service::native::managed
