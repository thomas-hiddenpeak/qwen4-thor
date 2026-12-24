// Check the main model against the same inventories used in a managed
// qualification. Shard identity uses stat fields, not a full weight digest.
#include "native_state.h"

#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <filesystem>
#include <map>
#include <memory>

#include "native_access.h"
#include "q4t/trace/sha256.h"

namespace q4t::service::native {
// Input comes from the strict UTF-8 JSON parser.
std::string QuoteLedgerString(const std::string& name) {
  std::string out = "\"";
  auto hex = [&](unsigned unit) {
    out += "\\u";
    for (int shift = 12; shift >= 0; shift -= 4)
      out += "0123456789abcdef"[(unit >> shift) & 15];
  };
  constexpr std::string_view escaped = "\"\\\b\f\n\r\t";
  for (size_t i = 0; i < name.size();) {
    unsigned c = static_cast<uint8_t>(name[i++]);
    auto pos = escaped.find(static_cast<char>(c));
    if (pos != escaped.npos) {
      out += '\\';
      out += "\"\\bfnrt"[pos];
    } else if (c >= 32 && c < 127) {
      out += static_cast<char>(c);
    } else {
      if (c >= 128) {
        // The strict JSON parser has checked every continuation.
        unsigned extra = c < 224 ? 1 : c < 240 ? 2 : 3;
        Check(extra <= name.size() - i, "truncated ledger string");
        c &= 63 >> extra;
        while (extra--) c = (c << 6) | (name[i++] & 63);
      }
      if (c > 0xffff) {
        c -= 0x10000;
        hex(0xd800 + (c >> 10));
        c = 0xdc00 + (c & 1023);
      }
      hex(c);
    }
  }
  out += '"';
  return out;
}

namespace {
constexpr size_t kMaxAssets = 256;
constexpr size_t kMaxEntries = 8192;
constexpr size_t kMaxDepth = 32;
constexpr size_t kMaxJsonBytes = 512 * 1024 * 1024;
constexpr char kFormat[] = "q4t-model-inventory-v1";
constexpr char kChanged[] = "model inventory changed during inspection";
using Rows = std::map<std::string, std::string>;

// The qualification ledger sorts Unicode keys and emits compact ASCII
// JSON. The order of well-formed UTF-8 keys is also scalar value order.
std::string Key(const std::string& name) {
  Json parsed;
  Check(name.size() <= 4096 && name.find('\\') == name.npos &&
            w::Parse(Encode(w::String(name)), &parsed).ok(),
        "invalid model inventory name");
  return QuoteLedgerString(name);
}

std::string Fingerprint(const Rows& entries) {
  std::string result = "{";
  for (const auto& [name, row] : entries) {
    if (result.size() > 1) result += ',';
    result += Key(name) + ":" + row;
  }
  return Digest(result + "}");
}

uint64_t Nanos(timespec t) {
  constexpr uint64_t kSecond = 1'000'000'000;
  Check(t.tv_sec >= 0 && uint64_t(t.tv_sec) <= UINT64_MAX / kSecond - 1,
        "invalid model asset timestamp");
  return uint64_t(t.tv_sec) * kSecond + t.tv_nsec;
}

std::string Identity(const struct stat& info) {
  Check(S_ISREG(info.st_mode) && info.st_size > 0 && info.st_ino != 0,
        "expected a regular non-empty model asset");
  return Encode(w::Object({{"ctime_ns", w::Unsigned(Nanos(info.st_ctim))},
                           {"dev", w::Unsigned(info.st_dev)},
                           {"ino", w::Unsigned(info.st_ino)},
                           {"mtime_ns", w::Unsigned(Nanos(info.st_mtim))},
                           {"size", w::Unsigned(info.st_size)}}));
}

void CheckEdges(int fd, size_t size) {
  std::array<char, 4096> buffer;
  const size_t count = std::min(size, buffer.size());
  for (size_t offset : {size_t{0}, size - count}) {
    Check(pread(fd, buffer.data(), count, offset) == ssize_t(count),
          "model dependency short read");
    if (size == count) break;
  }
}

std::string MetadataHash(int fd, size_t size) {
  trace::Sha256Stream hash(size);
  std::array<uint8_t, 65536> bytes;
  while (size) {
    const size_t n = std::min(bytes.size(), size);
    Check(read(fd, bytes.data(), n) == ssize_t(n) &&
              hash.Add({bytes.data(), n}).ok(),
          "model metadata read failed");
    size -= n;
  }
  return Encode(w::String(trace::HexDigest(hash.Snapshot())));
}

struct CloseDir {
  void operator()(DIR* dir) const { closedir(dir); }
};

struct Inventory {
  Rows assets, files;
  size_t entries = 0, json_bytes = 0;
  bool weight = false, ple = false;
  bool stat_only = false;

  void Visit(OwnedFd fd, const std::string& prefix, size_t depth) {
    Check(fd.Get() >= 0 && depth <= kMaxDepth && prefix.size() < 4096,
          "invalid model directory");
    const int parent = fd.Get();
    std::unique_ptr<DIR, CloseDir> dir(fdopendir(parent));
    Check(bool(dir), "cannot inspect model directory");
    fd.Release();  // fdopendir owns parent from here.
    for (;;) {
      errno = 0;
      const auto* entry = readdir(dir.get());
      if (!entry) {
        Check(!errno, "model inventory read failed");
        break;
      }
      const std::string name(entry->d_name);
      if (name == "." || name == "..") continue;
      Check(++entries <= kMaxEntries, "model directory entry limit");
      struct stat info {};
      Check(fstatat(parent, name.c_str(), &info, AT_SYMLINK_NOFOLLOW) == 0 &&
                !S_ISLNK(info.st_mode),
            "missing or linked model input");
      const std::string path = prefix + name;
      const auto ext = std::filesystem::path(name).extension();
      constexpr int flags = O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC;
      if (ext != ".json" && ext != ".safetensors" && ext != ".bin" &&
          ext != ".tiktoken" && ext != ".txt") {
        if (S_ISDIR(info.st_mode))
          Visit(OwnedFd(openat(parent, name.c_str(), flags | O_DIRECTORY)),
                path + "/", depth + 1);
        continue;
      }
      const auto identity = Identity(info);
      Check(assets.size() < kMaxAssets && assets.emplace(path, identity).second,
            "invalid model inventory size or duplicate asset");
      if (stat_only) continue;
      OwnedFd file(openat(parent, name.c_str(), flags));
      struct stat actual {};
      Check(file.Get() >= 0 && fstat(file.Get(), &actual) == 0 &&
                Identity(actual) == identity,
            kChanged);
      if (!depth && ext == ".json") {
        Check(size_t(info.st_size) <= kMaxJsonBytes - json_bytes,
              "model metadata exceeds 512 MiB");
        json_bytes += info.st_size;
        files.emplace(path, MetadataHash(file.Get(), info.st_size));
      } else {
        CheckEdges(file.Get(), info.st_size);
      }
      Check(fstat(file.Get(), &actual) == 0 && Identity(actual) == identity,
            kChanged);
      weight |= ext == ".safetensors";
      ple |= path.starts_with("ple/");
    }
  }
};
}  // namespace

Json ModelInventory(const std::string& root) {
  auto inspect = [&](Inventory& data) {
    constexpr int flags = O_DIRECTORY | O_RDONLY | O_NOFOLLOW | O_CLOEXEC;
    data.Visit(OwnedFd(open(root.c_str(), flags)), "", 0);
  };
  Inventory list;
  inspect(list);
  Check(list.weight && list.ple && list.files.contains("config.json") &&
            list.files.contains("tokenizer.json") &&
            list.files.contains("tokenizer_config.json"),
        "incomplete main model inventory");
  // Catch a renamed input or a file added while other metadata was being
  // hashed. The operator must still keep the model immutable through use.
  Inventory observed;
  observed.stat_only = true;
  inspect(observed);
  Check(observed.assets == list.assets, kChanged);
  return w::Object(
      {{"format", w::String(kFormat)},
       {"model_files", w::Unsigned(list.files.size())},
       {"model_files_sha256", w::String(Fingerprint(list.files))},
       {"model_assets", w::Unsigned(list.assets.size())},
       {"model_assets_sha256", w::String(Fingerprint(list.assets))}});
}

void CheckModelInventory(const Json& value) {
  Check(w::HasKeys(value, {"format", "model_files", "model_files_sha256",
                           "model_assets", "model_assets_sha256"}) &&
            Text(value, "format") == kFormat &&
            Integer(value, "model_files") >= 3 &&
            Integer(value, "model_assets") <= kMaxAssets &&
            Integer(value, "model_files") < Integer(value, "model_assets") &&
            AccessHash(Text(value, "model_files_sha256")) &&
            AccessHash(Text(value, "model_assets_sha256")),
        "invalid model inventory");
}
}  // namespace q4t::service::native
