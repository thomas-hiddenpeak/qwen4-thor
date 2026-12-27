// The operator holds the installation barriers. Pin parent directories, use
// private files and fsync both the contents and the name before advancing.
#include "native_registration.h"

#include <dirent.h>
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <filesystem>

#include "../server/crypto_blocks.h"
#include "native_access.h"
#include "native_managed_model.h"
#include "native_recovery.h"

namespace q4t::service::native::registration {
namespace {
constexpr int kOpen = O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC;

struct stat Stat(int fd, bool executable = false) {
  struct stat info {};
  Check(fd >= 0 && !fstat(fd, &info) && S_ISREG(info.st_mode) &&
            info.st_uid == geteuid() && info.st_nlink == 1 &&
            (info.st_mode & 07777) == (executable ? 0700 : 0600),
        kInvalid);
  return info;
}
void Named(int dir, const std::string& name, const struct stat& expected) {
  struct stat info {};
  Check(!fstatat(dir, name.c_str(), &info, AT_SYMLINK_NOFOLLOW) &&
            profiles::SameFile(info, expected),
        kChanged);
}
std::string Bytes(int dir, const std::string& name, int fd, size_t limit,
                  bool executable = false) {
  const auto before = Stat(fd, executable);
  Check(before.st_size >= 0 && size_t(before.st_size) <= limit, kChanged);
  std::string bytes(before.st_size, '\0');
  for (size_t off = 0; off < bytes.size();) {
    auto n = pread(fd, bytes.data() + off, bytes.size() - off, off);
    if (n < 0 && errno == EINTR) continue;
    Check(n > 0, kChanged);
    off += n;
  }
  Named(dir, name, before);
  return bytes;
}
}  // namespace

Json List(std::initializer_list<Json> values) {
  Json result;
  result.type = Json::Type::kArray;
  result.array = values;
  return result;
}
void Set(Json& object, const char* key, Json value) {
  for (auto& [name, entry] : object.object)
    if (name == key) {
      entry = std::move(value);
      return;
    }
  throw std::runtime_error(kInvalid);
}
bool Same(const Json& a, const Json& b) { return Canonical(a) == Canonical(b); }

// The v28 journal uses UUIDv5(request, stage) for its idempotency keys.
// Each of the fixed names fits a single padded SHA-1 block.
std::string Transaction(const std::string& request, std::string_view stage) {
  Check(AccessUuid(request) && (stage == "prepare" || stage == "finish" ||
                                stage == "profile-migration" ||
                                stage == "version-profile-migration" ||
                                stage == "preserve-root-version-cycle"),
        kInvalid);
  uint8_t block[64]{};
  size_t n = 0;
  for (auto c : request) {
    if (c == '-') continue;
    auto& b = block[n++ / 2];
    b = (b << 4) | (c <= '9' ? c - '0' : c - 'a' + 10);
  }
  std::copy(stage.begin(), stage.end(), block + 16);
  block[16 + stage.size()] = 0x80;
  const size_t bits = (16 + stage.size()) * 8;
  block[62] = bits >> 8;
  block[63] = bits & 255;
  auto digest = crypto::kSha1Initial;
  crypto::Sha1Compress(digest, block);
  std::string out;
  for (int i = 0; i < 16; ++i) {
    if (i == 4 || i == 6 || i == 8 || i == 10) out += '-';
    uint8_t byte = digest[i / 4] >> (24 - 8 * (i % 4));
    if (i == 6) byte = (byte & 15) | 0x50;
    if (i == 8) byte = (byte & 63) | 0x80;
    constexpr auto hex = "0123456789abcdef";
    out += hex[byte >> 4];
    out += hex[byte & 15];
  }
  return out;
}

Json Identity(int fd) {
  struct stat st {};
  Check(!fstat(fd, &st) && S_ISDIR(st.st_mode) && st.st_uid == geteuid() &&
            !(st.st_mode & 0022),
        kInvalid);
  return List({Unsigned(st.st_dev), Unsigned(st.st_ino)});
}
bool Exists(int dir, const std::string& name) {
  struct stat st {};
  if (!fstatat(dir, name.c_str(), &st, AT_SYMLINK_NOFOLLOW)) return true;
  Check(errno == ENOENT, kInvalid);
  return false;
}
void Sync(int fd) { Check(!fsync(fd), kSync); }
OwnedFd Child(int dir, const std::string& name, bool create) {
  if (create) {
    Check(!mkdirat(dir, name.c_str(), 0700) || errno == EEXIST, kInvalid);
    Sync(dir);
  }
  OwnedFd child(openat(dir, name.c_str(), kOpen | O_RDONLY | O_DIRECTORY));
  struct stat st {};
  Check(!fstat(child.Get(), &st) && st.st_uid == geteuid() &&
            (st.st_mode & 07777) == 0700,
        kChanged);
  return child;
}
std::set<std::string> Names(int fd, size_t limit) {
  OwnedFd copy(openat(fd, ".", kOpen | O_RDONLY | O_DIRECTORY));
  auto close = [](DIR* dir) { closedir(dir); };
  std::unique_ptr<DIR, decltype(close)> entries(fdopendir(copy.Get()), close);
  Check(entries != nullptr, kInvalid);
  copy.Release();
  std::set<std::string> result;
  for (;;) {
    errno = 0;
    auto* row = readdir(entries.get());
    if (!row) {
      Check(!errno, kInvalid);
      return result;
    }
    std::string name = row->d_name;
    if (name != "." && name != "..") result.insert(name);
    Check(result.size() <= limit, "managed registration capacity reached");
  }
}
Json ReadOnly(int dir, const std::string& name, size_t limit,
              std::string& digest) {
  OwnedFd fd(openat(dir, name.c_str(), kOpen | O_RDONLY));
  auto data = Bytes(dir, name, fd.Get(), limit);
  digest = Digest(data);
  Json value;
  Check(w::Parse(data, &value).ok() && value.IsObject(), kInvalid);
  return value;
}
Json ReadJson(int dir, const std::string& name) {
  OwnedFd fd(openat(dir, name.c_str(), kOpen | O_RDONLY));
  auto data = Bytes(dir, name, fd.Get(), w::kMaxFrame);
  Json value;
  Check(w::Parse(data, &value).ok() && value.IsObject(), kInvalid);
  Sync(fd.Get());
  return value;
}
std::string File(const std::string& path, const std::string& hash,
                 bool executable) {
  const std::filesystem::path file(path);
  Check(AccessHash(hash) && file.is_absolute() && !file.filename().empty() &&
            path.find('\0') == std::string::npos &&
            file.lexically_normal().string() == path,
        kInvalid);
  auto parent = profiles::Directory(file.parent_path());
  OwnedFd fd(openat(parent.Get(), file.filename().c_str(), kOpen | O_RDONLY));
  struct stat info {};
  Check(!fstat(fd.Get(), &info) && S_ISREG(info.st_mode) &&
            info.st_uid == geteuid() && !(info.st_mode & 0022) &&
            (!executable || (info.st_mode & S_IXUSR)),
        kInvalid);
  std::string data;
  profiles::VerifyFile(fd.Get(), info, hash,
                       (executable ? 512 : 2) * 1024 * 1024, &data);
  Named(parent.Get(), file.filename(), info);
  return data;
}
Json Decode(const std::string& data) {
  io::JsonParseLimits limits;
  limits.reject_duplicate_keys = true;
  limits.max_values = 1 << 20;
  limits.max_string_bytes = data.size();
  Json value;
  Check(io::ParseJson(data, &value, true, limits).ok() && value.IsObject(),
        kInvalid);
  return value;
}
void Persist(int dir, const std::string& name, const std::string& data,
             const Json* old, bool executable) {
  const auto tmp = name + ".new";
  struct stat current {};
  if (Exists(dir, name)) {
    OwnedFd fd(openat(dir, name.c_str(), kOpen | O_RDONLY));
    current = Stat(fd.Get(), executable);
    const auto bytes = Bytes(dir, name, fd.Get(),
                             old ? w::kMaxFrame : data.size(), executable);
    if (bytes == data) {
      Check(!Exists(dir, tmp), kConflict);
      Sync(fd.Get());
      Sync(dir);
      return;
    }
    Check(old && Same(ReadJson(dir, name), *old), kConflict);
  } else {
    Check(!old, kChanged);
  }
  const auto mode = executable ? 0700 : 0600;
  OwnedFd fd(openat(dir, tmp.c_str(), kOpen | O_RDWR | O_CREAT, mode));
  const auto prefix = Bytes(dir, tmp, fd.Get(), data.size(), executable);
  Check(data.starts_with(prefix), kConflict);
  for (size_t offset = prefix.size(); offset < data.size();) {
    auto n =
        pwrite(fd.Get(), data.data() + offset, data.size() - offset, offset);
    if (n < 0 && errno == EINTR) continue;
    Check(n > 0, kSync);
    offset += n;
  }
  Sync(fd.Get());
  Named(dir, tmp, Stat(fd.Get(), executable));
  if (old) Named(dir, name, current);
  Check(!renameat2(dir, tmp.c_str(), dir, name.c_str(),
                   old ? 0 : RENAME_NOREPLACE),
        kSync);
  Sync(dir);
}

void CheckLink(int dir, const std::string& name, const std::string& target) {
  struct stat st {};
  char buffer[4097];
  Check(!fstatat(dir, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) &&
            S_ISLNK(st.st_mode) && st.st_uid == geteuid() &&
            target.size() < sizeof(buffer) &&
            readlinkat(dir, name.c_str(), buffer, sizeof(buffer)) ==
                static_cast<ssize_t>(target.size()) &&
            std::string_view(buffer, target.size()) == target,
        kChanged);
}
void Link(int dir, const std::string& name, const std::string& target,
          const std::string& previous) {
  const auto tmp = name + ".new";
  if (previous.empty()) {
    if (!Exists(dir, name))
      Check(!symlinkat(target.c_str(), dir, name.c_str()), kSync);
  } else {
    if (!Exists(dir, tmp))
      Check(!symlinkat(target.c_str(), dir, tmp.c_str()), kSync);
    CheckLink(dir, tmp, target);
    CheckLink(dir, name, previous);
    Check(!renameat(dir, tmp.c_str(), dir, name.c_str()), kSync);
  }
  CheckLink(dir, name, target);
  Sync(dir);
}
}  // namespace q4t::service::native::registration
