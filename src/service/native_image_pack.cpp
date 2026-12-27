// Assemble a private executable set. Never run a candidate or modify
// an existing publication. Keep the trusted verifier outside the sealed kit.
#include <fcntl.h>
#include <unistd.h>

#include <cstdio>
#include <filesystem>
#include <stdexcept>
#include <vector>

#include "native_image_pack.h"
#include "native_registration.h"
#include "native_package_format.h"

namespace q4t::service::native::registration {
namespace {
namespace fs = std::filesystem;
constexpr auto kMismatch = "image or inventory mismatch";
constexpr auto kDestination = "use a new private package directory";
constexpr auto kUnsafe = "unsafe package path";
struct stat Stat(int fd) {
  struct stat st {};
  Check(!fstat(fd, &st) && st.st_uid == geteuid(), kUnsafe);
  return st;
}

void Named(int dir, const char* name, const struct stat& expected) {
  struct stat st {};
  Check(!fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) &&
            profiles::SameFile(st, expected),
        kMismatch);
}

// Keep all descriptors anchored to the same directory. For an exported kit
// reject hard links and extra files even if the recorded hashes still match.
std::vector<struct stat> Images(const ImageKit& kit, int dir, bool private_copy,
                                int destination = -1) {
  const auto original = Stat(dir);
  Check(!(original.st_mode & 0022), kUnsafe);
  std::set<std::string> expected;
  std::vector<struct stat> snapshots;
  for (const auto& [name, digest] : kit.images) {
    Check(expected.insert(name).second, kMismatch);
    OwnedFd fd(
        openat(dir, name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
    const auto st = Stat(fd.Get());
    const auto mode = st.st_mode & 07777;
    Check(
        S_ISREG(st.st_mode) && st.st_nlink == 1 &&
            (mode == 0700 || (!private_copy && (mode == 0755 || mode == 0750))),
        kUnsafe);
    snapshots.push_back(st);
    std::string bytes;
    const auto limit = std::string_view(name).starts_with("q4t-live-") ||
                               std::string_view(name) == "q4t-sip-media"
                           ? 8u << 20
                           : 64u << 20;
    profiles::VerifyFile(fd.Get(), st, digest, limit, &bytes);
    Check(bytes.starts_with("\177ELF"), kMismatch);
    if (destination >= 0) Persist(destination, name, bytes, nullptr, true);
  }
  Check(Names(dir, expected.size()) == expected, kMismatch);
  for (size_t i = 0; i < snapshots.size(); ++i)
    Named(dir, kit.images[i].name, snapshots[i]);
  Check(profiles::SameFile(Stat(dir), original), kMismatch);
  return snapshots;
}

void Verify(const ImageKit& kit, int parent, const std::string& name,
            const std::string& hash) {
  Check(hash == Digest(kit.manifest), kMismatch);
  auto root = Child(parent, name, false);
  const auto original = Stat(root.Get());
  Check(Names(root.Get(), 2) ==
            std::set<std::string>{kit.directory, "manifest.json"},
        kMismatch);
  auto dir = Child(root.Get(), kit.directory, false);
  const auto bin = Stat(dir.Get());
  Images(kit, dir.Get(), true);
  std::string observed;
  ReadOnly(root.Get(), "manifest.json", 4096, observed);
  Check(observed == hash, kMismatch);
  Named(root.Get(), kit.directory, bin);
  Named(parent, name.c_str(), original);
}

}  // namespace

// A child with a new name would still invalidate an existing exact inventory.
// Walk from the actual destination descriptor, including bin and deeper paths.
void CheckDestination(int parent) {
  constexpr auto flags = O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
  OwnedFd here(openat(parent, ".", flags));
  for (int depth = 0; depth < 2048; ++depth) {
    Check(here.Get() >= 0 && !Exists(here.Get(), "manifest.json") &&
              !Exists(here.Get(), "images.json") &&
              !Exists(here.Get(), ".q4t-publication") &&
              !Exists(here.Get(), "service-deployment.json"),
          kDestination);
    OwnedFd up(openat(here.Get(), "..", flags));
    struct stat a {
    }, b{};
    Check(!fstat(here.Get(), &a) && !fstat(up.Get(), &b), kUnsafe);
    if (a.st_dev == b.st_dev && a.st_ino == b.st_ino) return;
    here = std::move(up);
  }
  throw std::runtime_error(kUnsafe);
}

namespace {
std::string Run(const ImageKit& kit, const std::string& argument,
                const fs::path& output, bool build) {
  Check(output.is_absolute() && output.lexically_normal() == output &&
            output.has_filename() && output.filename() != "." &&
            output.filename() != "..",
        kUnsafe);
  auto parent = profiles::Directory(output.parent_path());
  auto owner = Stat(parent.Get());
  Check(!(owner.st_mode & 0022), kUnsafe);
  const auto name = output.filename().string();
  const auto hash = Digest(kit.manifest);
  if (build) {
    CheckDestination(parent.Get());
    auto source = profiles::Directory(argument);
    const auto from = Stat(source.Get());
    Check(from.st_dev != owner.st_dev || from.st_ino != owner.st_ino,
          kDestination);
    Images(kit, source.Get(), false);
    const auto temporary = name + ".partial";
    Check(!Exists(parent.Get(), name) &&
              !mkdirat(parent.Get(), temporary.c_str(), 0700),
          kDestination);
    auto root = Child(parent.Get(), temporary, false);
    auto bin = Child(root.Get(), kit.directory, true);
    Images(kit, source.Get(), false, bin.Get());
    Persist(root.Get(), "manifest.json", kit.manifest);
    Verify(kit, parent.Get(), temporary, hash);
    CheckDestination(parent.Get());
    Check(!renameat2(parent.Get(), temporary.c_str(), parent.Get(),
                     name.c_str(), RENAME_NOREPLACE),
          kDestination);
    Sync(parent.Get());
  }
  Verify(kit, parent.Get(), name, build ? hash : argument);
  const auto actual = Stat(profiles::Directory(output.parent_path()).Get());
  Check(actual.st_dev == owner.st_dev && actual.st_ino == owner.st_ino,
        kMismatch);
  return hash;
}

// The strings belong to the validated manifest. Never accept paths from it.
auto EnginePrograms(const Json& live) {
  const auto& workers = Member(live, "files");
  std::array<Program, 1 + package::kLive.size()> programs{};
  programs[0] = {"q4t", Member(live, "engine_sha256").str.c_str()};
  for (size_t i = 0; i < package::kLive.size(); ++i) {
    const auto* name = package::kLive[i];
    programs[i + 1] = {name, Member(workers, name).str.c_str()};
  }
  return programs;
}

// Bind only the executable layer. The operator supplies two independently
// approved manifest hashes. Neither is read from the output as authority.
std::string Assemble(const ImageKit& control, const std::string& control_pin,
                     const fs::path& control_root,
                     const std::string& engine_pin, const fs::path& engine_root,
                     const fs::path& output, bool build) {
  Check(control_pin == Digest(control.manifest), kMismatch);
  auto serve = Decode(control.manifest);
  auto live = Decode(File(engine_root / "manifest.json", engine_pin));
  auto images = package::Images(serve, live);
  Check(package::Pin(live) == engine_pin, kMismatch);
  const auto programs = EnginePrograms(live);
  ImageKit engine{"q4t-engine-pack", "engine", programs,
                  Canonical(live) + "\n"};
  Run(control, control_pin, control_root, false);
  Run(engine, engine_pin, engine_root, false);

  Check(output.is_absolute() && output.lexically_normal() == output &&
            output.has_filename() && output.filename() != "." &&
            output.filename() != "..",
        kUnsafe);
  auto parent = profiles::Directory(output.parent_path());
  const auto owner = Stat(parent.Get());
  Check(!(owner.st_mode & 0022), kUnsafe);
  const auto name = output.filename().string();
  const auto hash = package::Pin(images);
  auto verify = [&](const std::string& target) {
    auto root = Child(parent.Get(), target, false);
    const auto start = Stat(root.Get());
    Check(Names(root.Get(), 3) ==
              std::set<std::string>{"images.json", "bin", "engine"},
          kMismatch);
    auto bin = Child(root.Get(), "bin", false);
    auto payload = Child(root.Get(), "engine", false);
    const auto a = Stat(bin.Get()), b = Stat(payload.Get());
    Images(control, bin.Get(), true);
    Images(engine, payload.Get(), true);
    std::string digest;
    ReadOnly(root.Get(), "images.json", 4096, digest);
    Check(digest == hash, kMismatch);
    Named(root.Get(), "bin", a);
    Named(root.Get(), "engine", b);
    Named(parent.Get(), target.c_str(), start);
  };
  if (build) {
    CheckDestination(parent.Get());
    const auto partial = name + ".partial";
    Check(!Exists(parent.Get(), name) &&
              !mkdirat(parent.Get(), partial.c_str(), 0700),
          kDestination);
    auto root = Child(parent.Get(), partial, false);
    auto copy = [&](const ImageKit& kit, const fs::path& src) {
      auto input = profiles::Directory(src / kit.directory);
      auto out = Child(root.Get(), kit.directory, true);
      Images(kit, input.Get(), true, out.Get());
    };
    copy(control, control_root);
    copy(engine, engine_root);
    Persist(root.Get(), "images.json", Canonical(images) + "\n");
    verify(partial);
    CheckDestination(parent.Get());
    Check(!renameat2(parent.Get(), partial.c_str(), parent.Get(), name.c_str(),
                     RENAME_NOREPLACE),
          kDestination);
    Sync(parent.Get());
  }
  verify(name);
  const auto actual = Stat(profiles::Directory(output.parent_path()).Get());
  Check(actual.st_dev == owner.st_dev && actual.st_ino == owner.st_ino,
        kMismatch);
  return hash;
}

// Both sets must remain in place for the same check. Verify the content
// against independent pins and retain the inode metadata until both roles
// have been read. Nothing in either candidate is executed.
class PairMember {
 public:
  PairMember(const ImageKit& control, const std::string& pin,
             const fs::path& path)
      : path_(path),
        pin_(pin),
        root_(profiles::Directory(path)),
        bin_(Child(root_.Get(), "bin", false)),
        engine_(Child(root_.Get(), "engine", false)) {
    const auto parent = profiles::Directory(path.parent_path());
    parent_stat_ = Stat(parent.Get());
    Check(!(parent_stat_.st_mode & 0022), kUnsafe);
    root_stat_ = Stat(root_.Get());
    bin_stat_ = Stat(bin_.Get());
    engine_stat_ = Stat(engine_.Get());
    Check((root_stat_.st_mode & 07777) == 0700 &&
              (bin_stat_.st_mode & 07777) == 0700 &&
              (engine_stat_.st_mode & 07777) == 0700 &&
              Names(root_.Get(), 3) ==
                  std::set<std::string>{"images.json", "bin", "engine"},
          kMismatch);
    Check(!fstatat(root_.Get(), "images.json", &manifest_, AT_SYMLINK_NOFOLLOW),
          kMismatch);
    std::string observed;
    auto record = ReadOnly(root_.Get(), "images.json", 4096, observed);
    Check(observed == pin && package::Pin(record) == pin, kMismatch);
    live_ = Member(record, "live_workers");
    Check(Same(record, package::Images(Decode(control.manifest), live_)),
          kMismatch);
    const auto programs = EnginePrograms(live_);
    control_files_ = Images(control, bin_.Get(), true);
    engine_files_ = Images({"q4t-engine-pack", "engine", programs, {}},
                           engine_.Get(), true);
  }
  void Finish(const ImageKit& control) const {
    for (size_t i = 0; i < control.images.size(); ++i)
      Named(bin_.Get(), control.images[i].name, control_files_.at(i));
    const auto programs = EnginePrograms(live_);
    for (size_t i = 0; i < programs.size(); ++i)
      Named(engine_.Get(), programs[i].name, engine_files_.at(i));
    Named(root_.Get(), "images.json", manifest_);
    Named(root_.Get(), "bin", bin_stat_);
    Named(root_.Get(), "engine", engine_stat_);
    const auto parent = profiles::Directory(path_.parent_path());
    Check(profiles::SameFile(Stat(parent.Get()), parent_stat_), kMismatch);
    Named(parent.Get(), path_.filename().c_str(), root_stat_);
  }
  const Json& Workers() const { return Member(live_, "files"); }
  std::string Engine() const { return Sha(live_, "engine_sha256"); }
  Json Report() const {
    return Object(
        {{"images_sha256", String(pin_)}, {"engine_sha256", String(Engine())}});
  }

 private:
  fs::path path_;
  std::string pin_;
  OwnedFd root_, bin_, engine_;
  struct stat parent_stat_, root_stat_, manifest_, bin_stat_, engine_stat_;
  std::vector<struct stat> control_files_, engine_files_;
  Json live_;
};

}  // namespace

std::string VerifyImagePair(const ImageKit& control,
                            const std::string& primary_pin,
                            const std::string& primary_dir,
                            const std::string& fallback_pin,
                            const std::string& fallback_dir) {
  const PairMember primary(control, primary_pin, primary_dir);
  const PairMember fallback(control, fallback_pin, fallback_dir);
  Check(primary.Engine() != fallback.Engine(),
        "expected distinct engine programs");
  Check(Same(primary.Workers(), fallback.Workers()), "different Live workers");
  primary.Finish(control);
  fallback.Finish(control);
  return Canonical(
      Object({{"format", String("q4t-managed-image-pair-v1")},
              {"control_manifest_sha256", String(Digest(control.manifest))},
              {"live_worker_files", primary.Workers()},
              {"primary", primary.Report()},
              {"fallback", fallback.Report()},
              {"model_actions", Boolean(false)},
              {"deployment_authorized", Boolean(false)}}));
}

int RunImageTool(int argc, char** argv, const ImageKit& kit) {
  const bool pair = std::string_view(kit.directory) == "bin" && argc == 6 &&
                    std::string_view(argv[1]) == "verify-pair";
  const bool combined = std::string_view(kit.directory) == "bin" && argc == 7 &&
                        (std::string_view(argv[1]) == "assemble" ||
                         std::string_view(argv[1]) == "verify-images");
  const bool build = argc == 4 && std::string_view(argv[1]) == "pack";
  if (!pair && !combined && !build &&
      (argc != 4 || std::string_view(argv[1]) != "verify")) {
    std::fprintf(stderr,
                 "%s pack ABSOLUTE_BIN_DIR NEW_PACKAGE\n"
                 "%s verify APPROVED_SHA256 PACKAGE\n",
                 kit.tool, kit.tool);
    if (std::string_view(kit.directory) == "bin")
      std::fprintf(stderr,
                   "%s assemble|verify-images CONTROL_SHA CONTROL_DIR "
                   "ENGINE_SHA ENGINE_DIR DIRECTORY\n"
                   "%s verify-pair PRIMARY_IMAGES_SHA PRIMARY_DIR "
                   "FALLBACK_IMAGES_SHA FALLBACK_DIR\n",
                   kit.tool, kit.tool);
    return 2;
  }
  try {
    umask(0077);
    if (!geteuid()) throw std::runtime_error("run as the service owner");
    if (pair) {
      std::puts(
          VerifyImagePair(kit, argv[2], argv[3], argv[4], argv[5]).c_str());
      return 0;
    }
    if (combined) {
      const auto hash =
          Assemble(kit, argv[2], argv[3], argv[4], argv[5], argv[6],
                   std::string_view(argv[1]) == "assemble");
      std::printf(
          "{\"images_sha256\":\"%s\",\"model_actions\":false,"
          "\"deployment_authorized\":false}\n",
          hash.c_str());
      return 0;
    }
    const auto hash = Run(kit, argv[2], argv[3], build);
    std::printf(
        "{\"manifest_sha256\":\"%s\",\"model_actions\":false,"
        "\"deployment_authorized\":false}\n",
        hash.c_str());
    return 0;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "%s rejected package. %s\n", kit.tool, e.what());
    return 1;
  }
}
}  // namespace q4t::service::native::registration
