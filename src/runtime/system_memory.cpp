#include "q4t/runtime/system_memory.h"

#include <fcntl.h>
#include <linux/magic.h>
#include <sys/vfs.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <cstdio>
#include <filesystem>
#include <limits>
#include <memory>
#include <sstream>
#include <string>

namespace q4t::runtime {
namespace {
constexpr size_t kMaxMeminfoBytes = 16384;

bool ParseKilobytes(std::string_view value, uint64_t* bytes) {
  while (!value.empty() && (value.front() == ' ' || value.front() == '\t'))
    value.remove_prefix(1);
  uint64_t kb = 0;
  const char* end = value.data() + value.size();
  const auto parsed = std::from_chars(value.data(), end, kb);
  if (parsed.ec != std::errc() || parsed.ptr == end ||
      (*parsed.ptr != ' ' && *parsed.ptr != '\t') ||
      kb > std::numeric_limits<uint64_t>::max() / 1024)
    return false;
  value.remove_prefix(parsed.ptr - value.data());
  while (!value.empty() && (value.front() == ' ' || value.front() == '\t'))
    value.remove_prefix(1);
  if (!value.starts_with("kB")) return false;
  value.remove_prefix(2);
  for (char ch : value)
    if (ch != ' ' && ch != '\t') return false;
  *bytes = kb * 1024;
  return true;
}
}  // namespace

SystemMemory ParseSystemMemory(std::string_view text) {
  if (text.empty() || text.size() > kMaxMeminfoBytes || text.back() != '\n')
    return {};
  SystemMemory result;
  bool total_seen = false;
  bool available_seen = false;
  while (!text.empty()) {
    const size_t end = text.find('\n');
    const auto line = text.substr(0, end);
    text.remove_prefix(end + 1);
    bool* seen = nullptr;
    uint64_t* bytes = nullptr;
    size_t prefix = 0;
    if (line.starts_with("MemTotal:")) {
      seen = &total_seen;
      bytes = &result.total_bytes;
      prefix = 9;
    } else if (line.starts_with("MemAvailable:")) {
      seen = &available_seen;
      bytes = &result.available_bytes;
      prefix = 13;
    }
    if (seen) {
      if (*seen || !ParseKilobytes(line.substr(prefix), bytes)) return {};
      *seen = true;
    }
  }
  if (!total_seen || !available_seen || result.total_bytes == 0 ||
      result.available_bytes > result.total_bytes)
    return {};
  result.valid = true;
  return result;
}

SystemMemory ReadSystemMemory() {
  const int fd = open("/proc/meminfo", O_RDONLY | O_CLOEXEC);
  if (fd < 0) return {};
  std::array<char, kMaxMeminfoBytes + 1> buffer;
  size_t size = 0;
  bool complete = false;
  while (size < buffer.size()) {
    const ssize_t n = read(fd, buffer.data() + size, buffer.size() - size);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) {
      complete = n == 0;
      break;
    }
    size += static_cast<size_t>(n);
  }
  close(fd);
  return complete ? ParseSystemMemory({buffer.data(), size}) : SystemMemory{};
}

namespace {
enum class ReadResult { kOk, kMissing, kFailed };

ReadResult KernelText(const std::filesystem::path& path, size_t limit,
                      std::string* out) {
  out->clear();
  struct Close {
    void operator()(std::FILE* file) const { std::fclose(file); }
  };
  const int fd =
      open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
  if (fd < 0)
    return errno == ENOENT ? ReadResult::kMissing : ReadResult::kFailed;
  std::unique_ptr<std::FILE, Close> file(fdopen(fd, "r"));
  if (!file) {
    close(fd);
    return ReadResult::kFailed;
  }
  std::array<char, 4096> buffer;
  for (;;) {
    const size_t n = std::fread(buffer.data(), 1, buffer.size(), file.get());
    if (n > limit - out->size()) return ReadResult::kFailed;
    out->append(buffer.data(), n);
    if (n < buffer.size())
      return std::feof(file.get()) && !std::ferror(file.get())
                 ? ReadResult::kOk
                 : ReadResult::kFailed;
  }
}

bool AbsoluteKernelPath(std::string_view path) {
  if (path.empty() || path.front() != '/' || path.find('\0') != path.npos ||
      path.find("//") != path.npos || (path.size() > 1 && path.back() == '/'))
    return false;
  for (const auto& part : std::filesystem::path(path).relative_path())
    if (part == "." || part == "..") return false;
  return true;
}

// mountinfo uses octal escapes for spaces, tabs, newlines and backslashes.
bool MountPath(std::string_view field, std::string* decoded) {
  decoded->clear();
  for (size_t i = 0; i < field.size(); ++i) {
    if (field[i] != '\\') {
      decoded->push_back(field[i]);
      continue;
    }
    const auto code = field.substr(i + 1, 3);
    char value;
    if (code == "040")
      value = ' ';
    else if (code == "011")
      value = '\t';
    else if (code == "012")
      value = '\n';
    else if (code == "134")
      value = '\\';
    else
      return false;
    decoded->push_back(value);
    i += 3;
  }
  return AbsoluteKernelPath(*decoded);
}

std::optional<uint64_t> Counter(std::string_view text) {
  if (text.ends_with('\n')) text.remove_suffix(1);
  uint64_t value = 0;
  const auto [end, error] =
      std::from_chars(text.data(), text.data() + text.size(), value);
  if (error != std::errc{} || end != text.data() + text.size()) return {};
  return value;
}

bool LimitAt(const std::filesystem::path& path, uint64_t* headroom) {
  std::error_code error;
  if (!std::filesystem::is_directory(
          std::filesystem::symlink_status(path, error)) ||
      error)
    return false;
  std::string text;
  // Optional work must leave room below the deployment's reclaim threshold.
  // Reading only memory.max would let it throttle an otherwise healthy model.
  std::optional<uint64_t> limit;
  for (const char* key : {"memory.max", "memory.high"}) {
    const auto state = KernelText(path / key, 32, &text);
    if (state == ReadResult::kMissing) continue;  // Root or no controller.
    if (state != ReadResult::kOk) return false;
    if (text == "max\n" || text == "max") continue;
    const auto value = Counter(text);
    if (!value) return false;
    if (!limit || *value < *limit) limit = value;
  }
  if (!limit) return true;
  if (KernelText(path / "memory.current", 32, &text) != ReadResult::kOk)
    return false;
  const auto used = Counter(text);
  if (!used) return false;
  *headroom = std::min(*headroom, *used < *limit ? *limit - *used : 0);
  return true;
}
std::optional<uint64_t> ObserveCgroup(std::string_view membership,
                                      std::string_view mountinfo,
                                      bool require_kernel_mount) {
  uint64_t headroom = std::numeric_limits<uint64_t>::max();
  if (mountinfo.find(" - cgroup2 ") == mountinfo.npos) return headroom;
  if (membership.empty()) return {};
  std::string group, line;
  std::istringstream records{std::string(membership)};
  while (std::getline(records, line)) {
    const auto first = line.find(':');
    const auto second =
        first == line.npos ? line.npos : line.find(':', first + 1);
    if (second == line.npos) return {};
    const auto id = Counter(std::string_view(line).substr(0, first));
    const auto path = std::string_view(line).substr(second + 1);
    if (!id || !AbsoluteKernelPath(path)) return {};
    if (*id) continue;
    if (!group.empty() || second != first + 1) return {};
    group = path;
  }
  if (group.empty()) return headroom;
  std::string root, mount;
  std::istringstream mounts{std::string(mountinfo)};
  while (std::getline(mounts, line)) {
    if (line.find(" - cgroup2 ") == line.npos) continue;
    std::istringstream fields(line);
    std::string id, parent, device, raw_root, raw_mount, prefix, directory;
    if (!(fields >> id >> parent >> device >> raw_root >> raw_mount) ||
        !MountPath(raw_root, &prefix) || !MountPath(raw_mount, &directory))
      continue;
    if (prefix != "/" && group != prefix && !group.starts_with(prefix + '/'))
      continue;
    if (root.empty() || prefix.size() < root.size() ||
        (prefix == root && directory == "/sys/fs/cgroup")) {
      root = std::move(prefix);
      mount = std::move(directory);
    }
  }
  if (mount.empty()) return {};
  if (require_kernel_mount) {
    struct statfs info {};
    if (statfs(mount.c_str(), &info) || info.f_type != CGROUP2_SUPER_MAGIC)
      return {};
  }
  auto path = std::filesystem::path(mount);
  if (!LimitAt(path, &headroom)) return {};
  auto relative = std::string_view(group).substr(root.size());
  if (relative.starts_with('/')) relative.remove_prefix(1);
  for (const auto& component : std::filesystem::path(relative)) {
    path /= component;
    if (!LimitAt(path, &headroom)) return {};
  }
  return headroom;
}

}  // namespace

std::optional<uint64_t> ReadCgroupMemoryHeadroom(std::string_view membership,
                                                 std::string_view mountinfo) {
  return ObserveCgroup(membership, mountinfo, false);
}

bool CanAllocateOptionalMemory(uint64_t bytes) {
  if (!ReadSystemMemory().CanAllocate(bytes)) return false;
  std::string membership, mounts, after;
  if (KernelText("/proc/self/mountinfo", 1U << 20, &mounts) !=
          ReadResult::kOk ||
      mounts.empty()) {
    struct statfs info {};
    if (statfs("/sys/fs/cgroup", &info) != 0) return errno == ENOENT;
    return info.f_type != CGROUP2_SUPER_MAGIC;
  }
  if (mounts.find(" - cgroup2 ") == mounts.npos) return true;
  if (KernelText("/proc/self/cgroup", 8192, &membership) != ReadResult::kOk)
    return false;
  const auto headroom = ObserveCgroup(membership, mounts, true);
  return headroom && bytes <= *headroom &&
         KernelText("/proc/self/cgroup", 8192, &after) == ReadResult::kOk &&
         after == membership;
}

}  // namespace q4t::runtime
