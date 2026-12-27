// Existing managed installations only. Never create a missing identity or
// replace uncertain history with an empty budget.
#include "native_recovery.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <cerrno>
#include <filesystem>

#include "native_access.h"

namespace q4t::service::native::recovery {
namespace {
using profiles::Canonical;
using profiles::Member;
using profiles::SameFile;
using profiles::Sha;
using w::Boolean;
using w::HasKeys;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kLock = "writer.lock";
constexpr auto kHead = "ledger.json";
constexpr auto kNext = "ledger.pending";
constexpr auto kFence = "ledger.contract.pending";
constexpr auto kContract = "q4t-service-state-v2";
constexpr auto kInvalid = "invalid managed recovery store";
constexpr auto kChanged = "managed recovery identity changed";
constexpr auto kSync = "managed recovery commit failed";
constexpr int kFlags = O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC;
constexpr off_t kLimit = 65536 + 1024;

struct stat Private(int fd, bool dir = false) {
  struct stat st {};
  Check(fd >= 0 && fstat(fd, &st) == 0 && st.st_uid == geteuid() &&
            (dir ? S_ISDIR(st.st_mode) && (st.st_mode & 07777) == 0700
                 : S_ISREG(st.st_mode) && st.st_nlink == 1 &&
                       (st.st_mode & 07777) == 0600),
        kInvalid);
  return st;
}
bool Same(const struct stat& a, const struct stat& b) {
  return a.st_dev == b.st_dev && a.st_ino == b.st_ino;
}
}  // namespace

OwnedFd StateRoot(const std::string& path) {
  const std::filesystem::path p(path);
  Check(p.is_absolute() && path.size() <= 4096 &&
            path.find('\0') == std::string::npos && !p.filename().empty() &&
            path == p.lexically_normal().string(),
        kInvalid);
  // Traversal permission on ancestors is sufficient.
  OwnedFd dir(open("/", O_PATH | O_DIRECTORY | O_CLOEXEC));
  for (const auto& part : p.relative_path()) {
    dir.Reset(openat(dir.Get(), part.c_str(),
                     O_PATH | O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC));
    Check(dir.Get() >= 0, kInvalid);
  }
  OwnedFd result(openat(dir.Get(), ".", O_RDONLY | O_DIRECTORY | kFlags));
  Private(result.Get(), true);
  return result;
}

namespace {
std::string Bytes(int fd, struct stat& info) {
  info = Private(fd);
  Check(info.st_size >= 0 && info.st_size <= kLimit, kInvalid);
  std::string bytes(info.st_size, '\0');
  for (size_t pos = 0; pos < bytes.size();) {
    const auto n = pread(fd, bytes.data() + pos, bytes.size() - pos, pos);
    if (n < 0 && errno == EINTR) continue;
    Check(n > 0, kChanged);
    pos += n;
  }
  Check(SameFile(info, Private(fd)), kChanged);
  return bytes;
}
Json Decode(const std::string& bytes) {
  Json j;
  Check(w::Parse(bytes, &j).ok(), kInvalid);
  return j;
}
void Write(int fd, const std::string& bytes, size_t pos = 0) {
  Check(bytes.size() <= kLimit, kInvalid);
  while (pos < bytes.size()) {
    const auto n = pwrite(fd, bytes.data() + pos, bytes.size() - pos, pos);
    if (n < 0 && errno == EINTR) continue;
    Check(n > 0, kSync);
    pos += n;
  }
  Check(fsync(fd) == 0, kSync);
}

const Json& State(const Json& head) { return Member(head, "state"); }
void CheckFirst(const Json& s) {
  Check(!Integer(s, "revision") && Text(s, "desired") == "STOPPED" &&
            !Integer(Member(s, "clock"), "logical_ns") &&
            Member(s, "quarantine").IsNull() &&
            Member(s, "failures").array.empty(),
        kInvalid);
  for (auto role : {"controller", "model", "gateway"}) {
    Check(!Integer(Member(s, "generations"), role) &&
              !Integer(Member(s, "circuit_until"), role) &&
              !Integer(Member(s, "not_before"), role) &&
              Member(Member(s, "attempts"), role).array.empty(),
          kInvalid);
  }
}

class Locked {
 public:
  Locked(const std::string& path, const std::string& id, bool writer,
         int pinned_root, RecoveryMode mode = RecoveryMode::kRestore)
      : path_(path),
        id_(id),
        root_(StateRoot(path)),
        dir_(root_.Get()),
        lock_(openat(dir_, kLock, O_RDONLY | kFlags)) {
    if (pinned_root >= 0)
      Check(Same(Private(dir_, true), Private(pinned_root, true)), kChanged);
    Private(lock_.Get());
    constexpr auto kLockError = "managed recovery identity invalid or writer busy";
    Check(AccessUuid(id), kLockError);
    if (flock(lock_.Get(), (writer ? LOCK_EX : LOCK_SH) | LOCK_NB)) {
      if (errno == EWOULDBLOCK) throw JournalBusy(kLockError);
      throw std::runtime_error(kLockError);
    }
    const auto marker = Decode(Bytes(lock_.Get(), marker_));
    Check(HasKeys(marker, {"version", "service_id"}) &&
              Integer(marker, "version") == 1 &&
              Text(marker, "service_id") == id,
          kInvalid);
    Bound();
    const bool pending = Exists(kNext);
    const bool fence = Exists(kFence);
    Check(!(pending && fence) && (writer || (!pending && !fence)),
          "managed recovery requires reconciliation");
    if (Exists(kHead)) {
      head_ = Envelope(kHead, current_, writer);
    } else {
      Check(pending, kInvalid);
    }
    // A stop command can finish a pending v2 transaction. It cannot
    // initialize or migrate a legacy store even when the next file parses.
    if (mode == RecoveryMode::kCleanManaged)
      Check(!pending, "managed recovery requires reconciliation");
    if (mode != RecoveryMode::kRestore)
      Check(writer && !head_.IsNull() && Fenced() && !fence,
            "managed operation requires an existing v2 ledger");
    if (fence) CompleteFence();
    if (pending) {
      struct stat st {};
      const auto next = Envelope(kNext, st, true);
      if (head_.IsNull()) {
        CheckFirst(State(next));
      } else {
        Check(
            (!head_.Has("service_contract") || next.Has("service_contract")) &&
                Integer(State(next), "revision") ==
                    Integer(State(head_), "revision") + 1 &&
                Sha(next, "previous_sha256") == Sha(head_, "sha256"),
            kInvalid);
      }
      Publish(kNext, next, st);
    }
    if (writer) Check(fsync(dir_) == 0, kSync);
    Current();
  }

  const Json& Snapshot() const { return State(head_); }
  bool Fenced() const { return head_.Has("service_contract"); }
  const Json& ManagedSnapshot() const {
    Current();
    Check(!frozen_ && Fenced(), "managed recovery requires service contract v2");
    return Snapshot();
  }

  Json Transact(const Json& request, const profiles::Stamp& stamp) {
    Check(!frozen_, "managed writer frozen");
    auto state = Transition(Snapshot(), request, stamp);
    const auto receipt = Member(Member(state, "last"), "reply");
    Current();
    if (Integer(state, "revision") == Integer(Snapshot(), "revision"))
      return receipt;
    auto next = Object({{"state", state},
                        {"sha256", String(Digest(Canonical(state)))},
                        {"previous_sha256", Member(head_, "sha256")}});
    if (Fenced())
      next.object.emplace_back("service_contract", String(kContract));
    const auto bytes = Canonical(next);
    frozen_ = true;
    OwnedFd file(
        openat(dir_, kNext, O_WRONLY | O_EXCL | O_CREAT | kFlags, 0600));
    Private(file.Get());
    Write(file.Get(), bytes);
    Publish(kNext, next, Private(file.Get()));
    frozen_ = false;
    return receipt;
  }

 private:
  bool Exists(const char* name) const {
    struct stat st {};
    if (fstatat(dir_, name, &st, AT_SYMLINK_NOFOLLOW) == 0) return true;
    Check(errno == ENOENT, kInvalid);
    return false;
  }
  void Named(const char* name, const struct stat& expected) const {
    struct stat current {};
    Check(fstatat(dir_, name, &current, AT_SYMLINK_NOFOLLOW) == 0 &&
              SameFile(expected, current),
          kChanged);
  }
  void Bound() const {
    const auto dir = StateRoot(path_);
    Check(Same(Private(dir.Get(), true), Private(dir_, true)) &&
              SameFile(marker_, Private(lock_.Get())),
          kChanged);
    Named(kLock, marker_);
  }
  void Current() const {
    Bound();
    Named(kHead, current_);
    Check(!Exists(kFence) && !Exists(kNext), kChanged);
  }
  Json Envelope(const char* name, struct stat& st, bool sync) const {
    OwnedFd fd(openat(dir_, name, O_RDONLY | kFlags));
    const auto value = Decode(Bytes(fd.Get(), st));
    if (sync) Check(fsync(fd.Get()) == 0, kSync);
    Named(name, st);
    Check(HasKeys(value, {"state", "sha256", "previous_sha256"}) ||
              (HasKeys(value, {"state", "sha256", "previous_sha256",
                               "service_contract"}) &&
               Text(value, "service_contract") == kContract),
          kInvalid);
    const auto& s = State(value);
    Validate(s, id_);
    Check(Sha(value, "sha256") == Digest(Canonical(s)), kInvalid);
    if (Integer(s, "revision")) {
      Sha(value, "previous_sha256");
    } else {
      Check(Member(value, "previous_sha256").IsNull(), kInvalid);
    }
    return value;
  }
  void CompleteFence() {
    // Only this metadata-only upgrade may be resumed from a short prefix.
    // A partial grant transaction must remain frozen.
    Json next = head_;
    if (!Fenced())
      next.object.emplace_back("service_contract", String(kContract));
    const auto raw = Canonical(next);
    OwnedFd fd(openat(dir_, kFence, O_RDWR | kFlags));
    struct stat st {};
    const auto partial = Bytes(fd.Get(), st);
    Check(raw.starts_with(partial), kInvalid);
    Bound();
    Named(kHead, current_);
    Named(kFence, st);
    Write(fd.Get(), raw, partial.size());
    Publish(kFence, next, Private(fd.Get()));
  }
  void Publish(const char* name, const Json& next, const struct stat& file) {
    struct stat before {};
    const auto bytes = Canonical(next);
    Check(Canonical(Envelope(name, before, true)) == bytes &&
              SameFile(file, before),
          kChanged);
    Bound();
    if (head_.IsNull())
      Check(!Exists(kHead), kChanged);
    else
      Named(kHead, current_);
    Check(!Exists(std::string_view(name) == kNext ? kFence : kNext), kChanged);
    Named(name, before);
    Check(renameat(dir_, name, dir_, kHead) == 0 && fsync(dir_) == 0, kSync);
    head_ = Envelope(kHead, current_, true);
    Check(Same(before, current_) && Canonical(head_) == bytes, kChanged);
    Current();
  }
  std::string path_, id_;
  OwnedFd root_;
  int dir_;
  OwnedFd lock_;
  struct stat marker_ {
  }, current_{};
  Json head_;
  bool frozen_ = false;
};
}  // namespace

class Writer::Store : public Locked {
 public:
  Store(const std::string& path, const std::string& id, int pinned_root,
        RecoveryMode mode)
      : Locked(path, id, true, pinned_root, mode) {}
};
Writer::Writer(const std::string& path, const std::string& service,
               int pinned_root, RecoveryMode mode)
    : store_(std::make_unique<Store>(path, service, pinned_root, mode)) {}
Writer::~Writer() = default;
const Json& Writer::Snapshot() const { return store_->Snapshot(); }
const Json& Writer::ManagedSnapshot() const {
  return store_->ManagedSnapshot();
}
Json Writer::Transact(const Json& request, const profiles::Stamp& stamp) {
  return store_->Transact(request, stamp);
}

Json Inspect(const std::string& path, const std::string& service,
             int pinned_root) {
  Locked store(path, service, false, pinned_root);
  const auto& s = store.Snapshot();
  auto roles = Object({});
  for (auto key : {"controller", "model", "gateway"}) {
    const auto& slot = Member(Member(s, "active"), key);
    roles.object.emplace_back(
        key,
        Object({{"generation", Member(Member(s, "generations"), key)},
                {"active", Boolean(!slot.IsNull())},
                {"attempts_retained",
                 Unsigned(Member(Member(s, "attempts"), key).array.size())}}));
  }
  return Object(
      {{"policy", Member(s, "policy")},
       {"revision", Member(s, "revision")},
       {"service_contract_v2", Boolean(store.Fenced())},
       {"desired", Member(s, "desired")},
       {"quarantine", Member(s, "quarantine")},
       {"failures_retained", Unsigned(Member(s, "failures").array.size())},
       {"roles", roles}});
}
}  // namespace q4t::service::native::recovery
