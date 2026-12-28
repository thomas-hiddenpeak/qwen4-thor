// Verify a selected default generation without executing any package member.
// Journal readiness, the approved package and the actual default link are
// independent inputs. A complete view must agree on all three.
#include "native_deployment.h"

#include <dirent.h>
#include <fcntl.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <filesystem>
#include <set>

#include "native_access.h"
#include "native_package_format.h"

namespace q4t::service::native::deployment {
namespace {
using profiles::Canonical;
using profiles::Flag;
using profiles::Member;
using profiles::SameFile;
using profiles::Sha;
using w::HasKeys;
constexpr auto kInvalid = "invalid managed deployment record";
constexpr auto kChanged = "managed publication differs from selection";
constexpr int kRead = O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW;
constexpr uint64_t kRevision = (1ULL << 53) - 1;

std::string Path(const Json& j, const char* key) {
  auto path = Text(j, key);
  Check(path.starts_with("/") &&
            std::filesystem::path(path).lexically_normal().string() == path,
        kInvalid);
  return path;
}

void Snapshot(const Json& row) {
  Check(HasKeys(row, {"generation_sha256", "package", "manifest_sha256",
                      "engine_binary_sha256", "engine_release_sha256",
                      "service_release_sha256", "service_acceptance_sha256"}),
        kInvalid);
  Path(row, "package");
  for (auto key : {"generation_sha256", "manifest_sha256",
                   "engine_binary_sha256", "engine_release_sha256",
                   "service_release_sha256", "service_acceptance_sha256"})
    Sha(row, key);
}

void Identity(const Json& value, int fd) {
  struct stat st {};
  Check(!fstat(fd, &st) && value.IsArray() && value.array.size() == 2 &&
            value.array[0].IsNumber() && value.array[1].IsNumber() &&
            value.array[0].str == std::to_string(st.st_dev) &&
            value.array[1].str == std::to_string(st.st_ino),
        kChanged);
}

void Inventory(int dir, bool shell) {
  std::set<std::string> expected{"q4t",
                                 "q4t.release.json",
                                 "service",
                                 "service.release.json",
                                 "service.acceptance.json",
                                 "intent.json",
                                 "generation.json"};
  if (shell) expected.insert("hosted-shell");
  OwnedFd copy(openat(dir, ".", kRead | O_DIRECTORY));
  auto close = [](DIR* d) { closedir(d); };
  std::unique_ptr<DIR, decltype(close)> entries(fdopendir(copy.Get()), close);
  Check(entries != nullptr, kChanged);
  copy.Release();
  for (;;) {
    errno = 0;
    const auto* row = readdir(entries.get());
    if (!row) {
      Check(!errno && expected.empty(), kChanged);
      return;
    }
    std::string name(row->d_name);
    if (name != "." && name != "..") Check(expected.erase(name) == 1, kChanged);
  }
}

}  // namespace

void CheckAcceptance(const std::string& state, const Json& desc,
                     const Json& record, const Json& metadata,
                     const Json& decision) {
  const auto acceptance = Text(metadata, "acceptance");
  const auto status = Text(decision, "status");
  Check(Flag(metadata, "recovery_accepted") &&
            Text(metadata, "package") == Text(desc, "package") &&
            Sha(metadata, "manifest_sha256") == Sha(desc, "manifest_sha256") &&
            Text(metadata, "service_id") == Text(desc, "service_id") &&
            Text(metadata, "state") == state &&
            Sha(metadata, "acceptance_sha256") ==
                Sha(record, "service_acceptance_sha256") &&
            acceptance.starts_with("ACCEPT_") &&
            (status.starts_with("PASS_") ||
             (status == "ACCEPT_BOUNDED_CLIENT_ISOLATION" &&
              status == acceptance)) &&
            (!decision.Has("acceptance") ||
             Text(decision, "acceptance") == acceptance),
        kChanged);
  for (auto key : {"engine_binary_sha256", "engine_release_sha256"})
    Check(Sha(metadata, key) == Sha(record, key), kChanged);
  for (auto key : {"engine_binary_sha256", "manifest_sha256"})
    if (decision.Has(key))
      Check(Sha(decision, key) == Sha(record, key), kChanged);
}

void Descriptor(const Json& value, const std::string& service) {
  const auto version = Integer(value, "version");
  Check(AccessUuid(service) && Text(value, "service_id") == service, kInvalid);
  Path(value, "package");
  Sha(value, "manifest_sha256");
  if (version == 1) {
    Check(
        HasKeys(value, {"version", "service_id", "package", "manifest_sha256"}),
        kInvalid);
    return;
  }
  const auto revision = Integer(value, "deployment_revision");
  Check(
      version == 2 &&
          HasKeys(value, {"version", "service_id", "package", "manifest_sha256",
                          "deployment_revision", "deployment_id"}) &&
          revision && revision <= kRevision &&
          AccessUuid(Text(value, "deployment_id")),
      kInvalid);
}

void Stable(const Json& policy, const std::string& service, bool publication) {
  const auto& current = Member(policy, "current");
  const auto& history = Member(policy, "history");
  const auto revision = Integer(policy, "revision");
  Check(Integer(policy, "version") == 1 && revision <= kRevision &&
            Text(policy, "phase") == "stable" &&
            Member(policy, "target").IsNull() && history.IsArray() &&
            history.array.size() <= 16 && Canonical(policy).size() <= 96 * 1024,
        kInvalid);
  if (!publication) {
    const auto& seeds = Member(policy, "seeds");
    Check(HasKeys(policy, {"version", "revision", "phase", "current", "target",
                           "request", "seeds", "history"}) &&
              Member(policy, "request").IsNull() && seeds.IsArray() &&
              seeds.array.empty(),
          kInvalid);
    Descriptor(current, service);
    uint64_t next = Integer(current, "deployment_revision");
    for (auto it = history.array.rbegin(); it != history.array.rend(); ++it) {
      Descriptor(*it, service);
      const auto prior = it->Has("deployment_revision")
                             ? Integer(*it, "deployment_revision")
                             : 0;
      Check(next == prior + 1, kInvalid);
      next = prior;
    }
    return;
  }
  Check(HasKeys(policy,
                {"version", "revision", "root", "phase", "current", "target",
                 "request_id", "rollback", "fresh", "history"}) &&
            Member(policy, "request_id").IsNull() &&
            !Flag(policy, "rollback") && !Flag(policy, "fresh") &&
            !history.array.empty(),
        kInvalid);
  Path(policy, "root");
  Snapshot(current);
  std::set<std::string> seen;
  const Json* expected = &current;
  for (auto it = history.array.rbegin(); it != history.array.rend(); ++it) {
    const auto& row = *it;
    const auto id = Text(row, "request_id");
    Check(HasKeys(row, {"request_id", "previous", "selected", "rollback"}) &&
              AccessUuid(id) && seen.insert(id).second &&
              Member(row, "rollback").IsBool() &&
              Canonical(Member(row, "selected")) == Canonical(*expected),
          kInvalid);
    expected = &Member(row, "previous");
    Snapshot(*expected);
  }
}

class Generation::Files {
 public:
  Files(const std::string& state, int state_fd, const Json& desc,
        const Json& publication, bool staged = false) {
    const auto& selected = Member(publication, "current");
    const auto& root = Path(publication, "root");
    const auto path = Path(desc, "package");
    const auto id = Text(desc, "service_id");
    const auto digest = Sha(desc, "manifest_sha256");
    const int package = Root(path);
    const int engine = Directory(package, "engine");
    const auto manifest = Metadata(package, "manifest.json", digest);
    const auto repository = Path(manifest, "repository");
    const auto base = Metadata(engine, "manifest.json",
                               Sha(manifest, "engine_manifest_sha256"));
    if (Integer(manifest, "version") == 28) {
      Check(Integer(base, "version") == 11 && !manifest.Has("images_sha256"),
            kInvalid);
    } else {
      auto images = package::Binding(manifest, base);
      Check(Canonical(images) ==
                Canonical(Metadata(package, "images.json",
                                   Sha(manifest, "images_sha256"))),
            kChanged);
      const auto image = [&](int dir, const char* name, const std::string& sha) {
        auto fd = Open(dir, name, false);
        profiles::VerifyImage(fd.Get(), entries_.back().info, sha);
      };
      const auto bin = Directory(package, "bin");
      const auto& controls = Member(Member(images, "control"), "files");
      for (auto name : package::kControl)
        image(bin, name, Sha(controls, (std::string("bin/") + name).c_str()));
      // The package payload and the published copy are separate inodes.
      const auto& payload = Member(base, "files");
      image(engine, "q4t", Sha(payload, "q4t"));
      for (auto name : package::kLive)
        image(engine, name, Sha(payload, name));
    }
    Check((Below(root, repository + "/build") ||
           Below(root, repository + "/.q4t-work")),
          kInvalid);
    const int parent = Root(root);
    const int priv = Directory(parent, ".q4t-publication", true);
    const auto owner = Private(priv, "owner.json");
    const auto& binding = Member(owner, "state");
    Check(HasKeys(owner, {"version", "service_id", "state", "root",
                          "root_identity"}) &&
              Integer(owner, "version") == 1 && Text(owner, "root") == root &&
              Text(owner, "service_id") == id &&
              HasKeys(binding,
                      {"state_directory", "state_identity", "service_id"}) &&
              Text(binding, "service_id") == id &&
              Text(binding, "state_directory") == state,
          kChanged);
    Identity(Member(owner, "root_identity"), parent);
    Identity(Member(binding, "state_identity"), state_fd);

    const auto generation = Sha(selected, "generation_sha256");
    const int dir = Directory(Directory(priv, "generations"), generation);
    if (!staged) {
      Link(priv, "current", "generations/" + generation);
      for (auto name :
           {"q4t", "q4t.release.json", "service", "service.release.json"})
        Link(parent, name, std::string(".q4t-publication/current/") + name);
    }
    Link(dir, "service", path);
    const auto active = Private(dir, "generation.json");
    const auto& files = Member(active, "files");
    Check(HasKeys(active, {"version", "format", "root", "service_id", "package",
                           "manifest_sha256", "files"}) &&
              Integer(active, "version") == 1 &&
              Text(active, "format") == "q4t-default-generation-v1" &&
              Text(active, "service_id") == id &&
              Text(active, "root") == root && Text(active, "package") == path &&
              Sha(active, "manifest_sha256") == digest &&
              HasKeys(files, {"q4t", "q4t.release.json", "service.release.json",
                              "service.acceptance.json"}) &&
              Digest(Canonical(active)) == generation &&
              Canonical(Private(dir, "intent.json")) == Canonical(active),
          kChanged);
    const auto& originals = Member(base, "files");
    for (auto [name, key] :
         {std::pair{"q4t", "engine_binary_sha256"},
          {"q4t.release.json", "engine_release_sha256"},
          {"service.release.json", "service_release_sha256"},
          {"service.acceptance.json", "service_acceptance_sha256"}})
      Check(Sha(files, name) == Sha(selected, key), kChanged);
    for (auto name : {"q4t", "q4t.release.json"})
      Check(Sha(originals, name) == Sha(files, name), kChanged);
    Read(dir, "q4t", Sha(files, "q4t"), nullptr);
    std::string bytes;
    Read(dir, "q4t.release.json", Sha(files, "q4t.release.json"), &bytes);
    CheckAcceptance(state, desc, selected,
                    Metadata(dir, "service.release.json",
                             Sha(files, "service.release.json")),
                    Metadata(dir, "service.acceptance.json",
                             Sha(files, "service.acceptance.json")));
    struct stat st {};
    const bool shell = !fstatat(dir, "hosted-shell", &st, AT_SYMLINK_NOFOLLOW);
    Check(shell ? base.Has("hosted_shell") : errno == ENOENT, kChanged);
    if (shell) Link(dir, "hosted-shell", "service/engine/hosted-shell");
    Inventory(dir, shell);
    Verify();
  }

  void Verify() const {
    for (const auto& [path, fd] : roots_) {
      const auto current = profiles::Directory(path);
      struct stat a {
      }, b{};
      Check(!fstat(current.Get(), &a) && !fstat(fd, &b) &&
                a.st_dev == b.st_dev && a.st_ino == b.st_ino && Safe(a),
            kChanged);
    }
    for (const auto& [parent, name, before] : entries_) {
      struct stat now {};
      Check(!fstatat(parent, name.c_str(), &now, AT_SYMLINK_NOFOLLOW) &&
                SameFile(before, now),
            kChanged);
    }
  }

 private:
  struct Entry {
    int parent;
    std::string name;
    struct stat info;
  };

  static bool Below(const std::string& path, const std::string& parent) {
    return path == parent || path.starts_with(parent + "/");
  }
  static bool Safe(const struct stat& st) {
    return st.st_uid == geteuid() && !(st.st_mode & 0022);
  }
  int Root(const std::string& path) {
    auto dir = profiles::Directory(path);
    struct stat st {};
    Check(!fstat(dir.Get(), &st) && Safe(st), kInvalid);
    roots_.emplace_back(path, dir.Get());
    dirs_.push_back(std::move(dir));
    return dirs_.back().Get();
  }
  OwnedFd Open(int parent, const std::string& name, bool directory) {
    OwnedFd fd(
        openat(parent, name.c_str(), kRead | (directory ? O_DIRECTORY : 0)));
    struct stat st {};
    Check(fd.Get() >= 0 && !fstat(fd.Get(), &st) && Safe(st) &&
              (directory ? S_ISDIR(st.st_mode) : S_ISREG(st.st_mode)),
          kInvalid);
    entries_.push_back({parent, name, st});
    return fd;
  }
  int Directory(int parent, const std::string& name, bool private_dir = false) {
    auto fd = Open(parent, name, true);
    if (private_dir)
      Check((entries_.back().info.st_mode & 07777) == 0700, kInvalid);
    dirs_.push_back(std::move(fd));
    return dirs_.back().Get();
  }
  void Link(int parent, const char* name, const std::string& target) {
    struct stat st {};
    std::array<char, 4097> buf;
    Check(!fstatat(parent, name, &st, AT_SYMLINK_NOFOLLOW) &&
              S_ISLNK(st.st_mode) && st.st_uid == geteuid() &&
              readlinkat(parent, name, buf.data(), buf.size()) ==
                  static_cast<ssize_t>(target.size()) &&
              std::string_view(buf.data(), target.size()) == target,
          kChanged);
    entries_.push_back({parent, name, st});
  }
  void Read(int dir, const char* name, const std::string& sha,
            std::string* data) {
    auto fd = Open(dir, name, false);
    profiles::VerifyFile(fd.Get(), entries_.back().info, sha,
                         (data ? 2 : 512) * 1024 * 1024, data);
  }
  Json Metadata(int dir, const char* name, const std::string& sha) {
    std::string raw;
    Read(dir, name, sha, &raw);
    io::JsonParseLimits limits;
    limits.reject_duplicate_keys = true;
    limits.max_values = 1 << 20;
    limits.max_string_bytes = raw.size();
    Json j;
    Check(io::ParseJson(raw, &j, true, limits).ok() && j.IsObject(), kInvalid);
    return j;
  }
  Json Private(int dir, const char* file) {
    auto fd = Open(dir, file, false);
    const auto& st = entries_.back().info;
    Check((st.st_mode & 07777) == 0600 && st.st_nlink == 1 && st.st_size > 0 &&
              size_t(st.st_size) <= w::kMaxFrame,
          kInvalid);
    std::string data(st.st_size + 1, '\0');
    Check(read(fd.Get(), data.data(), data.size()) == st.st_size, kChanged);
    data.pop_back();
    Json value;
    Check(w::Parse(data, &value).ok(), kInvalid);
    return value;
  }
  std::vector<OwnedFd> dirs_;
  std::vector<std::pair<std::string, int>> roots_;
  std::vector<Entry> entries_;
};

Generation::Generation(const std::string& state, int root, const Json& desc,
                       const Json& publication)
    : files_(std::make_unique<Files>(state, root, desc, publication)) {}
Generation::~Generation() = default;
void Generation::CheckStaged(const std::string& state, int root,
                             const Json& desc, const Json& publication) {
  Files(state, root, desc, publication, true);
}
void Generation::Verify() const { files_->Verify(); }

}  // namespace q4t::service::native::deployment
