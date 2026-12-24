#include "native_selection.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <cerrno>
#include <set>

#include "native_access.h"

namespace q4t::service::native::profiles {
namespace {
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kMarker = "profile-selection.json";
constexpr auto kDirectory = "profile-selection";
constexpr auto kWriter = "writer.lock";
constexpr auto kCurrent = "policy.json";
constexpr auto kPending = "policy.pending";
constexpr auto kBinding = "q4t-profile-selection-binding-v1";
constexpr auto kStore = "q4t-profile-selection-store-v1";
constexpr auto kInvalid = "invalid recovery journal";
constexpr auto kChanged = "recovery journal changed";
constexpr auto kSync = "recovery journal sync failed";
constexpr auto kConflict = "recovery receipt conflict";
constexpr size_t kReceipts = 128;
constexpr auto kRead = O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_RDONLY;

struct stat Private(int fd, bool directory) {
  struct stat st {};
  Check(fd >= 0 && fstat(fd, &st) == 0 && st.st_uid == geteuid() &&
            (directory ? S_ISDIR(st.st_mode) && (st.st_mode & 07777) == 0700
                       : S_ISREG(st.st_mode) && st.st_nlink == 1 &&
                             (st.st_mode & 07777) == 0600),
        kInvalid);
  return st;
}

bool SameNode(const struct stat& a, const struct stat& b) {
  return a.st_dev == b.st_dev && a.st_ino == b.st_ino;
}

void CheckName(int parent, const char* name, const struct stat& before) {
  struct stat after {};
  Check(fstatat(parent, name, &after, AT_SYMLINK_NOFOLLOW) == 0 &&
            SameFile(before, after),
        kChanged);
}

Json Read(int parent, const char* name, bool sync = false,
          struct stat* identity = nullptr) {
  OwnedFd fd(openat(parent, name, kRead));
  const auto st = Private(fd.Get(), false);
  const auto limit = std::string_view(name) == kMarker ? 1024 : w::kMaxFrame;
  Check(st.st_size > 0 && static_cast<size_t>(st.st_size) <= limit, kInvalid);
  std::string bytes(st.st_size, '\0');
  for (size_t offset = 0; offset < bytes.size();) {
    const auto n = read(fd.Get(), bytes.data() + offset, bytes.size() - offset);
    if (n < 0 && errno == EINTR) continue;
    Check(n > 0, kChanged);
    offset += n;
  }
  if (sync) Check(fsync(fd.Get()) == 0, kSync);
  Check(SameFile(st, Private(fd.Get(), false)), kChanged);
  CheckName(parent, name, st);
  Json value;
  Check(w::Parse(bytes, &value).ok(), kInvalid);
  if (identity) *identity = st;
  return value;
}

const Json& PolicyOf(const Json& head) {
  return Member(Member(head, "state"), "policy");
}
const Json& Receipts(const Json& head) {
  return Member(Member(head, "state"), "receipts");
}
std::string Fingerprint(uint64_t revision, const Json& policy) {
  return Digest(Canonical(
      Object({{"expected_revision", Unsigned(revision)}, {"policy", policy}})));
}

void ValidateReceipts(const Json& head) {
  const auto& policy = PolicyOf(head);
  const auto revision = Integer(policy, "revision");
  const auto& receipts = Receipts(head);
  Check(receipts.IsArray() && receipts.array.size() <= kReceipts &&
            (revision == 0) == receipts.array.empty(),
        kInvalid);
  uint64_t previous = 0;
  std::set<std::string> ids;
  for (const auto& row : receipts.array) {
    const auto id = Text(row, "id");
    Check(w::HasKeys(row,
                     {"id", "request_sha256", "revision", "policy_sha256"}) &&
              AccessUuid(id) && ids.insert(id).second &&
              Integer(row, "revision") > previous,
          kInvalid);
    Sha(row, "request_sha256");
    Sha(row, "policy_sha256");
    previous = Integer(row, "revision");
  }
  Check(previous == revision &&
            (!revision || Sha(receipts.array.back(), "policy_sha256") ==
                              Digest(Canonical(policy))),
        kInvalid);
}

// Reconstruct the entire next envelope from the existing state. Checking
// only the last revision would allow a changed receipt prefix on recovery.
Json Next(const Json& head, const std::string& id, const Json& candidate) {
  const auto& policy = PolicyOf(head);
  CheckTransition(policy, candidate);
  auto receipts = Receipts(head);
  for (const auto& row : receipts.array)
    Check(Text(row, "id") != id, kConflict);
  if (receipts.array.size() == kReceipts)
    receipts.array.erase(receipts.array.begin());
  receipts.array.push_back(
      Object({{"id", String(id)},
              {"request_sha256",
               String(Fingerprint(Integer(policy, "revision"), candidate))},
              {"revision", Member(candidate, "revision")},
              {"policy_sha256", String(Digest(Canonical(candidate)))}}));
  auto state =
      Object({{"receipts", std::move(receipts)}, {"policy", candidate}});
  return Object({{"format", String(kStore)},
                 {"service_id", Member(head, "service_id")},
                 {"state_identity", Member(head, "state_identity")},
                 {"previous_sha256", Member(head, "sha256")},
                 {"sha256", String(Digest(Canonical(state)))},
                 {"state", state}});
}

// A missing head is never an initialization instruction. The sole writer
// takes the legacy flock for the entire verify, reconcile and commit cycle.
class Store {
 public:
  Store(const Binding& binding, bool writer)
      : binding_(binding),
        root_(Directory(binding.directory)),
        dir_(openat(root_.Get(), kDirectory, kRead | O_DIRECTORY)),
        lock_(openat(dir_.Get(), kWriter, kRead)) {
    Check(AccessUuid(binding.service_id), kInvalid);
    const auto state = Private(root_.Get(), true);
    if (binding.pinned_root >= 0)
      Check(SameNode(state, Private(binding.pinned_root, true)), kChanged);
    Private(dir_.Get(), true);
    Private(lock_.Get(), false);
    Check(flock(lock_.Get(), (writer ? LOCK_EX : LOCK_SH) | LOCK_NB) == 0,
          "recovery journal busy");
    Json identity;
    identity.type = Json::Type::kArray;
    identity.array = {Unsigned(state.st_dev), Unsigned(state.st_ino)};
    identity_ = Canonical(identity);
    Bind(Read(root_.Get(), kMarker, writer, &marker_), kBinding);
    Bind(Read(dir_.Get(), kWriter, false, &writer_), kStore);
    CheckBound();
    head_ = Read(dir_.Get(), kCurrent, writer, &current_);
    ValidateHead(head_);
    struct stat pending {};
    if (fstatat(dir_.Get(), kPending, &pending, AT_SYMLINK_NOFOLLOW) == 0) {
      Check(writer, "recovery journal needs authorized reconciliation");
      auto next = Read(dir_.Get(), kPending);
      ValidateHead(next);
      const auto& receipts = Receipts(next).array;
      Check(!receipts.empty(), kInvalid);
      Publish(Next(head_, Text(receipts.back(), "id"), PolicyOf(next)));
    } else {
      Check(errno == ENOENT, kInvalid);
    }
    if (writer) Check(fsync(dir_.Get()) == 0 && fsync(root_.Get()) == 0, kSync);
    CheckCurrent();
  }

  const Json& Head() const { return head_; }

  void Commit(const Json& request) {
    const auto id = Text(request, "request_id");
    const auto revision = Integer(request, "expected_revision");
    const auto& candidate = Member(request, "candidate");
    Check(AccessUuid(id), kInvalid);
    // An authorized upgrade retains receipts from the previous pair.
    // An exact replay only reads the already verified current state.
    ValidatePolicy(candidate);
    for (const auto& row : Receipts(head_).array) {
      if (Text(row, "id") != id) continue;
      Check(Sha(row, "request_sha256") == Fingerprint(revision, candidate),
            kConflict);
      CheckCurrent();
      return;
    }
    CheckBindings(candidate, binding_.profiles);
    Check(revision == Integer(PolicyOf(head_), "revision"),
          "recovery revision conflict");
    auto next = Next(head_, id, candidate);
    ValidateHead(next);
    const auto bytes = Canonical(next);
    Check(bytes.size() <= w::kMaxFrame, kInvalid);
    CheckCurrent();
    OwnedFd fd(openat(dir_.Get(), kPending,
                      O_WRONLY | O_EXCL | O_CREAT | O_NOFOLLOW | O_CLOEXEC,
                      0600));
    Private(fd.Get(), false);
    for (size_t offset = 0; offset < bytes.size();) {
      const auto n =
          write(fd.Get(), bytes.data() + offset, bytes.size() - offset);
      if (n < 0 && errno == EINTR) continue;
      Check(n > 0, "cannot write recovery journal");
      offset += n;
    }
    Check(fsync(fd.Get()) == 0, kSync);
    CheckName(dir_.Get(), kPending, Private(fd.Get(), false));
    Publish(std::move(next));
  }

 private:
  void Bind(const Json& value, const char* format,
            bool envelope = false) const {
    Check((envelope ||
           w::HasKeys(value, {"format", "service_id", "state_identity"})) &&
              Text(value, "format") == format &&
              Text(value, "service_id") == binding_.service_id &&
              Canonical(Member(value, "state_identity")) == identity_,
          kChanged);
  }
  void CheckBound() const {
    const auto root = Directory(binding_.directory);
    OwnedFd dir(openat(root.Get(), kDirectory, kRead | O_DIRECTORY));
    Check(SameNode(Private(root.Get(), true), Private(root_.Get(), true)) &&
              SameNode(Private(dir.Get(), true), Private(dir_.Get(), true)) &&
              SameFile(writer_, Private(lock_.Get(), false)),
          kChanged);
    CheckName(root_.Get(), kMarker, marker_);
    CheckName(dir_.Get(), kWriter, writer_);
  }
  void CheckCurrent() const {
    CheckBound();
    CheckName(dir_.Get(), kCurrent, current_);
    struct stat unused {};
    Check(fstatat(dir_.Get(), kPending, &unused, AT_SYMLINK_NOFOLLOW) < 0 &&
              errno == ENOENT,
          kChanged);
  }
  void ValidateHead(const Json& head) const {
    Bind(head, kStore, true);
    const auto& state = Member(head, "state");
    Check(w::HasKeys(head, {"format", "service_id", "state_identity",
                            "previous_sha256", "sha256", "state"}) &&
              w::HasKeys(state, {"policy", "receipts"}) &&
              Sha(head, "sha256") == Digest(Canonical(state)),
          kInvalid);
    CheckBindings(PolicyOf(head), binding_.profiles);
    if (Integer(PolicyOf(head), "revision") == 0)
      Check(Member(head, "previous_sha256").IsNull(), kInvalid);
    else
      Sha(head, "previous_sha256");
    ValidateReceipts(head);
  }
  void Publish(Json next) {
    struct stat pending {};
    const auto bytes = Canonical(next);
    Check(Canonical(Read(dir_.Get(), kPending, true, &pending)) == bytes,
          kConflict);
    CheckBound();
    CheckName(dir_.Get(), kCurrent, current_);
    CheckName(dir_.Get(), kPending, pending);
    Check(renameat(dir_.Get(), kPending, dir_.Get(), kCurrent) == 0 &&
              fsync(dir_.Get()) == 0,
          kSync);
    head_ = Read(dir_.Get(), kCurrent, true, &current_);
    Check(SameNode(pending, current_) && Canonical(head_) == bytes, kChanged);
    CheckCurrent();
  }

  const Binding& binding_;
  OwnedFd root_, dir_, lock_;
  struct stat marker_ {
  }, writer_{}, current_{};
  std::string identity_;
  Json head_;
};
}  // namespace

Json Inspect(const Binding& binding) {
  Store store(binding, false);
  const auto& policy = PolicyOf(store.Head());
  return Object(
      {{"format", Member(policy, "format")},
       {"revision", Member(policy, "revision")},
       {"selected", Member(policy, "selected")},
       {"pending", Boolean(!Member(policy, "pending").IsNull())},
       {"launch_profile", String(LaunchProfile(policy))},
       {"switches_retained", Unsigned(Member(policy, "history").array.size())},
       {"receipts", Unsigned(Receipts(store.Head()).array.size())}});
}

Json Execute(const Binding& binding, const Json& request) {
  const auto op = Text(request, "op");
  Check(Integer(request, "sequence") > 0 &&
            ((op == "load" && w::HasKeys(request, {"sequence", "op"})) ||
             (op == "commit" &&
              w::HasKeys(request, {"sequence", "op", "request_id",
                                   "expected_revision", "candidate"}))),
        kInvalid);
  Store store(binding, true);
  if (op == "commit") store.Commit(request);
  return PolicyOf(store.Head());
}
}  // namespace q4t::service::native::profiles
