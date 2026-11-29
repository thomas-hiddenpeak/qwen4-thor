#include "managed_chatkit_key.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <cstdlib>
#include <mutex>
#include <string>

#include "q4t/service/guardian_process.h"

namespace q4t::server {
namespace {
using service::OwnedFd;

bool Private(int fd, mode_t type, mode_t mode, struct stat* info) {
  return fstat(fd, info) == 0 && (info->st_mode & S_IFMT) == type &&
         (info->st_mode & 07777) == mode && info->st_uid == geteuid();
}

bool WriteKey(int fd) {
  CryptoKey key{};
  const bool random = CryptoRandom(key) == CryptoResult::kOk;
  size_t pos = 0;
  while (random && pos < key.size()) {
    const auto n = write(fd, key.data() + pos, key.size() - pos);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) break;
    pos += static_cast<size_t>(n);
  }
  CryptoWipe(key);
  return pos == key.size() && fchmod(fd, 0600) == 0 && fsync(fd) == 0;
}

// A concurrent first issuer can win publication. Never replace a live key or
// repair malformed existing material by silently invalidating outstanding
// grants.
bool Publish(int dir, const char* name) {
  OwnedFd anon(openat(dir, ".", O_TMPFILE | O_CLOEXEC | O_RDWR, 0600));
  if (anon.Get() >= 0) {
    if (!WriteKey(anon.Get())) return false;
    const auto fd = "/proc/self/fd/" + std::to_string(anon.Get());
    if (linkat(AT_FDCWD, fd.c_str(), dir, name, AT_SYMLINK_FOLLOW) == 0 ||
        errno == EEXIST)
      return true;
    if (errno != EOPNOTSUPP && errno != EPERM && errno != ENOENT) return false;
  }
  // Some local filesystems lack unnamed temporary files. Anchor mkostemp to
  // the already opened directory and publish the fully synced file exclusively.
  auto path = "/proc/self/fd/" + std::to_string(dir) + "/.chatkit-key-XXXXXX";
  OwnedFd temp(mkostemp(path.data(), O_CLOEXEC));
  if (temp.Get() < 0) return false;
  const auto* entry = path.c_str() + path.rfind('/') + 1;
  if (WriteKey(temp.Get())) {
    if (renameat2(dir, entry, dir, name, RENAME_NOREPLACE) == 0) return true;
    const bool exists = errno == EEXIST;
    unlinkat(dir, entry, 0);
    return exists;
  }
  unlinkat(dir, entry, 0);
  return false;
}

bool ReadCommittedKey(const char* path, bool issue, CryptoKey* key) {
  if (!path || path[0] != '/' || !key) return false;
  const std::string file(path);
  const auto slash = file.rfind('/');
  if (slash == 0 || slash + 1 == file.size()) return false;
  const auto* name = file.c_str() + slash + 1;
  OwnedFd dir(open(file.substr(0, slash).c_str(),
                   O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
  struct stat info {};
  if (dir.Get() < 0 || !Private(dir.Get(), S_IFDIR, 0700, &info)) return false;
  constexpr int flags = O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW;
  OwnedFd input(openat(dir.Get(), name, flags));
  if (input.Get() < 0) {
    if (errno != ENOENT || !issue || !Publish(dir.Get(), name)) return false;
    input.Reset(openat(dir.Get(), name, flags));
  }
  if (input.Get() < 0 || !Private(input.Get(), S_IFREG, 0600, &info) ||
      info.st_nlink != 1 || info.st_size != static_cast<off_t>(key->size()))
    return false;
  size_t pos = 0;
  while (pos < key->size()) {
    const auto n = read(input.Get(), key->data() + pos, key->size() - pos);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) return false;
    pos += static_cast<size_t>(n);
  }
  // Also covers the short interval after another first issuer published but
  // before that issuer could acknowledge directory durability.
  return fsync(dir.Get()) == 0;
}
struct CachedKey {
  std::mutex mutex;
  std::string path;
  CryptoKey bytes{};
  ~CachedKey() { CryptoWipe(bytes); }
};
}  // namespace

bool LoadManagedChatKitKey(const char* path, bool issue, CryptoKey* key) {
  if (!path || !*path || !key) return false;
  // The deployment key is immutable for the lifetime of an individual
  // service. Successful browser requests do no filesystem I/O after first
  // use. Access-policy rotation and per-session cancellation are checked live.
  static CachedKey cache;
  {
    std::lock_guard lock(cache.mutex);
    if (cache.path == path) {
      *key = cache.bytes;
      return true;
    }
  }
  if (!ReadCommittedKey(path, issue, key)) return false;
  std::lock_guard lock(cache.mutex);
  cache.path = path;
  cache.bytes = *key;
  return true;
}
}  // namespace q4t::server
