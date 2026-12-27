// Dedicated single-threaded outer owner. Filesystem work is limited to
// startup and reconciliation. Never infer root exit from a missing heartbeat.
#include "native_custody_store.h"
#include "native_resource.h"

#include <dirent.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <charconv>
#include <set>
#include <stdexcept>
#include <tuple>

#include "native_access.h"
#include "native_deployment.h"
#include "native_recovery.h"

namespace q4t::service::native::outer {
namespace {
using profiles::Canonical;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kOwner = "outer process ownership changed";
constexpr auto kState = "outer deployment or instance changed";
constexpr auto kHistory = "outer attempt or core history changed";
constexpr auto kCleanup = "owned tree cleanup unconfirmed";
constexpr size_t kLimit = 512;

// /proc supplies possible signal targets only. A hidden or transient entry
// is not evidence that any child is gone. Only waitid can establish that.
std::vector<ProcessIdentity> DirectChildren(pid_t parent) {
  auto close = [](DIR* dir) { closedir(dir); };
  std::unique_ptr<DIR, decltype(close)> entries(opendir("/proc"), close);
  Check(entries != nullptr, kCleanup);
  std::vector<ProcessIdentity> children;
  for (size_t count = 0;; ++count) {
    errno = 0;
    const auto* entry = readdir(entries.get());
    if (!entry) {
      Check(!errno, kCleanup);
      return children;
    }
    Check(count < 65536, kCleanup);
    const std::string_view name(entry->d_name);
    pid_t pid;
    const auto end = name.data() + name.size();
    const auto parsed = std::from_chars(name.data(), end, pid);
    if (parsed.ec != std::errc{} || parsed.ptr != end || pid <= 0) continue;
    ProcessRecord record;
    if (!ReadProcess(pid, &record).ok() || record.parent != parent) continue;
    Check(children.size() < kLimit, kCleanup);
    children.push_back(record.identity);
  }
}

bool Empty() {
  bool empty = false;
  Check(NoChildren(&empty).ok(), kCleanup);
  return empty;
}
void Dedicated() {
  DIR* tasks = opendir("/proc/self/task");
  Check(tasks, kOwner);
  size_t count = 0;
  errno = 0;
  while (const auto* item = readdir(tasks)) {
    if (item->d_name[0] != '.' && ++count > 1) break;
  }
  const auto error = errno;
  closedir(tasks);
  struct sigaction sa {};
  Check(!error && count == 1 && sigaction(SIGCHLD, nullptr, &sa) == 0 &&
            sa.sa_handler == SIG_DFL && !(sa.sa_flags & SA_NOCLDWAIT),
        kOwner);
}
ProcessIdentity Self() {
  ProcessRecord record;
  Check(ReadProcess(getpid(), &record).ok(), kOwner);
  return record.identity;
}
Json IdentityOf(ProcessIdentity who, const std::string& boot) {
  return Object({{"pid", Unsigned(who.pid)},
                 {"start_ticks", Unsigned(who.start_ticks)},
                 {"boot_id", String(boot)}});
}

struct stat Private(int fd) {
  struct stat st {};
  Check(fd >= 3 && !fstat(fd, &st) && S_ISREG(st.st_mode) &&
            st.st_uid == geteuid() && st.st_nlink == 1 &&
            (st.st_mode & 07777) == 0600,
        kState);
  return st;
}
OwnedFd LockAt(int dir, const char* name, bool shared) {
  OwnedFd fd(openat(dir, name, O_RDWR | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC));
  Private(fd.Get());
  Check(flock(fd.Get(), (shared ? LOCK_SH : LOCK_EX) | LOCK_NB) == 0,
        "managed service already owned");
  return fd;
}
// The writer lock files and binding markers are immutable. Only the
// journal heads may be republished during a running attempt.
struct Anchor {
  Anchor(int dir, const char* file)
      : name(file),
        fd(openat(dir, file, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW)),
        original(Private(fd.Get())) {}

  void Verify(int dir) const {
    struct stat st {};
    Check(!fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) &&
              profiles::SameFile(original, st) &&
              profiles::SameFile(original, Private(fd.Get())),
          kState);
  }
  const char* name;
  OwnedFd fd;
  struct stat original;
};
void NoRegression(const Json& core, const Json& attempt) {
  const auto revision = Integer(attempt, "core_revision");
  const auto boot = Text(attempt, "boot_id");
  Check(Integer(core, "revision") > revision ||
            (Integer(core, "revision") == revision &&
             Digest(Canonical(core)) == Text(attempt, "core_sha256")),
        kHistory);
  for (auto role : {"controller", "model", "gateway"}) {
    const auto prior = Integer(Member(attempt, "core_generations"), role);
    Check(Integer(Member(core, "generations"), role) >= prior, kHistory);
    const auto& slot = Member(Member(core, "active"), role);
    if (slot.IsNull()) continue;
    const auto& owner = Member(slot, "owner");
    Check(Integer(slot, "generation") > prior &&
              (owner.IsNull() ? Text(Member(core, "clock"), "boot_id") == boot
                              : Text(owner, "boot_id") == boot),
          kHistory);
  }
}

// An empty leaf is required independently. A known live owner outside that
// leaf is contradictory evidence, never a target for a signal.
void RequireGone(const Json& identity) {
  if (identity.IsNull()) return;
  const auto pid = Integer(identity, "pid");
  Check(pid > 1 && pid <= INT32_MAX, kCleanup);
  OwnedFd fd(static_cast<int>(syscall(SYS_pidfd_open, pid, 0)));
  if (fd.Get() < 0) {
    Check(errno == ESRCH, kCleanup);
    return;
  }
  bool exited = false;
  Check(ProcessExited(fd.Get(), &exited).ok(), kCleanup);
  if (exited) return;
  ProcessRecord live;
  Check(ReadProcess(static_cast<pid_t>(pid), &live).ok() &&
            live.identity.start_ticks != Integer(identity, "start_ticks"),
        kCleanup);
}

void CheckSameBoot(const Json& core, const Json& pending, const Json& domain) {
  Check(Member(pending, "cleanup").IsNull() &&
            Canonical(Member(pending, "resource")) == Canonical(domain),
        kHistory);
  NoRegression(core, pending);
  RequireGone(Member(Member(pending, "custody"), "supervisor"));
  RequireGone(Member(pending, "owner"));
  for (auto role : {"model", "controller", "gateway"}) {
    const auto& slot = Member(Member(core, "active"), role);
    if (!slot.IsNull()) RequireGone(Member(slot, "owner"));
  }
}

// A stopped or interrupted cleanup can advance the core clock. A persisted
// checkpoint proves the exact earlier slots that may still be retired.
void VerifyCheckpoint(const Json& core, const Json& pending,
                      const std::string& boot,
                      const std::optional<Json>& domain) {
  const auto& cleanup = Member(pending, "cleanup");
  Check(Text(pending, "boot_id") != boot &&
            pending.Has("resource") == domain.has_value() &&
            Text(cleanup, "boot_id") == boot &&
            cleanup.Has("resource") == domain.has_value() &&
            (!domain ||
             Canonical(Member(cleanup, "resource")) == Canonical(*domain)) &&
            Integer(core, "revision") >= Integer(cleanup, "core_revision") &&
            Canonical(Member(core, "generations")) ==
                Canonical(Member(cleanup, "core_generations")),
        kHistory);
  for (auto role : {"model", "controller", "gateway"}) {
    const auto& live = Member(Member(core, "active"), role);
    if (live.IsNull()) continue;
    const auto& saved = Member(Member(cleanup, "slots"), role);
    for (auto field : {"ticket", "generation", "owner"})
      Check(Canonical(Member(live, field)) == Canonical(Member(saved, field)),
            kHistory);
  }
}

// Keep the last verified facts across the idle interval. Restoring even
// two valid old files must not refund a charge or bypass the cooldown.
class History {
 public:
  void Observe(const Json& value) {
    const auto revision = Integer(value, "revision");
    const auto digest = Digest(Canonical(value));
    Check(revision >= revision_ &&
              (revision != revision_ || digest_.empty() || digest == digest_),
          kHistory);
    if (value.Has("total")) {
      const auto total = Integer(value, "total");
      Check(total >= total_, kHistory);
      total_ = total;
    } else {
      const auto& current = Member(value, "generations");
      if (!generations_.IsNull())
        for (auto role : {"controller", "model", "gateway"})
          Check(Integer(current, role) >= Integer(generations_, role),
                kHistory);
      generations_ = current;
    }
    revision_ = revision;
    digest_ = digest;
  }

 private:
  uint64_t revision_ = 0, total_ = 0;
  std::string digest_;
  Json generations_;
};
}  // namespace

class Tree::Owner {
 public:
  Owner(const std::string& path, const Json& descriptor, deployment::Mode mode)
      : path_(path),
        service_(Text(descriptor, "service_id")),
        descriptor_(Canonical(descriptor)),
        package_(Text(descriptor, "package")),
        manifest_(Text(descriptor, "manifest_sha256")),
        boot_(SystemId("boot_id")),
        mode_(mode),
        parent_(Self()),
        directory_(recovery::StateRoot(path)),
        deployment_(LockAt(directory_.Get(), "deployment.lock", true)),
        instance_(LockAt(directory_.Get(), "guardian.lock", false)),
        outer_(openat(directory_.Get(), "outer-recovery",
                      O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY)),
        writer_(outer_.Get(), "writer.lock") {
    Dedicated();
    deployment::Descriptor(descriptor, service_);
    Check(Empty(), kOwner);
    for (auto file : {"service.json", "writer.lock",
                      "outer-initialization.json", "outer-recovery.json"})
      anchors_.emplace_back(directory_.Get(), file);
    custody_ = Object({{"supervisor", IdentityOf(parent_, boot_)},
                       {"instance_token", String(SystemId("uuid"))},
                       {"tree_scope", String(SystemId("uuid"))}});
    BoundState();
    Check(prctl(PR_GET_CHILD_SUBREAPER, &previous_, 0, 0, 0) == 0 &&
              EnableSubreaper().ok(),
          kOwner);
  }

  ~Owner() {
    // Never signal a live service from teardown. The child holds the same
    // instance lock. Lost original custody leaves unresolved state frozen.
    bool empty = false;
    if (getpid() == parent_.pid && NoChildren(&empty).ok() && empty)
      prctl(PR_SET_CHILD_SUBREAPER, previous_, 0, 0, 0);
  }

  void Local() const {
    int active = 0;
    Dedicated();
    Check(parent_ == Self() &&
              prctl(PR_GET_CHILD_SUBREAPER, &active, 0, 0, 0) == 0 &&
              active == 1,
          kOwner);
  }
  void BoundState() const {
    const auto current = recovery::StateRoot(path_);
    struct stat held {
    }, named{};
    Check(fstat(directory_.Get(), &held) == 0 &&
              fstat(current.Get(), &named) == 0 &&
              held.st_dev == named.st_dev && held.st_ino == named.st_ino,
          kState);
    Check(!fstatat(current.Get(), "deployment.lock", &named,
                   AT_SYMLINK_NOFOLLOW) &&
              profiles::SameFile(Private(deployment_.Get()), named) &&
              !fstatat(current.Get(), "guardian.lock", &named,
                       AT_SYMLINK_NOFOLLOW) &&
              profiles::SameFile(Private(instance_.Get()), named) &&
              !fstatat(current.Get(), "outer-recovery", &named,
                       AT_SYMLINK_NOFOLLOW) &&
              !fstat(outer_.Get(), &held) && named.st_dev == held.st_dev &&
              named.st_ino == held.st_ino,
          kState);
    Check(CheckInheritedLease(instance_.Get(), path_ + "/guardian.lock").ok() &&
              Canonical(ReadPrivate(path_ + "/service.json")) == descriptor_,
          kState);
    writer_.Verify(outer_.Get());
    for (const auto& anchor : anchors_) anchor.Verify(current.Get());
  }
  profiles::Stamp Stamp() const { return {boot_, Now()}; }

  void Activate(uint64_t core, uint64_t outer) {
    Local();
    BoundState();
    Check(mode_ == deployment::Mode::kPublished && !submitted_ &&
              !stop_requested_ && !activated_ && Empty(),
          kOwner);
    deployment::View view(path_, directory_.Get(), service_, package_,
                          manifest_, mode_);
    Journals tx(path_, service_, directory_.Get());
    Observe(tx);
    Check(Integer(tx.Core(), "revision") == core &&
              Integer(tx.Outer(), "revision") == outer &&
              Text(tx.Core(), "desired") == "STOPPED" &&
              Member(tx.Core(), "quarantine").IsNull() &&
              tx.Outer().GetBool("enabled") &&
              !tx.Outer().GetBool("protected") &&
              Member(tx.Outer(), "pending").IsNull(),
          kHistory);
    for (auto role : {"model", "controller", "gateway"})
      Check(Member(Member(tx.Core(), "active"), role).IsNull(), kHistory);
    view.Verify();
    BoundState();
    activated_ = true;
    tx.Activate();
    Observe(tx);
    Check(Text(tx.Core(), "desired") == "RUNNING", kHistory);
  }

  Json Replay() {
    Local();
    BoundState();
    Check(mode_ == deployment::Mode::kPublished && !submitted_ &&
              !stop_requested_ && !activated_ && Empty(),
          kOwner);
    deployment::View view(path_, directory_.Get(), service_, package_,
                          manifest_, mode_);
    view.Verify();
    // Writer acquisition completes a previously staged, verified generation.
    // Never manufacture an operation to discover a missing revision.
    Journals tx(path_, service_, directory_.Get());
    Observe(tx);
    BoundState();
    view.Verify();
    return Object({{"revision", Member(tx.Core(), "revision")},
                   {"outer_revision", Member(tx.Outer(), "revision")},
                   {"desired", Member(tx.Core(), "desired")},
                   {"device_authorized", Boolean(false)},
                   {"model_actions", Boolean(false)}});
  }

  Json Recover(uint64_t core, uint64_t outer, bool resume,
               const std::optional<Json>& domain) {
    Local();
    BoundState();
    Check(mode_ == deployment::Mode::kPublished && !submitted_ &&
              !stop_requested_ && !activated_ && Empty(),
          kOwner);
    deployment::View view(path_, directory_.Get(), service_, package_,
                          manifest_, mode_);
    Journals tx(path_, service_, directory_.Get());
    Observe(tx);
    const auto before = tx.Core();
    const auto policy = tx.Outer();
    Check(Integer(before, "revision") == core &&
              Integer(policy, "revision") == outer,
          kHistory);
    if (resume)
      Check(Text(before, "desired") == "RUNNING" &&
                Member(before, "quarantine").IsNull() &&
                policy.GetBool("enabled") && !policy.GetBool("protected"),
            kHistory);
    auto verify = [&] {
      Local();
      BoundState();
      view.Verify();
      Check(Empty() && SystemId("boot_id") == boot_, kCleanup);
      if (domain) resources::Outer(*domain, service_, true);
    };
    verify();
    const auto& pending = Member(policy, "pending");
    const bool prior_boot =
        !pending.IsNull() && Text(pending, "boot_id") != boot_;
    uint64_t retired = 0;
    if (!pending.IsNull()) {
      Check(Text(pending, "manifest_sha256") == manifest_ &&
                pending.Has("resource") == domain.has_value() &&
                (prior_boot || domain),
            kHistory);
      const auto& checkpoint = Member(pending, "cleanup");
      const auto ticket = Member(pending, "ticket");
      if (prior_boot &&
          (checkpoint.IsNull() || Text(checkpoint, "boot_id") != boot_)) {
        const auto op =
            checkpoint.IsNull() ? "prepare_reboot" : "advance_reboot";
        auto args = Object({{"ticket", ticket}, {"core", before}});
        if (domain) {
          if (!checkpoint.IsNull())
            resources::Successor(Member(checkpoint, "resource"), *domain,
                                 boot_);
          args.object.emplace_back("resource", *domain);
        }
        tx.Update(Change(policy, op, args, Stamp()));
        Observe(tx);
      }
      // Neither an empty PID lookup nor a new owner lock proves cleanup.
      auto check = [&] {
        verify();
        const auto& current = Member(tx.Outer(), "pending");
        Check(Text(current, "ticket") == Text(pending, "ticket"), kHistory);
        if (prior_boot)
          VerifyCheckpoint(tx.Core(), current, boot_, domain);
        else
          CheckSameBoot(tx.Core(), current, *domain);
      };
      for (auto role : {"model", "controller", "gateway"}) {
        check();
        const auto& slot = Member(Member(tx.Core(), "active"), role);
        if (slot.IsNull()) continue;
        const auto id = Text(slot, "ticket");
        tx.Retire(role, id);
        Observe(tx);
        ++retired;
      }
      check();
    }
    for (auto role : {"model", "controller", "gateway"})
      Check(Member(Member(tx.Core(), "active"), role).IsNull(), kHistory);
    for (auto field : {"desired", "quarantine", "generations", "failures",
                       "not_before", "circuit_until"})
      Check(Canonical(Member(before, field)) ==
                Canonical(Member(tx.Core(), field)),
            kHistory);
    if (!pending.IsNull()) {
      verify();
      tx.Update(Change(tx.Outer(), "retired",
                       Object({{"ticket", Member(pending, "ticket")},
                               {"verified", Boolean(true)}}),
                       Stamp()));
      Observe(tx);
    }
    verify();
    Check(Member(tx.Outer(), "pending").IsNull(), kHistory);
    activated_ = resume;
    return Object({{"previous_boot", Boolean(prior_boot)},
                   {"retired", Unsigned(retired)},
                   {"desired", Member(tx.Core(), "desired")},
                   {"revision", Member(tx.Core(), "revision")},
                   {"outer_revision", Member(tx.Outer(), "revision")},
                   {"device_authorized", Boolean(false)},
                   {"model_actions", Boolean(false)}});
  }

  std::string Start(uint64_t expected, int lease, uint64_t* deferred_revision,
                    const Json* resource, const BeforeCharge& before_charge) {
    Local();
    if (stop_requested_) return "operator_intent";
    BoundState();
    Check(!submitted_ && Empty(), kOwner);
    deployment::View view(path_, directory_.Get(), service_, package_,
                          manifest_, mode_);
    Journals tx(path_, service_, directory_.Get());
    Observe(tx);
    Check(Integer(tx.Outer(), "revision") == expected, kHistory);
    auto args = Object({{"core", tx.Core()},
                        {"ticket", String(SystemId("uuid"))},
                        {"manifest_sha256", String(manifest_)},
                        {"cleanup_verified", Boolean(true)},
                        {"identity_valid", Boolean(true)},
                        {"custody", custody_}});
    if (resource) {
      resources::Outer(*resource, service_, true);
      args.object.emplace_back("resource", *resource);
    }
    const auto request = Change(tx.Outer(), "request", args, Stamp());
    const auto& result = Member(Member(request, "last"), "result");
    if (!result.GetBool("allowed")) {
      // Logical time does not advance across boots. Persist the new clock
      // once, otherwise every poll sees the same unexpired old cooldown.
      const bool anchor = Text(result, "reason") == "cooldown" &&
                          Text(Member(tx.Outer(), "clock"), "boot_id") != boot_;
      if (anchor ||
          request.GetBool("protected") != tx.Outer().GetBool("protected")) {
        view.Verify();
        BoundState();
        tx.Update(request);
        outer_history_.Observe(tx.Outer());
        if (deferred_revision)
          *deferred_revision = Integer(tx.Outer(), "revision");
      }
      return Text(result, "reason");
    }
    if (before_charge && !before_charge()) return "stop_requested";
    int pair[2];
    Check(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
          kOwner);
    channel_.Reset(pair[0]);
    OwnedFd child(pair[1]);
    attempt_ = Member(request, "pending");
    minimum_revision_ = Integer(request, "revision");
    view.Verify();
    if (resource) resources::Outer(*resource, service_, true);
    submitted_ = true;
    tx.Update(request);
    outer_history_.Observe(tx.Outer());
    Local();
    view.Verify();
    BoundState();
    Check(Empty() &&
              Canonical(Member(tx.Outer(), "pending")) == Canonical(attempt_) &&
              Digest(Canonical(tx.Core())) == Text(attempt_, "core_sha256"),
          kHistory);
    // Only our own executable can receive this launch. It must wait for
    // bootstrap via the private channel until both journals are released.
    std::vector<std::string> command{"/proc/self/exe", "--managed-root",
                                     std::to_string(instance_.Get()),
                                     std::to_string(child.Get())};
    std::vector<int> pass{instance_.Get(), child.Get()};
    if (lease >= 3) {
      command.push_back(std::to_string(lease));
      pass.push_back(lease);
    }
    const auto status = SpawnProcess(command, {}, pass, &root_);
    if (!status.ok()) {
      // SpawnProcess signals its newly forked child on pin failure. We
      // still own that unreaped child and must wait for its actual exit.
      unpinned_ = root_.identity.pid > 0 && root_.pidfd.Get() < 0;
      channel_.Reset();
      throw DispatchFailed();
    }
    try {
      const auto spawned =
          Change(tx.Outer(), "spawned",
                 Object({{"ticket", Member(attempt_, "ticket")},
                         {"owner", IdentityOf(root_.identity, boot_)}}),
                 Stamp());
      tx.Update(spawned);
      outer_history_.Observe(tx.Outer());
      minimum_revision_ = Integer(spawned, "revision");
      recorded_ = true;
    } catch (...) {
      // There is a live, owned child. Never retry the dispatch or signal
      // the root merely because a journal acknowledgement was lost.
    }
    return {};
  }

  bool Exited() {
    Local();
    if (unpinned_) {
      if (exited_) return true;
      int status = 0;
      const auto child = waitpid(root_.identity.pid, &status, WNOHANG);
      if (!child || (child < 0 && errno == EINTR)) return false;
      Check(child == root_.identity.pid &&
                (WIFEXITED(status) || WIFSIGNALED(status)),
            kCleanup);
      exited_ = true;
      return true;
    }
    Check(root_.pidfd.Get() >= 0, kOwner);
    if (!exited_)
      Check(ReapProcess(root_.pidfd.Get(), &exited_, &code_).ok(), kCleanup);
    return exited_;
  }
  bool RequestStop() {
    stop_requested_ = true;
    Local();
    if (root_.identity.pid > 0 && !Exited()) {
      if (!unpinned_ && !stop_sent_) {
        Check(SignalProcess(root_.pidfd.Get(), SIGTERM).ok(), kOwner);
        stop_sent_ = true;
      }
      return false;
    }
    // The Guardian usually persists STOPPED itself. If it died first or
    // the operator stopped during cooldown, use the same fenced writer.
    // A busy writer or an unconfirmed rename leaves the latch set. Never
    // wait on another writer or interpret an exception as a successful stop.
    BoundState();
    recovery::Writer writer(path_, service_, directory_.Get(),
                            recovery::RecoveryMode::kExistingManaged);
    const auto& core = writer.ManagedSnapshot();
    if (submitted_) NoRegression(core, attempt_);
    core_history_.Observe(core);
    BoundState();
    if (Text(core, "desired") != "STOPPED") {
      writer.Transact(
          Object({{"id", String(SystemId("uuid"))},
                  {"expected_revision", Member(core, "revision")},
                  {"operation", String("desired")},
                  {"args", Object({{"state", String("STOPPED")}})}}),
          Stamp());
    }
    BoundState();
    Check(Text(writer.ManagedSnapshot(), "desired") == "STOPPED", kHistory);
    core_history_.Observe(writer.ManagedSnapshot());
    return true;
  }

  bool Reap() {
    Check(adopted_ <= kLimit, kCleanup);
    for (size_t i = 0; i < kLimit; ++i) {
      int status = 0;
      const auto pid = waitpid(-1, &status, WNOHANG);
      if (pid < 0 && errno == EINTR) continue;
      if (pid < 0) {
        Check(errno == ECHILD, kCleanup);
        return Empty();
      }
      if (!pid) return false;
      Check(++adopted_ <= kLimit, kCleanup);
    }
    return Empty();
  }

  void Signal(int signum) {
    for (const auto& id : DirectChildren(parent_.pid)) {
      const auto key = std::make_tuple(id.pid, id.start_ticks, signum);
      if (sent_.contains(key)) continue;
      OwnedFd fd;
      ProcessRecord verified;
      // A disappearing record is never proof of cleanup. Retry the
      // nonblocking reap before considering any more candidates.
      if (!OpenProcess(id, &fd).ok() || !ReadProcess(id.pid, &verified).ok())
        continue;
      Check(verified.identity == id && verified.parent == parent_.pid &&
                sent_.size() < 2 * kLimit &&
                SignalProcess(fd.Get(), signum).ok(),
            kCleanup);
      sent_.insert(key);
    }
  }
  bool Drain(uint64_t term, uint64_t kill) {
    Check(term <= 30'000'000'000 && kill && kill <= 5'000'000'000 && Exited(),
          kCleanup);
    if (Reap()) {
      drained_ = true;
      return true;
    }
    const auto now = Now();
    if (!since_) {
      since_ = now;
      term_ = term;
      kill_ = kill;
    }
    Check(term == term_ && kill == kill_ && now >= since_ &&
              now - since_ < term_ + kill_,
          kCleanup);
    Signal(now - since_ < term_ ? SIGTERM : SIGKILL);
    return false;
  }

  void Continuous(const Json& policy) const {
    Local();
    BoundState();
    Check(Empty() && submitted_ &&
              ((drained_ && exited_) || root_.identity.pid < 0),
          kCleanup);
    if (auto* binding = attempt_.Find("resource"))
      resources::Outer(*binding, service_, false);
    const auto& pending = Member(policy, "pending");
    Check(Integer(policy, "total") == Integer(attempt_, "serial") &&
              Integer(policy, "revision") >= minimum_revision_,
          kHistory);
    if (pending.IsNull()) {
      Check(retiring_, kHistory);
      return;
    }
    Check(!recorded_ || !Member(pending, "owner").IsNull(), kHistory);
    auto expected = attempt_;
    if (!Member(pending, "owner").IsNull()) {
      Check(exited_, kHistory);
      for (auto& [key, value] : expected.object)
        if (key == "owner") value = IdentityOf(root_.identity, boot_);
    }
    Check(Canonical(expected) == Canonical(pending), kHistory);
  }

  // Record the outer snapshot before opening the core writer. A stale
  // caller, contention or a mismatch must not erase a verified stop or
  // disable. Mutations still require both original locks and snapshots.
  void Observe(Journals& tx) {
    auto core = [&] {
      if (submitted_) NoRegression(tx.Core(), attempt_);
      core_history_.Observe(tx.Core());
    };
    try {
      if (submitted_) Continuous(tx.Outer());
      outer_history_.Observe(tx.Outer());
    } catch (...) {
      core();
      throw;
    }
    core();
  }

  Json Reconcile(bool bootstrap_sent) {
    Local();
    BoundState();
    Check(submitted_ && Empty() &&
              ((exited_ && drained_) || root_.identity.pid < 0),
          kCleanup);
    if (stop_requested_) Check(RequestStop(), kHistory);
    deployment::View view(path_, directory_.Get(), service_, package_,
                          manifest_, mode_);
    Journals tx(path_, service_, directory_.Get());
    Observe(tx);
    const auto before = tx.Core();
    Check(!stop_requested_ || Text(before, "desired") == "STOPPED", kHistory);
    if (!bootstrap_sent || root_.identity.pid < 0 || unpinned_) {
      // A pinned child with no bootstrap has no more authority than a
      // failed fork. Even retired new generations would be unexplained.
      Check(Canonical(Member(before, "generations")) ==
                Canonical(Member(attempt_, "core_generations")),
            kHistory);
    }
    const bool already = Member(tx.Outer(), "pending").IsNull();
    uint64_t retired = 0;
    for (auto role : {"model", "controller", "gateway"}) {
      const auto& slot = Member(Member(before, "active"), role);
      if (slot.IsNull()) continue;
      Check(exited_ && !already, kHistory);
      Continuous(tx.Outer());
      view.Verify();
      tx.Retire(role, Text(slot, "ticket"));
      core_history_.Observe(tx.Core());
      ++retired;
    }
    const auto& after = tx.Core();
    for (auto role : {"model", "controller", "gateway"})
      Check(Member(Member(after, "active"), role).IsNull(), kHistory);
    for (auto field : {"desired", "quarantine", "generations", "failures",
                       "not_before", "circuit_until"})
      Check(Canonical(Member(before, field)) == Canonical(Member(after, field)),
            kHistory);
    Continuous(tx.Outer());
    if (!already) {
      view.Verify();
      retiring_ = true;
      tx.Update(Change(tx.Outer(), "retired",
                       Object({{"ticket", Member(attempt_, "ticket")},
                               {"verified", Boolean(true)}}),
                       Stamp()));
    }
    outer_history_.Observe(tx.Outer());
    Continuous(tx.Outer());
    view.Verify();
    retired_ = true;
    return Object({{"already_retired", Boolean(already)},
                   {"retired", Unsigned(retired)},
                   {"adopted", Unsigned(adopted_)},
                   {"kernel_echild", Boolean(true)},
                   {"root_exited", Boolean(exited_)},
                   {"model_actions", Boolean(false)},
                   {"device_authorized", Boolean(false)}});
  }

  void Rearm(uint64_t expected) {
    Local();
    Check(!stop_requested_ && retired_ && Empty(), kCleanup);
    BoundState();
    deployment::View view(path_, directory_.Get(), service_, package_,
                          manifest_, mode_);
    Journals tx(path_, service_, directory_.Get());
    Observe(tx);
    const auto& policy = tx.Outer();
    const auto& core = tx.Core();
    Check(Integer(policy, "revision") == expected &&
              Member(policy, "pending").IsNull() && policy.GetBool("enabled") &&
              !policy.GetBool("protected"),
          kHistory);
    Check(Text(core, "desired") == "RUNNING" &&
              Member(core, "quarantine").IsNull(),
          kHistory);
    for (auto role : {"controller", "model", "gateway"})
      Check(Member(Member(core, "active"), role).IsNull(), kHistory);
    auto next = Object({{"supervisor", Member(custody_, "supervisor")},
                        {"instance_token", Member(custody_, "instance_token")},
                        {"tree_scope", String(SystemId("uuid"))}});
    view.Verify();
    Continuous(tx.Outer());
    channel_.Reset();
    root_ = ChildProcess{};
    custody_ = std::move(next);
    attempt_ = Json{};
    submitted_ = recorded_ = exited_ = drained_ = false;
    retiring_ = retired_ = unpinned_ = false;
    minimum_revision_ = since_ = term_ = kill_ = adopted_ = 0;
    sent_.clear();
    code_ = 0;
  }

  bool activated_ = false;
  const std::string path_, service_, descriptor_, package_, manifest_, boot_;
  const deployment::Mode mode_;
  const ProcessIdentity parent_;
  OwnedFd directory_, deployment_, instance_, outer_, channel_;
  Anchor writer_;
  std::vector<Anchor> anchors_;
  int previous_ = 0, code_ = 0;
  ChildProcess root_;
  History core_history_, outer_history_;
  Json custody_, attempt_;
  bool submitted_ = false, recorded_ = false, exited_ = false, drained_ = false,
       stop_sent_ = false, retiring_ = false, unpinned_ = false,
       stop_requested_ = false, retired_ = false;
  uint64_t minimum_revision_ = 0;
  uint64_t since_ = 0, term_ = 0, kill_ = 0, adopted_ = 0;
  std::set<std::tuple<pid_t, uint64_t, int>> sent_;
};

Tree::Tree(const std::string& path, const Json& descriptor,
           deployment::Mode mode)
    : owner_(std::make_unique<Owner>(path, descriptor, mode)) {}
Tree::~Tree() = default;
void Tree::Activate(uint64_t core, uint64_t outer) {
  owner_->Activate(core, outer);
}
Json Tree::Replay() { return owner_->Replay(); }
Json Tree::Recover(uint64_t core, uint64_t outer, bool resume,
                   const std::optional<Json>& domain) {
  return owner_->Recover(core, outer, resume, domain);
}
Json Tree::VerifyChild(const std::string& path, const std::string& service,
                       int root, ProcessIdentity parent,
                       const std::string& manifest) {
  Journals tx(path, service, root);
  const auto& pending = Member(tx.Outer(), "pending");
  const auto& custody = Member(pending, "custody");
  const auto boot = SystemId("boot_id");
  Check(tx.Outer().GetBool("enabled") && !tx.Outer().GetBool("protected") &&
            Text(pending, "boot_id") == boot &&
            Text(pending, "manifest_sha256") == manifest &&
            Canonical(Member(pending, "owner")) ==
                Canonical(IdentityOf(Self(), boot)) &&
            Canonical(Member(custody, "supervisor")) ==
                Canonical(IdentityOf(parent, boot)) &&
            Text(tx.Core(), "desired") == "RUNNING" &&
            Digest(Canonical(tx.Core())) == Text(pending, "core_sha256"),
        kHistory);
  if (const auto* resource = pending.Find("resource")) return *resource;
  return {};
}
std::string Tree::Start(uint64_t expected, int lease,
                        uint64_t* deferred_revision, const Json* resource,
                        const BeforeCharge& before_charge) {
  return owner_->Start(expected, lease, deferred_revision, resource,
                       before_charge);
}
int Tree::Channel() const { return owner_->channel_.Get(); }
ProcessIdentity Tree::Identity() const { return owner_->root_.identity; }
bool Tree::Recorded() const { return owner_->recorded_; }
bool Tree::Exited() { return owner_->Exited(); }
bool Tree::RequestStop() { return owner_->RequestStop(); }
void Tree::Rearm(uint64_t expected) { owner_->Rearm(expected); }
bool Tree::Drain(uint64_t term, uint64_t kill) {
  return owner_->Drain(term, kill);
}
Tree::Cleanup Tree::PollDrain(bool stop, uint64_t term, uint64_t kill) {
  bool persisted = !stop;
  if (stop) {
    try {
      persisted = RequestStop();
    } catch (const std::exception&) {
      // The stop is latched. Keep reaping even if the writer is busy.
    }
  }
  try {
    const bool empty = Drain(term, kill);
    if (persisted) return empty ? Cleanup::kConfirmed : Cleanup::kPending;
  } catch (const std::exception&) {
    // Drain checks ECHILD before the deadline. A late exit can still be
    // confirmed, without issuing more signals or resetting the budget.
  }
  return Cleanup::kProtected;
}
Tree::Cleanup Tree::PollRetire(bool stop, bool bootstrap_sent) {
  stop |= owner_->stop_requested_;
  if (Identity().pid > 0) {
    const auto result = PollDrain(stop);
    if (result != Cleanup::kConfirmed) return result;
  } else if (stop) {
    // No child can complete this stop. Keep the original writer authority
    // through a failed sync or rename, including a lost acknowledgement.
    try {
      if (!RequestStop()) return Cleanup::kProtected;
    } catch (const std::exception&) {
      return Cleanup::kProtected;
    }
  }
  try {
    Reconcile(bootstrap_sent);
    return Cleanup::kConfirmed;
  } catch (const recovery::JournalBusy&) {
    return Cleanup::kProtected;
  }
}
Json Tree::Reconcile(bool bootstrap_sent) {
  return owner_->Reconcile(bootstrap_sent);
}
}  // namespace q4t::service::native::outer
