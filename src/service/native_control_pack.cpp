// Assemble an independently built control kit. Never run a candidate or modify
// an existing publication. Keep the trusted verifier outside the sealed kit.
#include <fcntl.h>
#include <unistd.h>

#include <cstdio>
#include <filesystem>
#include <stdexcept>
#include <vector>

#include "native_registration.h"

namespace q4t::service::native::registration {
namespace {
namespace fs = std::filesystem;
constexpr auto kMismatch = "control image or inventory mismatch";
constexpr auto kDestination = "use a new private control package directory";
constexpr auto kUnsafe = "unsafe control package path";
struct Program {
  const char* name;
  const char* digest;
};
constexpr Program kImages[] = {
#include "control.inc"
#include "guardian.inc"
#include "ingress.inc"
#include "cuda_probe.inc"
#include "device_control.inc"
#include "resource_control.inc"
#include "control_enter.inc"
};
static_assert(std::size(kImages) == 7);

std::string Manifest() {
  auto files = Object({});
  for (const auto& [name, digest] : kImages)
    files.object.emplace_back(std::string("bin/") + name, String(digest));
  return Canonical(Object({{"format", String("q4t-managed-control-v1")},
                           {"files", files},
                           {"entry", String("bin/q4t")},
                           {"tls", Boolean(true)}})) +
         "\n";
}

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
void Images(int dir, bool private_copy, int destination = -1) {
  const auto original = Stat(dir);
  Check(!(original.st_mode & 0022), kUnsafe);
  std::set<std::string> expected;
  std::vector<struct stat> snapshots;
  for (const auto& [name, digest] : kImages) {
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
    profiles::VerifyFile(fd.Get(), st, digest, 64 * 1024 * 1024, &bytes);
    Check(bytes.starts_with("\177ELF"), kMismatch);
    if (destination >= 0) Persist(destination, name, bytes, nullptr, true);
  }
  Check(Names(dir, expected.size()) == expected, kMismatch);
  for (size_t i = 0; i < snapshots.size(); ++i)
    Named(dir, kImages[i].name, snapshots[i]);
  Check(profiles::SameFile(Stat(dir), original), kMismatch);
}

void Verify(int parent, const std::string& name, const std::string& hash) {
  Check(hash == Digest(Manifest()), kMismatch);
  auto root = Child(parent, name, false);
  const auto original = Stat(root.Get());
  Check(Names(root.Get(), 2) == std::set<std::string>{"bin", "manifest.json"},
        kMismatch);
  auto dir = Child(root.Get(), "bin", false);
  const auto bin = Stat(dir.Get());
  Images(dir.Get(), true);
  std::string observed;
  ReadOnly(root.Get(), "manifest.json", 4096, observed);
  Check(observed == hash, kMismatch);
  Named(root.Get(), "bin", bin);
  Named(parent, name.c_str(), original);
}

// A child with a new name would still invalidate an existing exact inventory.
// Walk from the actual destination descriptor, including bin and deeper paths.
void CheckDestination(int parent) {
  constexpr auto flags = O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
  OwnedFd here(openat(parent, ".", flags));
  for (int depth = 0; depth < 2048; ++depth) {
    Check(here.Get() >= 0 && !Exists(here.Get(), "manifest.json") &&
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

std::string Run(const std::string& argument, const fs::path& output,
                bool build) {
  Check(output.is_absolute() && output.lexically_normal() == output &&
            output.has_filename() && output.filename() != "." &&
            output.filename() != "..",
        kUnsafe);
  auto parent = profiles::Directory(output.parent_path());
  auto owner = Stat(parent.Get());
  Check(!(owner.st_mode & 0022), kUnsafe);
  const auto name = output.filename().string();
  const auto hash = Digest(Manifest());
  if (build) {
    CheckDestination(parent.Get());
    auto source = profiles::Directory(argument);
    const auto from = Stat(source.Get());
    Check(from.st_dev != owner.st_dev || from.st_ino != owner.st_ino,
          kDestination);
    Images(source.Get(), false);
    const auto temporary = name + ".partial";
    Check(!Exists(parent.Get(), name) &&
              !mkdirat(parent.Get(), temporary.c_str(), 0700),
          kDestination);
    auto root = Child(parent.Get(), temporary, false);
    auto bin = Child(root.Get(), "bin", true);
    Images(source.Get(), false, bin.Get());
    Persist(root.Get(), "manifest.json", Manifest());
    Verify(parent.Get(), temporary, hash);
    CheckDestination(parent.Get());
    Check(!renameat2(parent.Get(), temporary.c_str(), parent.Get(),
                     name.c_str(), RENAME_NOREPLACE),
          kDestination);
    Sync(parent.Get());
  }
  Verify(parent.Get(), name, build ? hash : argument);
  const auto actual = Stat(profiles::Directory(output.parent_path()).Get());
  Check(actual.st_dev == owner.st_dev && actual.st_ino == owner.st_ino,
        kMismatch);
  return hash;
}
}  // namespace
}  // namespace q4t::service::native::registration

int main(int argc, char** argv) {
  using namespace q4t::service::native::registration;
  const bool build = argc == 4 && std::string_view(argv[1]) == "pack";
  if (!build && (argc != 4 || std::string_view(argv[1]) != "verify")) {
    std::fputs(
        "q4t-control-pack pack ABSOLUTE_BIN_DIR NEW_PACKAGE\n"
        "q4t-control-pack verify APPROVED_SHA256 PACKAGE\n",
        stderr);
    return 2;
  }
  try {
    umask(0077);
    if (!geteuid()) throw std::runtime_error("run as the service owner");
    const auto hash = Run(argv[2], argv[3], build);
    std::printf(
        "{\"manifest_sha256\":\"%s\",\"model_actions\":false,"
        "\"deployment_authorized\":false}\n",
        hash.c_str());
    return 0;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "Control package rejected. %s\n", e.what());
    return 1;
  }
}
