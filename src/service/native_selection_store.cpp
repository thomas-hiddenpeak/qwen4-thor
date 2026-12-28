#include "native_selection.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <set>

#include "native_access.h"
#include "native_custody_store.h"
#include "native_deployment.h"
#include "native_outer.h"
#include "native_managed_access.h"
#include "native_managed_limits.h"
#include "native_managed_usage.h"
#include "native_managed_version.h"
#include "native_recovery.h"
#include "native_registration.h"

namespace q4t::service::native::profiles {
namespace {
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
// These journals use the same private envelope and 128-receipt history.
// Choose the family in code, never from a file or a caller-supplied path.
enum class Journal { kSelection, kUsage, kLimits, kAccess, kOuter,
                     kDeployment, kPublication, kVersion, kPreview };
struct Family {
  const char* marker;
  const char* directory;
  const char* binding;
  const char* format;
  Journal kind;
  bool Access() const { return kind == Journal::kAccess; }
  bool Limits() const { return kind == Journal::kLimits; }
  bool Usage() const { return kind == Journal::kUsage; }
  bool Outer() const { return kind == Journal::kOuter; }
  bool Version() const { return kind == Journal::kVersion; }
  bool Installed() const {
    return kind == Journal::kDeployment || kind == Journal::kPublication;
  }
  OwnedFd Open(const std::string& path) const {
    return kind == Journal::kSelection || kind == Journal::kPreview
               ? Directory(path) : recovery::StateRoot(path);
  }
};
constexpr Family kProfiles{"profile-selection.json", "profile-selection",
                           "q4t-profile-selection-binding-v1",
                           "q4t-profile-selection-store-v1",
                           Journal::kSelection};
constexpr Family kPreview{kProfiles.marker, kProfiles.directory,
                          kProfiles.binding, kProfiles.format,
                          Journal::kPreview};
constexpr Family kAccess{"client-access.json", "client-access",
                         "q4t-client-access-binding-v1",
                         "q4t-client-access-store-v1", Journal::kAccess};
constexpr Family kLimits{"client-limits.json", "client-limits",
                         "q4t-client-limits-binding-v1",
                         "q4t-client-limits-store-v1", Journal::kLimits};
constexpr Family kUsage{"client-usage.json", "client-usage",
                        "q4t-client-usage-binding-v1",
                        "q4t-client-usage-store-v1", Journal::kUsage};
constexpr Family kOuter{"outer-recovery.json", "outer-recovery",
                        "q4t-outer-recovery-binding-v1",
                        "q4t-outer-recovery-store-v1", Journal::kOuter};
constexpr Family kVersion{"version-selection.json", "version-selection",
                          "q4t-version-selection-binding-v1",
                          "q4t-version-selection-store-v1", Journal::kVersion};
constexpr Family kDeployment{"service-deployment.json", "service-deployment",
                             "q4t-service-deployment-binding-v1",
                             "q4t-service-deployment-store-v1",
                             Journal::kDeployment};
constexpr Family kPublication{"service-publication.json", "service-publication",
                              "q4t-service-publication-binding-v1",
                              "q4t-service-publication-store-v1",
                              Journal::kPublication};
constexpr auto kIntent = "outer-initialization.json";
constexpr auto kWriter = "writer.lock";
constexpr auto kCurrent = "policy.json";
constexpr auto kPending = "policy.pending";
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
          struct stat* identity = nullptr, bool access_head = false) {
  OwnedFd fd(openat(parent, name, kRead));
  const auto st = Private(fd.Get(), false);
  const auto limit = std::string_view(name) == kProfiles.marker ||
                             std::string_view(name) == kUsage.marker ||
                             std::string_view(name) == kLimits.marker ||
                             std::string_view(name) == kAccess.marker ||
                             std::string_view(name) == kOuter.marker ||
                             std::string_view(name) == kVersion.marker ||
                             std::string_view(name) == kDeployment.marker ||
                             std::string_view(name) == kPublication.marker
                         ? 1024
                         : access_head ? ingress::kAccessPolicyBytes : w::kMaxFrame;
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
  if (access_head)
    value = managed_access::Decode(bytes);
  else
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

std::string PolicyDigest(const Family& family, const Json& policy) {
  if (family.Access()) return managed_access::PolicyDigest(policy);
  return family.Limits() ? managed_limits::PolicyDigest(policy)
                         : Digest(Canonical(policy));
}

void ValidateReceipts(const Family& family, const Json& head) {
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
                              PolicyDigest(family, policy)),
        kInvalid);
}

Json Successor(const Family& family, const Json& head, const std::string& id,
               const Json& candidate) {
  const auto& policy = PolicyOf(head);
  Check(AccessUuid(id) &&
            Integer(candidate, "revision") == Integer(policy, "revision") + 1,
        kConflict);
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
              {"policy_sha256", String(PolicyDigest(family, candidate))}}));
  auto state =
      Object({{"receipts", std::move(receipts)}, {"policy", candidate}});
  return Object({{"format", String(family.format)},
                 {"service_id", Member(head, "service_id")},
                 {"state_identity", Member(head, "state_identity")},
                 {"previous_sha256", Member(head, "sha256")},
                 {"sha256", String(Digest(Canonical(state)))},
                 {"state", state}});
}

// Reconstruct the entire next envelope from the existing state. Checking
// only the last revision would allow a changed receipt prefix on recovery.
Json Next(const Family& family, const Json& head, const std::string& id,
          const Json& candidate) {
  const auto& policy = PolicyOf(head);
  if (family.Usage()) {
    managed_usage::CheckTransition(policy, candidate);
    // The original Store.transact also accepts caller-supplied UUIDs.
    // Preserve their exact bytes, history and request fingerprints.
  } else if (family.Access())
    managed_access::CheckTransition(policy, candidate);
  else if (family.Limits())
    managed_limits::CheckTransition(policy, candidate);
  else if (family.Outer())
    outer::CheckTransition(policy, candidate);
  else
    CheckTransition(policy, candidate);
  return Successor(family, head, id, candidate);
}

// A missing head is never an initialization instruction. The sole writer
// takes the legacy flock for the entire verify, reconcile and commit cycle.
class Store {
 public:
  Store(const Binding& binding, bool writer, const Family& family = kProfiles,
        deployment::Hold hold = deployment::Hold::kAll, bool stopped = false)
      : binding_(binding),
        family_(family),
        stopped_(stopped),
        root_(family_.Open(binding.directory)),
        dir_(openat(root_.Get(), family_.directory, kRead | O_DIRECTORY)),
        lock_(openat(dir_.Get(), kWriter, kRead)) {
    Check((family.kind != Journal::kPreview || (!writer && !stopped)) &&
              AccessUuid(binding.service_id) &&
              (!writer || !family.Version() || stopped) &&
              (!writer || !family.Installed() || stopped_),
          kInvalid);
    const auto state = Private(root_.Get(), true);
    if (binding.pinned_root >= 0)
      Check(SameNode(state, Private(binding.pinned_root, true)), kChanged);
    Private(dir_.Get(), true);
    Private(lock_.Get(), false);
    // The original runtime takes the inner deployment lock exclusively
    // even to read during cleanup. Never contend with it from a live
    // operator. Both top-level locks exclude selection changes. Check
    // the pinned marker, writer, head and absence of pending state as usual.
    if (hold == deployment::Hold::kLiveControl) {
      Check(!writer && family_.kind == Journal::kDeployment, kInvalid);
    } else {
      if (flock(lock_.Get(), (writer ? LOCK_EX : LOCK_SH) | LOCK_NB)) {
        if (errno == EWOULDBLOCK)
          throw recovery::JournalBusy("recovery journal busy");
        throw std::runtime_error("recovery journal lock unavailable");
      }
    }
    Json identity;
    identity.type = Json::Type::kArray;
    identity.array = {Unsigned(state.st_dev), Unsigned(state.st_ino)};
    identity_ = Canonical(identity);
    Bind(Read(root_.Get(), family_.marker, writer, &marker_), family_.binding);
    if (family_.Outer()) CheckInitialization(writer);
    Bind(Read(dir_.Get(), kWriter, false, &writer_), family_.format);
    CheckBound();
    head_ = Read(dir_.Get(), kCurrent, writer, &current_, family_.Access());
    ValidateHead(head_);
    struct stat pending {};
    if (fstatat(dir_.Get(), kPending, &pending, AT_SYMLINK_NOFOLLOW) == 0) {
      // A stopped publication may complete only the successor reconstructed
      // from its immutable request, after checking external prerequisites.
      if (stopped_) {
        Check(writer && (family.Installed() || family.Version() ||
                         family.kind == Journal::kSelection),
              kInvalid);
        CheckPredecessor();
        return;
      }
      const bool preview = family.kind == Journal::kPreview;
      Check(writer || preview, "recovery journal needs authorized reconciliation");
      auto next = Read(dir_.Get(), kPending, false, &pending, family_.Access());
      ValidateHead(next);
      const auto& receipts = Receipts(next).array;
      Check(!receipts.empty(), kInvalid);
      auto expected =
          Next(family_, head_, Text(receipts.back(), "id"), PolicyOf(next));
      if (preview) {
        // The profile worker can recover exactly this same-registry write.
        // A preview may neither publish it nor bless a migration.
        Check(Canonical(expected) == Canonical(next), kConflict);
        CheckPredecessor();
        CheckName(dir_.Get(), kPending, pending);
        return;
      }
      Publish(std::move(expected));
    } else {
      Check(errno == ENOENT, kInvalid);
    }
    if (writer) Check(fsync(dir_.Get()) == 0 && fsync(root_.Get()) == 0, kSync);
    CheckCurrent();
  }

  const Json& Head() const {
    CheckCurrent();
    return head_;
  }
  OwnedFd TakePreview() {
    Check(family_.kind == Journal::kPreview ||
              (stopped_ && family_.kind == Journal::kSelection),
          kInvalid);
    return std::move(lock_);
  }
  int Root() const { return root_.Get(); }
  const Json& Predecessor() const {
    Check(stopped_, kInvalid);
    CheckPredecessor();
    return head_;
  }
  Json Plan(const Json& candidate, const std::string& id) const {
    Check(stopped_ && (family_.Installed() || family_.Version() ||
                       family_.kind == Journal::kSelection),
          kInvalid);
    auto next = Successor(family_, Predecessor(), id, candidate);
    ValidateHead(next);
    const auto bytes = Canonical(next);
    Check(bytes.size() <= w::kMaxFrame, kInvalid);
    if (registration::Exists(dir_.Get(), kPending)) {
      OwnedFd fd(openat(dir_.Get(), kPending, kRead));
      const auto before = Private(fd.Get(), false);
      Check(before.st_size >= 0 && size_t(before.st_size) <= bytes.size(),
            kConflict);
      std::string prefix(before.st_size, '\0');
      Check(
          pread(fd.Get(), prefix.data(), prefix.size(), 0) == before.st_size &&
              bytes.starts_with(prefix),
          kConflict);
      CheckName(dir_.Get(), kPending, before);
    }
    return next;
  }
  Json Pending() const {
    Check(stopped_, kInvalid);
    CheckPredecessor();
    if (!registration::Exists(dir_.Get(), kPending)) return {};
    auto next = Read(dir_.Get(), kPending);
    ValidateHead(next);
    const auto& receipts = Receipts(next).array;
    Check(!receipts.empty() &&
              Canonical(Successor(family_, head_, Text(receipts.back(), "id"),
                                  PolicyOf(next))) == Canonical(next),
          kConflict);
    return next;
  }
  // A version event has no caller to reconstruct a torn request after the
  // worker dies. Expose only fully written, synced staging records.
  void Stage(const Json& candidate, const std::string& id) {
    auto next = Plan(candidate, id);
    if (!registration::Exists(dir_.Get(), kPending)) {
      const auto bytes = Canonical(next);
      OwnedFd fd(openat(dir_.Get(), ".", O_TMPFILE | O_RDWR | O_CLOEXEC, 0600));
      Check(fd.Get() >= 0, kSync);
      for (size_t off = 0; off < bytes.size();) {
        auto n = write(fd.Get(), bytes.data() + off, bytes.size() - off);
        if (n < 0 && errno == EINTR) continue;
        Check(n > 0, kSync);
        off += n;
      }
      auto path = "/proc/self/fd/" + std::to_string(fd.Get());
      CheckPredecessor();
      Check(!fsync(fd.Get()) &&
                !linkat(AT_FDCWD, path.c_str(), dir_.Get(), kPending,
                        AT_SYMLINK_FOLLOW) &&
                !fsync(dir_.Get()),
            kSync);
    }
    Publish(std::move(next));
  }
  void Install(const Json& candidate, const std::string& id) {
    auto next = Plan(candidate, id);
    const auto bytes = Canonical(next);
    OwnedFd fd(openat(dir_.Get(), kPending,
                      O_RDWR | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC | O_CREAT,
                      0600));
    const auto before = Private(fd.Get(), false);
    Plan(candidate, id);
    CheckName(dir_.Get(), kPending, before);
    for (size_t off = before.st_size; off < bytes.size();) {
      auto n = pwrite(fd.Get(), bytes.data() + off, bytes.size() - off, off);
      if (n < 0 && errno == EINTR) continue;
      Check(n > 0, kSync);
      off += n;
    }
    CheckName(dir_.Get(), kPending, Private(fd.Get(), false));
    Publish(std::move(next));
  }

  void Commit(const Json& request) {
    Check(!family_.Installed() && !family_.Limits() && !family_.Access(), kInvalid);
    const auto id = Text(request, "request_id");
    const auto revision = Integer(request, "expected_revision");
    const auto& candidate = Member(request, "candidate");
    Check(AccessUuid(id), kInvalid);
    // An authorized upgrade retains receipts from the previous pair.
    // An exact replay only reads the already verified current state.
    if (family_.Usage())
      managed_usage::Validate(candidate);
    else if (family_.Outer())
      outer::Validate(candidate, binding_.service_id);
    else
      ValidatePolicy(candidate);
    for (const auto& row : Receipts(head_).array) {
      if (Text(row, "id") != id) continue;
      // A retained outer receipt is a spent attempt, never another dispatch.
      Check(!family_.Outer() &&
                Sha(row, "request_sha256") == Fingerprint(revision, candidate),
            kConflict);
      CheckCurrent();
      return;
    }
    if (family_.kind == Journal::kSelection)
      CheckBindings(candidate, binding_.profiles);
    Check(revision == Integer(PolicyOf(head_), "revision"),
          "recovery revision conflict");
    auto next = Next(family_, head_, id, candidate);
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
  void CheckInitialization(bool sync) {
    auto intent = Read(root_.Get(), kIntent, sync, &intent_);
    const auto& binding = Member(intent, "binding");
    const auto& seed = Member(intent, "initial");
    const auto& clock = Member(seed, "clock");
    Check(w::HasKeys(intent, {"format", "phase", "binding", "initial"}) &&
              Text(intent, "format") == "q4t-outer-initialization-v1" &&
              Text(intent, "phase") == "complete" &&
              w::HasKeys(binding,
                         {"state_directory", "service_id", "state_identity"}) &&
              Text(binding, "state_directory") == binding_.directory &&
              Text(binding, "service_id") == binding_.service_id &&
              Canonical(Member(binding, "state_identity")) == identity_,
          kChanged);
    seed_ = Canonical(outer::Initial(
        binding_.service_id,
        {Text(clock, "boot_id"), Integer(clock, "monotonic_ns")}));
    Check(Canonical(seed) == seed_, kInvalid);
  }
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
    const auto root = family_.Open(binding_.directory);
    OwnedFd dir(openat(root.Get(), family_.directory, kRead | O_DIRECTORY));
    Check(SameNode(Private(root.Get(), true), Private(root_.Get(), true)) &&
              SameNode(Private(dir.Get(), true), Private(dir_.Get(), true)) &&
              SameFile(writer_, Private(lock_.Get(), false)),
          kChanged);
    CheckName(root_.Get(), family_.marker, marker_);
    if (family_.Outer()) {
      CheckName(root_.Get(), kIntent, intent_);
      struct stat unused {};
      for (auto name :
           {"outer-initialization.pending", "outer-recovery.json.pending"})
        Check(fstatat(root_.Get(), name, &unused, AT_SYMLINK_NOFOLLOW) < 0 &&
                  errno == ENOENT,
              kChanged);
    }
    CheckName(dir_.Get(), kWriter, writer_);
  }
  void CheckPredecessor() const {
    CheckBound();
    CheckName(dir_.Get(), kCurrent, current_);
  }
  void CheckCurrent() const {
    CheckPredecessor();
    struct stat unused {};
    Check(fstatat(dir_.Get(), kPending, &unused, AT_SYMLINK_NOFOLLOW) < 0 &&
              errno == ENOENT,
          kChanged);
  }
  void ValidateHead(const Json& head) const {
    Bind(head, family_.format, true);
    const auto& state = Member(head, "state");
    Check(w::HasKeys(head, {"format", "service_id", "state_identity",
                            "previous_sha256", "sha256", "state"}) &&
              w::HasKeys(state, {"policy", "receipts"}) &&
              Sha(head, "sha256") == Digest(Canonical(state)),
          kInvalid);
    if (family_.Version()) {
      versions::Validate(PolicyOf(head));
    } else if (family_.Installed()) {
      const auto validate =
          stopped_ ? registration::ValidatePhase : deployment::Stable;
      validate(PolicyOf(head), binding_.service_id,
               family_.kind == Journal::kPublication);
    } else if (family_.Access()) {
      managed_access::Parse(PolicyOf(head));
    } else if (family_.Limits()) {
      managed_limits::Parse(PolicyOf(head));
    } else if (family_.Usage()) {
      managed_usage::Validate(PolicyOf(head));
    } else if (family_.Outer()) {
      outer::Validate(PolicyOf(head), binding_.service_id);
      if (!Integer(PolicyOf(head), "revision"))
        Check(Canonical(PolicyOf(head)) == seed_, kChanged);
    } else if (stopped_) {
      // The locked migration checks both the old and new bindings.
      ValidatePolicy(PolicyOf(head));
    } else {
      CheckBindings(PolicyOf(head), binding_.profiles);
    }
    if (Integer(PolicyOf(head), "revision") == 0)
      Check(Member(head, "previous_sha256").IsNull(), kInvalid);
    else
      Sha(head, "previous_sha256");
    ValidateReceipts(family_, head);
    if (family_.Usage() || family_.Limits() || family_.Access() ||
        family_.Version()) {
      const auto& policy = PolicyOf(head);
      const auto revision = Integer(policy, "revision");
      const auto& receipts = Receipts(head).array;
      Check(receipts.size() == std::min<uint64_t>(revision, kReceipts),
            kInvalid);
      uint64_t next = revision - receipts.size();
      for (const auto& row : receipts)
        Check(Integer(row, "revision") == ++next, kInvalid);
      if (revision) {
        const auto& last = receipts.back();
        Check(Sha(last, "request_sha256") == Fingerprint(revision - 1, policy),
              kInvalid);
      }
    }
    if (family_.Installed()) {
      // Both managed switches use one prepare and one finish. Validate
      // the retained suffix, including the last request against the policy
      // itself. An envelope hash alone cannot establish that relationship.
      const auto& policy = PolicyOf(head);
      const auto revision = Integer(policy, "revision");
      const auto& receipts = Receipts(head).array;
      Check((stopped_ || (revision && !(revision % 2))) &&
                receipts.size() == std::min<uint64_t>(revision, kReceipts) &&
                Member(policy, "history").array.size() ==
                    std::min<uint64_t>(revision / 2, 16) &&
                (!revision || Sha(receipts.back(), "request_sha256") ==
                                  Fingerprint(revision - 1, policy)),
            kInvalid);
      uint64_t next = revision - receipts.size();
      for (const auto& row : receipts)
        Check(Integer(row, "revision") == ++next, kInvalid);
    }
  }
  void Publish(Json next) {
    struct stat pending {};
    const auto bytes = Canonical(next);
    Check(Canonical(Read(dir_.Get(), kPending, true, &pending, family_.Access())) == bytes,
          kConflict);
    CheckBound();
    CheckName(dir_.Get(), kCurrent, current_);
    CheckName(dir_.Get(), kPending, pending);
    Check(renameat(dir_.Get(), kPending, dir_.Get(), kCurrent) == 0 &&
              fsync(dir_.Get()) == 0,
          kSync);
    head_ = Read(dir_.Get(), kCurrent, true, &current_, family_.Access());
    Check(SameNode(pending, current_) && Canonical(head_) == bytes, kChanged);
    CheckCurrent();
  }

  const Binding& binding_;
  const Family& family_;
  const bool stopped_;
  struct stat intent_ {};
  std::string seed_;
  OwnedFd root_, dir_, lock_;
  struct stat marker_ {
  }, writer_{}, current_{};
  std::string identity_;
  Json head_;
};
}  // namespace

class SelectionLease::Impl {
 public:
  explicit Impl(Binding binding)
      : binding_(std::move(binding)), store_(binding_, false) {}
  Binding binding_;
  Store store_;
};

SelectionLease::SelectionLease(Binding binding)
    : impl_(std::make_unique<Impl>(std::move(binding))) {}
SelectionLease::~SelectionLease() = default;

const Json& SelectionLease::Current() const {
  return PolicyOf(impl_->store_.Head());
}

std::string SelectionLease::Capacity(const Json& expected,
                                     uint64_t generation,
                                     const Decision& decision) const {
  const auto& policy = Current();
  const auto& pending = Member(policy, "pending");
  Check(Canonical(policy) == Canonical(expected) && generation <= INT64_MAX &&
            generation > Integer(policy, "completed_generation") &&
            (pending.IsNull() ||
             generation > Integer(pending, "source_generation")),
        kChanged);
  // A charged promotion may remain pending while memory only permits the
  // original light profile. Never turn a positive light check into a primary
  // launch or rewrite the pending intention.
  const auto target = LaunchProfile(policy);
  const bool resume = !pending.IsNull() && target == "primary" &&
                      Text(policy, "selected") == "light" &&
                      decision.reason == "resume_light" &&
                      decision.target == "light";
  Check(decision.ready &&
            (resume || (decision.target == target &&
                        decision.reason == "qualified_capacity")),
        kChanged);
  return Sha(Member(policy, "profiles"), decision.target.c_str());
}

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

namespace q4t::service::native::managed_access {
Json Inspect(const std::string& path, const std::string& service) {
  using namespace profiles;
  Binding binding{path, service, {}};
  Store store(binding, false, kAccess);
  ingress::ClientAccess access;
  Check(access.Configure(Parse(PolicyOf(store.Head()))).ok(), kInvalid);
  auto result = access.Describe();
  result.object.emplace_back("format", String("q4t-managed-access-v1"));
  return result;
}

Json Load(const profiles::Binding& binding, const Json& request) {
  using namespace profiles;
  Check(binding.pinned_root >= 0 && w::HasKeys(request, {"op", "sequence"}) &&
            Text(request, "op") == "load" && Integer(request, "sequence"),
        "invalid access reader");
  Store store(binding, true, kAccess);
  return PolicyOf(store.Head());
}
}  // namespace q4t::service::native::managed_access

namespace q4t::service::native::managed_limits {
Json Inspect(const std::string& path, const std::string& service) {
  using namespace profiles;
  Binding binding{path, service, {}};
  Store store(binding, false, kLimits);
  return Describe(PolicyOf(store.Head()));
}

Json Load(const profiles::Binding& binding, const Json& request) {
  using namespace profiles;
  Check(binding.pinned_root >= 0 && w::HasKeys(request, {"op", "sequence"}) &&
            Text(request, "op") == "load" && Integer(request, "sequence"),
        "invalid limits reader");
  Store store(binding, true, kLimits);
  const auto& head = store.Head();
  return Object({{"policy", PolicyOf(head)}, {"receipts", Receipts(head)}});
}
}  // namespace q4t::service::native::managed_limits

namespace q4t::service::native::managed_usage {
Json Inspect(const std::string& path, const std::string& service) {
  using namespace profiles;
  Binding binding{path, service, {}};
  Store store(binding, false, kUsage);
  const auto& value = PolicyOf(store.Head());
  return Object({{"format", String("q4t-managed-usage-v1")},
                 {"revision", Member(value, "revision")},
                 {"generation", Member(value, "generation")},
                 {"phase", Member(value, "phase")},
                 {"sha256", String(Digest(Canonical(value)))},
                 {"sealed", Boolean(Text(value, "phase") == "sealed")},
                 {"model_actions", Boolean(false)}});
}

Json Execute(const profiles::Binding& binding, const Json& request,
             uint64_t now) {
  using namespace profiles;
  Check(binding.pinned_root >= 0, "missing usage root");
  Store store(binding, true, kUsage);
  const auto& previous = PolicyOf(store.Head());
  auto candidate = managed_usage::Next(previous, request, now);
  const auto revision = Integer(previous, "revision");
  if (revision != Integer(candidate, "revision")) {
    const auto id = Receipt(binding.service_id, candidate);
    store.Commit(Object({{"request_id", String(id)},
                         {"expected_revision", Unsigned(revision)},
                         {"candidate", std::move(candidate)}}));
  }
  const auto& state = PolicyOf(store.Head());
  if (Text(request, "op") != "load") CheckResult(request, state);
  return state;
}
}  // namespace q4t::service::native::managed_usage

namespace q4t::service::native::outer {
using profiles::Member;
using profiles::PolicyOf;

bool Installed(int pinned_root) {
  constexpr auto invalid = "incomplete outer initialization";
  auto present = [&](const char* name, bool directory = false) {
    struct stat st {};
    if (fstatat(pinned_root, name, &st, AT_SYMLINK_NOFOLLOW) == 0) {
      Check(directory ? S_ISDIR(st.st_mode) : S_ISREG(st.st_mode), invalid);
      return true;
    }
    Check(errno == ENOENT, invalid);
    return false;
  };
  const bool installed = present("outer-initialization.json");
  Check(!present("outer-initialization.pending") &&
            !present("outer-recovery.json.pending") &&
            present("outer-recovery.json") == installed &&
            present("outer-recovery", true) == installed &&
            (installed || (!present("outer-runtime.lock") &&
                           !present("outer-management.lock"))),
        invalid);
  return installed;
}

void StopOffline(const std::string& path, const std::string& service,
                 int pinned_root, int instance, const deployment::View& view,
                 bool installed) {
  const profiles::Binding binding{path, service, {}, pinned_root};
  std::unique_ptr<profiles::Store> outer;
  if (installed)
    outer = std::make_unique<profiles::Store>(binding, false, profiles::kOuter);
  auto verify = [&] {
    view.Verify();
    Check(Installed(pinned_root) == installed, "outer initialization changed");
    if (outer) outer->Head();
    Check(pinned_root >= 0 &&
              CheckInheritedLease(instance, path + "/guardian.lock").ok(),
          "managed instance changed");
  };
  verify();
  recovery::Writer writer(path, service, pinned_root,
                          recovery::RecoveryMode::kExistingManaged);
  verify();
  const auto& state = writer.ManagedSnapshot();
  if (Text(state, "desired") != "STOPPED") {
    writer.Transact(
        w::Object({{"id", w::String(SystemId("uuid"))},
                   {"operation", w::String("desired")},
                   {"expected_revision", Member(state, "revision")},
                   {"args", w::Object({{"state", w::String("STOPPED")}})}}),
        {SystemId("boot_id"), Now()});
  }
  verify();
  Check(Text(writer.ManagedSnapshot(), "desired") == "STOPPED",
        "stop unconfirmed");
}

Json Inspect(const std::string& path, const std::string& service,
             int pinned_root) {
  const profiles::Binding binding{path, service, {}, pinned_root};
  profiles::Store store(binding, false, profiles::kOuter);
  auto core = recovery::Inspect(path, service, store.Root());
  Check(core.GetBool("service_contract_v2"),
        "outer recovery requires service contract v2");
  const auto& p = PolicyOf(store.Head());
  core.object.emplace_back(
      "outer",
      w::Object(
          {{"format", Member(p, "format")},
           {"revision", Member(p, "revision")},
           {"enabled", Member(p, "enabled")},
           {"protected", Member(p, "protected")},
           {"charged_total", Member(p, "total")},
           {"recent_starts", w::Unsigned(Member(p, "starts").array.size())},
           {"unresolved_attempt", w::Boolean(!Member(p, "pending").IsNull())},
           {"initialization_complete", w::Boolean(true)},
           {"automatic_start", w::Boolean(false)},
           {"model_actions", w::Boolean(false)},
           {"device_authorized", w::Boolean(false)}}));
  return core;
}

Json Commit(const std::string& path, const std::string& service,
            int pinned_root, uint64_t expected_revision,
            const std::string& transaction, const std::string& operation,
            Json args, const profiles::Stamp& stamp) {
  Check(pinned_root >= 0 && AccessUuid(transaction) && args.IsObject() &&
            !args.Has("core"),
        "invalid outer journal request");
  const profiles::Binding binding{path, service, {}, pinned_root};
  profiles::Store store(binding, true, profiles::kOuter);
  // Receipts and cooldowns are bounded. An old decision cannot become
  // dispatchable again once both histories have expired.
  Check(Integer(PolicyOf(store.Head()), "revision") == expected_revision,
        "outer recovery revision conflict");
  // Match the previous lock order. A living Guardian owns the core lock.
  // Never import an earlier inspection, even for a stopped service.
  std::unique_ptr<recovery::Writer> core;
  if (operation == "request" || operation == "acknowledge" ||
      operation == "prepare_reboot" || operation == "advance_reboot") {
    core = std::make_unique<recovery::Writer>(path, service, store.Root());
    args.object.emplace_back("core", core->ManagedSnapshot());
  }
  const auto& previous = PolicyOf(store.Head());
  auto next = Change(previous, operation, args, stamp);
  if (core) core->ManagedSnapshot();
  store.Commit(w::Object({{"request_id", w::String(transaction)},
                          {"expected_revision", Member(previous, "revision")},
                          {"candidate", next}}));
  if (core) core->ManagedSnapshot();
  const auto& last = profiles::Receipts(store.Head()).array.back();
  auto receipt = last;
  receipt.object.emplace_back("replayed", w::Boolean(false));
  receipt.object.emplace_back("durable", w::Boolean(true));
  receipt.object.emplace_back("live_applied", w::Boolean(false));
  return w::Object(
      {{"state", next},
       {"receipt", receipt},
       {"receipt_sha256", w::String(Digest(profiles::Canonical(receipt)))}});
}
}  // namespace q4t::service::native::outer

namespace q4t::service::native::outer {
class Tree::Journals::Pair {
 public:
  Pair(const std::string& path, const std::string& id, int pinned)
      : binding{path, id, {}, pinned},
        outer(binding, true, profiles::kOuter) {}
  // Observe the validated outer policy before competing for the core
  // writer. A busy second lock must not hide an observed disable.
  recovery::Writer& Writer() {
    if (!core)
      core = std::make_unique<recovery::Writer>(
          binding.directory, binding.service_id, outer.Root(),
          recovery::RecoveryMode::kExistingManaged);
    return *core;
  }
  profiles::Binding binding;
  profiles::Store outer;
  std::unique_ptr<recovery::Writer> core;
};

Tree::Journals::Journals(const std::string& path, const std::string& id,
                         int pinned)
    : pair_(std::make_unique<Pair>(path, id, pinned)) {}
Tree::Journals::~Journals() = default;
const Json& Tree::Journals::Core() const {
  return pair_->Writer().ManagedSnapshot();
}
const Json& Tree::Journals::Outer() const {
  return profiles::PolicyOf(pair_->outer.Head());
}
void Tree::Journals::Update(const Json& next) {
  Core();
  pair_->outer.Commit(
      w::Object({{"request_id", w::String(SystemId("uuid"))},
                 {"expected_revision", Member(Outer(), "revision")},
                 {"candidate", next}}));
  Check(profiles::Canonical(Outer()) == profiles::Canonical(next),
        "outer commit not confirmed");
  Core();
}
void Tree::Journals::Activate() {
  Outer();
  pair_->Writer().Transact(
      w::Object({{"id", w::String(SystemId("uuid"))},
                 {"operation", w::String("desired")},
                 {"expected_revision", Member(Core(), "revision")},
                 {"args", w::Object({{"state", w::String("RUNNING")}})}}),
      {SystemId("boot_id"), Now()});
  Outer();
}
void Tree::Journals::Retire(const char* role, const std::string& ticket) {
  Outer();
  pair_->Writer().Transact(
      w::Object({{"id", w::String(SystemId("uuid"))},
                 {"operation", w::String("retired")},
                 {"expected_revision", Member(Core(), "revision")},
                 {"args", w::Object({{"role", w::String(role)},
                                     {"ticket", w::String(ticket)},
                                     {"verified", w::Boolean(true)}})}}),
      {SystemId("boot_id"), Now()});
  Outer();
}
}  // namespace q4t::service::native::outer

namespace q4t::service::native::deployment {
namespace {
using profiles::Canonical;
using profiles::Member;
using profiles::PolicyOf;
using profiles::Store;
using w::Boolean;
using w::Object;
using w::String;
constexpr auto kSelection = "managed registration changed or incomplete";

// A service can have older, private deployment history. From its first
// publication onward both writers use the same request and transaction IDs.
// Compare from newest to oldest, without equating their revision numbers.
void Agree(const Json& deployment, const Json& publication) {
  const auto& d = PolicyOf(deployment);
  const auto& p = PolicyOf(publication);
  const auto& old = Member(d, "history").array;
  const auto& history = Member(p, "history").array;
  const auto& switches = profiles::Receipts(deployment).array;
  const auto& commits = profiles::Receipts(publication).array;
  Check(Integer(d, "revision") >= Integer(p, "revision") &&
            old.size() >= history.size() && switches.size() >= commits.size(),
        kSelection);
  const Json* selected = &Member(d, "current");
  auto prior = old.rbegin();
  for (auto it = history.rbegin(); it != history.rend(); ++it, ++prior) {
    Check(Text(*selected, "deployment_id") == Text(*it, "request_id"),
          kSelection);
    for (auto key : {"package", "manifest_sha256"}) {
      Check(Text(*selected, key) == Text(Member(*it, "selected"), key) &&
                Text(*prior, key) == Text(Member(*it, "previous"), key),
            kSelection);
    }
    selected = &*prior;
  }
  auto row = switches.rbegin();
  for (auto it = commits.rbegin(); it != commits.rend(); ++it, ++row)
    Check(Text(*it, "id") == Text(*row, "id"), kSelection);
}

bool Present(int root, const char* name) {
  struct stat st {};
  if (!fstatat(root, name, &st, AT_SYMLINK_NOFOLLOW)) return true;
  Check(errno == ENOENT, kSelection);
  return false;
}

OwnedFd Shared(int root, const char* name) {
  OwnedFd fd(openat(root, name, profiles::kRead));
  profiles::Private(fd.Get(), false);
  Check(!flock(fd.Get(), LOCK_SH | LOCK_NB), "managed publication busy");
  return fd;
}
}  // namespace

class View::Impl {
 public:
  Impl(const std::string& path, int pin, const std::string& service,
       const std::string& package, const std::string& approved, Mode mode,
       Hold hold)
      : binding_{path, service, {}, pin},
        root_(recovery::StateRoot(path)),
        lock_(Shared(root_.Get(), "deployment.lock")) {
    const auto descriptor =
        profiles::Read(root_.Get(), "service.json", false, &descriptor_);
    Descriptor(descriptor, service);
    Check(Text(descriptor, "package") == package &&
              Text(descriptor, "manifest_sha256") == approved,
          kSelection);
    Check(hold == Hold::kAll || mode == Mode::kPublished, kSelection);
    if (mode == Mode::kOriginal) {
      Check(Integer(descriptor, "version") == 1, kSelection);
      Verify();
      return;
    }
    Check(Integer(descriptor, "version") == 2, kSelection);
    publication_lock_ = Shared(root_.Get(), "publication.lock");
    if (mode == Mode::kPublished)
      publication_ =
          std::make_unique<Store>(binding_, false, profiles::kPublication);
    deployment_ =
        std::make_unique<Store>(binding_, false, profiles::kDeployment, hold);
    const auto& deployed = PolicyOf(deployment_->Head());
    Check(Canonical(Member(deployed, "current")) == Canonical(descriptor),
          kSelection);
    if (mode == Mode::kDeploymentOnly) {
      Verify();
      return;
    }
    Check(publication_ != nullptr, kSelection);
    Agree(deployment_->Head(), publication_->Head());
    const auto& published = PolicyOf(publication_->Head());
    const auto& selected = Member(published, "current");
    generation_ =
        std::make_unique<Generation>(path, root_.Get(), descriptor, published);
    report_ = Object(
        {{"format", String("q4t-selected-deployment-v1")},
         {"phase", String("stable")},
         {"deployment_revision", Member(descriptor, "deployment_revision")},
         {"deployment_journal_revision", Member(deployed, "revision")},
         {"publication_revision", Member(published, "revision")},
         {"generation_sha256", Member(selected, "generation_sha256")},
         {"engine_sha256", Member(selected, "engine_binary_sha256")},
         {"model_actions", Boolean(false)},
         {"launch_authorized", Boolean(false)}});
    Verify();
  }

  Json Verify() const {
    const int dir = root_.Get();
    const auto held = profiles::Private(dir, true);
    Check(
        profiles::SameNode(held,
                           profiles::Private(binding_.pinned_root, true)) &&
            profiles::SameNode(
                held, profiles::Private(
                          recovery::StateRoot(binding_.directory).Get(), true)),
        kSelection);
    profiles::CheckName(dir, "deployment.lock",
                        profiles::Private(lock_.Get(), false));
    profiles::CheckName(dir, "service.json", descriptor_);
    for (auto name : {"service.switch", "service-deployment.json.pending",
                      "service-publication.json.pending"})
      Check(!Present(dir, name), kSelection);
    if (deployment_) {
      profiles::CheckName(dir, "publication.lock",
                          profiles::Private(publication_lock_.Get(), false));
      deployment_->Head();
    } else {
      Check(!Present(dir, "service-deployment.json") &&
                !Present(dir, "service-deployment"),
            kSelection);
    }
    if (!publication_) {
      for (auto name : {"service-publication.json", "service-publication",
                        "service-publication-intents"})
        Check(!Present(dir, name), kSelection);
      return {};
    }
    publication_->Head();
    generation_->Verify();
    return report_;
  }

 private:
  profiles::Binding binding_;
  OwnedFd root_, lock_, publication_lock_;
  struct stat descriptor_ {};
  std::unique_ptr<Store> publication_, deployment_;
  std::unique_ptr<Generation> generation_;
  Json report_;
};

View::View(const std::string& path, int root, const std::string& service,
           const std::string& package, const std::string& approved, Mode mode,
           Hold hold)
    : impl_(std::make_unique<Impl>(path, root, service, package, approved,
                                   mode, hold)) {}
View::~View() = default;
Json View::Verify() const { return impl_->Verify(); }
}  // namespace q4t::service::native::deployment

namespace q4t::service::native::registration {
namespace {
const profiles::Family& FamilyOf(Kind kind) {
  switch (kind) {
    case Kind::Access:
      return profiles::kAccess;
    case Kind::Limits:
      return profiles::kLimits;
    case Kind::Usage:
      return profiles::kUsage;
    case Kind::Outer:
      return profiles::kOuter;
    case Kind::Deployment:
      return profiles::kDeployment;
    case Kind::Publication:
      return profiles::kPublication;
    case Kind::Version:
      return profiles::kVersion;
    case Kind::Selection:
      return profiles::kProfiles;
  }
  throw std::runtime_error(kInvalid);
}
}  // namespace

void Journal::Seed(const Authority& owner, Kind kind, const Json& policy,
                   bool create) {
  const auto& family = FamilyOf(kind);
  const int root = owner.Root();
  auto marker = [&](const char* format) {
    return Object({{"format", String(format)},
                   {"service_id", String(owner.req.service)},
                   {"state_identity", Identity(root)}});
  };
  const auto binding = marker(family.binding);
  const auto writer = marker(family.format);
  const auto data = Object({{"policy", policy}, {"receipts", List()}});
  auto head = writer;
  head.object.emplace_back("state", data);
  head.object.emplace_back("sha256", String(Digest(Canonical(data))));
  head.object.emplace_back("previous_sha256", Json{});
  if (kind == Kind::Outer) {
    const auto& clock = Member(policy, "clock");
    const auto configured =
        outer::Change(policy, "configure", Object({{"enabled", Boolean(true)}}),
                      {Text(clock, "boot_id"), Integer(clock, "monotonic_ns")});
    head = profiles::Next(family, head, owner.req.id, configured);
  }
  // The irreversible marker is always last. Even during initial setup a
  // marked family must never be reconstructed from its registration seeds.
  create = create && !Exists(root, family.marker);
  const auto child = Child(root, family.directory, create);
  auto ensure = [create](int dir, const char* name, const Json& value) {
    if (create)
      Persist(dir, name, Canonical(value));
    else
      Check(Same(profiles::Read(dir, name, true, nullptr, true), value) &&
                !Exists(dir, std::string(name) + ".new"),
            kChanged);
  };
  Check(!Exists(child.Get(), profiles::kPending), kConflict);
  ensure(child.Get(), profiles::kWriter, writer);
  ensure(child.Get(), profiles::kCurrent, head);
  ensure(root, family.marker, binding);
}

class Journal::Impl {
 public:
  Impl(const Authority& owner, Kind kind)
      : authority(owner),
        binding{owner.req.state, owner.req.service, {}, owner.Root()},
        store(binding, true, FamilyOf(kind), deployment::Hold::kAll, true) {}
  const Authority& authority;
  profiles::Binding binding;
  profiles::Store store;
};
Journal::Journal(const Authority& owner, Kind kind)
    : impl_(std::make_unique<Impl>(owner, kind)) {}
Journal::~Journal() = default;
Json Journal::Current() const {
  return profiles::PolicyOf(impl_->store.Predecessor());
}
Json Journal::Pending() const { return impl_->store.Pending(); }
void Journal::Clean() const { impl_->store.Head(); }
void Journal::CheckCommit(const Json& candidate, const std::string& id) const {
  impl_->store.Plan(candidate, id);
}
void Journal::Commit(const Json& candidate, const std::string& id) {
  impl_->authority.Verify();
  impl_->store.Install(candidate, id);
}
bool Journal::Last(const std::string& id) const {
  const auto& receipts = profiles::Receipts(impl_->store.Predecessor()).array;
  return !receipts.empty() && Text(receipts.back(), "id") == id;
}
void Journal::Agree(const Journal& publication) const {
  deployment::Agree(impl_->store.Head(), publication.impl_->store.Head());
}
}  // namespace q4t::service::native::registration

namespace q4t::service::native::versions {
OwnedFd PinProfile(const profiles::Binding& binding) {
  return profiles::Store(binding, false, profiles::kPreview).TakePreview();
}
OwnedFd PrepareProfile(const profiles::Binding& primary, const Json& fallback,
                       const Json& policy, bool apply, uint64_t* revision) {
  using namespace profiles;
  const auto& intent = Member(policy, "switch");
  const bool spent = !intent.IsNull();
  if (!spent && !apply) return PinProfile(primary);
  auto binding = primary;
  auto journal = std::make_unique<Store>(binding, true, kProfiles,
                                         deployment::Hold::kAll, true);
  auto current = PolicyOf(journal->Predecessor());
  const bool migrated =
      Sha(current, "registry_sha256") == Sha(fallback, "registry_sha256");
  Check(spent || !migrated, "unexpected fallback capacity");
  const auto& existing = migrated ? fallback : primary.profiles;
  CheckBindings(current, existing);
  const auto pending = journal->Pending();
  bool replayed = false;
  if (!pending.IsNull()) {
    const auto& next = PolicyOf(pending);
    if (Sha(next, "registry_sha256") == Sha(current, "registry_sha256")) {
      CheckBindings(next, existing);
      CheckTransition(current, next);
      if (apply)
        journal->Stage(next, Text(Receipts(pending).array.back(), "id"));
      current = next;
      replayed = true;
    }
  }
  if (spent && !migrated) {
    Check(Member(policy, "completed").IsNull(),
          "completed fallback lost its capacity");
    const auto id = registration::Transaction(Text(intent, "request_id"),
                                              "version-profile-migration");
    auto candidate = registration::Rebind(current, primary.profiles, fallback);
    // If the old profile writer stopped just before its rename, preview
    // both transitions and publish the same-registry step first on apply.
    if (!replayed || apply) journal->Plan(candidate, id);
    if (apply) journal->Stage(candidate, id);
  } else {
    Check(pending.IsNull() || replayed, "unconfirmed profile migration");
  }
  if (apply) {
    const auto& final = PolicyOf(journal->Head());
    CheckBindings(final, spent ? fallback : primary.profiles);
    *revision = Integer(final, "revision");
  }
  return journal->TakePreview();
}

class Journal::Impl {
 public:
  Impl(const profiles::Binding& binding, bool writer)
      : pin(binding),
        writable(writer),
        store(pin, writer, profiles::kVersion, deployment::Hold::kAll, writer) {
  }
  profiles::Binding pin;
  bool writable;
  profiles::Store store;
};
Journal::Journal(const profiles::Binding& binding, bool writer)
    : impl_(std::make_unique<Impl>(binding, writer)) {}
Journal::~Journal() = default;
const Json& Journal::Current() const {
  return profiles::PolicyOf(impl_->writable ? impl_->store.Predecessor()
                                            : impl_->store.Head());
}
void Journal::Clean() const { impl_->store.Head(); }
void Journal::Replay() {
  auto next = impl_->store.Pending();
  if (!next.IsNull()) {
    const auto id = Text(profiles::Receipts(next).array.back(), "id");
    Commit(profiles::PolicyOf(next), id);
  }
  impl_->store.Head();
}
void Journal::Commit(const Json& candidate, const std::string& id) {
  Check(impl_->writable, "version writer required");
  Transition(Current(), candidate, id);
  impl_->store.Stage(candidate, id);
  impl_->store.Head();
}
}  // namespace q4t::service::native::versions
