#include "file_zip.h"

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <limits>
#include <set>
#include <utility>

#include "object_protocol.h"
#include "q4t/io/deflate.h"
#include "q4t/io/inflate.h"
#include "q4t/io/zip_decode.h"
#include "q4t/server/http_response.h"

namespace q4t::server::file_detail {
namespace {
using object_detail::Error;
using View = std::string_view;
constexpr uint32_t kLocal = 0x04034b50;
constexpr uint32_t kCentral = 0x02014b50;
constexpr uint32_t kEnd = 0x06054b50;
constexpr uint32_t kDescriptor = 0x08074b50;
constexpr uint32_t kZip64End = 0x06064b50;
constexpr uint32_t kZip64Locator = 0x07064b50;

ObjectReply Live(const BinaryAccess& access) {
  if (access.cancelled && access.cancelled())
    return Error(499, "request_cancelled", "Document extraction cancelled");
  if (std::chrono::steady_clock::now() >= access.deadline)
    return Error(408, "request_deadline_exceeded",
                 "Document extraction timed out");
  return {};
}
struct Invalid {};
struct Capacity {};
void Check(bool valid) {
  if (!valid) throw Invalid{};
}
View Slice(View data, size_t offset, size_t count) {
  Check(offset <= data.size() && count <= data.size() - offset);
  return data.substr(offset, count);
}
uint16_t U16(View data, size_t offset) {
  auto bytes = Slice(data, offset, 2);
  return static_cast<uint8_t>(bytes[0]) | (static_cast<uint8_t>(bytes[1]) << 8);
}
uint32_t U32(View data, size_t offset) {
  return U16(data, offset) | (uint32_t{U16(data, offset + 2)} << 16);
}
uint64_t U64(View data, size_t offset) {
  return U32(data, offset) | (uint64_t{U32(data, offset + 4)} << 32);
}
void Put16(std::string* dst, uint16_t value) {
  dst->push_back(static_cast<char>(value));
  dst->push_back(static_cast<char>(value >> 8));
}
void Put32(std::string* dst, uint32_t value) {
  Put16(dst, value);
  Put16(dst, value >> 16);
}

struct Directory {
  size_t prefix;
  View index;
  uint64_t count;
};
Directory Locate(View bytes) {
  Check(bytes.size() >= 22);
  size_t end = bytes.size() - 22;
  for (;;) {
    if (U32(bytes, end) == kEnd &&
        U16(bytes, end + 20) == bytes.size() - end - 22)
      break;
    Check(end && bytes.size() - end - 22 < UINT16_MAX);
    --end;
  }
  Check(!U16(bytes, end + 4) && !U16(bytes, end + 6));
  uint64_t count = U16(bytes, end + 10);
  Check(count == U16(bytes, end + 8));
  uint64_t size = U32(bytes, end + 12), offset = U32(bytes, end + 16);
  if (end >= 20 && U32(bytes, end - 20) == kZip64Locator) {
    const auto locator = end - 20;
    Check(U32(bytes, locator + 4) == 0 && U32(bytes, locator + 16) == 1);
    end = U64(bytes, locator + 8);
    Check(end <= locator && locator - end >= 56 &&
          U32(bytes, end) == kZip64End);
    Check(U64(bytes, end + 4) == locator - end - 12 && !U32(bytes, end + 16) &&
          !U32(bytes, end + 20));
    const auto entries = U64(bytes, end + 32);
    Check(entries == U64(bytes, end + 24) &&
          (count == UINT16_MAX || count == entries));
    count = entries;
    const auto length = U64(bytes, end + 40), start = U64(bytes, end + 48);
    Check((size == UINT32_MAX || size == length) &&
          (offset == UINT32_MAX || offset == start));
    size = length;
    offset = start;
  }
  Check(count && size <= end && offset <= end - size && count <= size / 46);
  return {end - size - offset, Slice(bytes, end - size, size), count};
}

struct Entry {
  View raw, name, payload;
  uint64_t size = 0, compressed = 0, offset = 0;
  uint32_t crc = 0;
  uint16_t flags = 0, method = 0;
  bool directory = false;
  bool unicode = false;
};
void Extra(View extra, bool central, uint16_t disk, Entry* e) {
  bool sizes = false;
  const bool zip64 =
      e->size == UINT32_MAX || e->compressed == UINT32_MAX ||
      (central && (e->offset == UINT32_MAX || disk == UINT16_MAX));
  while (!extra.empty()) {
    const auto id = U16(extra, 0);
    const auto field = Slice(extra, 4, U16(extra, 2));
    extra.remove_prefix(field.size() + 4);
    if (id == 1) {
      Check(!sizes);
      sizes = true;
      size_t pos = 0;
      auto expand = [&](uint64_t* n) {
        if (*n == UINT32_MAX) {
          *n = U64(field, pos);
          pos += 8;
        }
      };
      expand(&e->size);
      expand(&e->compressed);
      if (central) expand(&e->offset);
      if (disk == UINT16_MAX) Check(U32(field, pos) == 0);
    } else if (id == 0x7075 && field.size() >= 5 && field.front() == 1 &&
               U32(field, 1) == io::PngCrc32(e->raw)) {
      Check(!e->unicode);
      e->unicode = true;
      e->name = field.substr(5);
    } else if (id == 0x756e) {
      const auto type = U16(field, 4) & 0170000;
      Check((!type || type == 0100000 || type == 0040000) &&
            field.size() == 14);
    } else if (id == 0x000d) {
      Check(field.size() <= 12);
    }
  }
  Check(!zip64 || sizes);
}
Entry Central(View* records) {
  const auto data = *records;
  Check(U32(data, 0) == kCentral);
  Entry e;
  e.flags = U16(data, 8);
  e.method = U16(data, 10);
  // Encrypted, patched data, masked headers and reserved flags are invalid.
  Check(!(e.flags & ~0x080e));
  e.crc = U32(data, 16);
  e.compressed = U32(data, 20);
  e.size = U32(data, 24);
  e.offset = U32(data, 42);
  const auto disk = U16(data, 34);
  Check(!disk || disk == UINT16_MAX);
  e.raw = e.name = Slice(data, 46, U16(data, 28));
  const auto extra = Slice(data, 46 + e.raw.size(), U16(data, 30));
  const auto length = 46 + e.raw.size() + extra.size() + U16(data, 32);
  Check(length <= data.size());
  records->remove_prefix(length);
  Extra(extra, true, disk, &e);
  const auto os = U16(data, 4) >> 8;
  const auto attributes = U32(data, 38);
  const auto type = (os == 3 || os == 19) ? (attributes >> 16) & 0170000 : 0;
  Check(!type || type == 0100000 || type == 0040000);
  e.directory = type == 0040000 || (attributes & 16) || e.raw.ends_with('/');
  Check((!e.directory || e.size == 0) &&
        ValidPackageMemberName(e.raw, e.directory) &&
        ValidPackageMemberName(e.name, e.directory) &&
        (!e.unicode || detail::NormalizeUtf8(e.name) == e.name));
  return e;
}
bool Descriptor(View bytes, const Entry& e, bool wide) {
  if (bytes.size() < 12 || U32(bytes, 0) != e.crc) return false;
  if (wide)
    return bytes.size() >= 20 && U64(bytes, 4) == e.compressed &&
           U64(bytes, 12) == e.size;
  return U32(bytes, 4) == e.compressed && U32(bytes, 8) == e.size;
}
void Local(View block, Entry* e) {
  Check(U32(block, 0) == kLocal && U16(block, 6) == e->flags &&
        U16(block, 8) == e->method);
  Entry local;
  local.crc = U32(block, 14);
  local.compressed = U32(block, 18);
  local.size = U32(block, 22);
  local.raw = local.name = Slice(block, 30, U16(block, 26));
  Check(local.raw == e->raw);
  const auto extra = Slice(block, 30 + local.raw.size(), U16(block, 28));
  // Empty ZIP64 members also fit a 32-bit prefix. Decide the width
  // before expanding the local placeholders and check the entire record.
  const bool wide = local.size == UINT32_MAX || local.compressed == UINT32_MAX;
  Extra(extra, false, 0, &local);
  // Legacy member identity comes from the local header. A central-only
  // Unicode hint must not rename a stored skill or an Office relationship.
  if (local.unicode && e->unicode) Check(local.name == e->name);
  Check(ValidPackageMemberName(local.name, e->directory) &&
        detail::NormalizeUtf8(local.name) == local.name);
  e->name = local.name;
  if (e->directory && e->name.ends_with('/')) e->name.remove_suffix(1);
  const auto prefix = 30 + local.raw.size() + extra.size();
  e->payload = Slice(block, prefix, e->compressed);
  const bool descriptor = e->flags & 8;
  Check(
      (local.crc == e->crc || (descriptor && !local.crc)) &&
      (local.size == e->size || (descriptor && !local.size)) &&
      (local.compressed == e->compressed || (descriptor && !local.compressed)));
  if (descriptor) {
    const auto after = block.substr(prefix + e->compressed);
    Check(Descriptor(after, *e, wide) ||
          (U32(after, 0) == kDescriptor &&
           Descriptor(after.substr(4), *e, wide)));
  }
}

// Skill ZIPs use the original DOS epoch, empty timestamp, uid/gid zero,
// regular-file permissions and signed data descriptors. The same record
// builder can frame one validated legacy payload under a fixed local name.
void Record(const Entry& e, bool central, std::string* bytes) {
  constexpr View extra("UT\x01\0\0ux\x0b\0\x01\x04\0\0\0\0\x04\0\0\0\0", 20);
  Put32(bytes, central ? kCentral : kLocal);
  if (central) Put16(bytes, 0x0314);
  Put16(bytes, 20);
  Put16(bytes, e.flags);
  Put16(bytes, e.method);
  Put16(bytes, 0);
  Put16(bytes, 33);
  const bool descriptor = !central && (e.flags & 8);
  Put32(bytes, descriptor ? 0 : e.crc);
  Put32(bytes, descriptor ? 0 : e.compressed);
  Put32(bytes, e.size);
  Put16(bytes, e.name.size());
  Put16(bytes, extra.size());
  if (central) {
    Put16(bytes, 0);
    Put16(bytes, 0);
    Put16(bytes, 0);
    Put32(bytes, 0100644u << 16);
    Put32(bytes, e.offset);
  }
  bytes->append(e.name);
  bytes->append(extra);
  if (!central) {
    bytes->append(e.payload);
    if (descriptor) {
      Put32(bytes, kDescriptor);
      Put32(bytes, e.crc);
      Put32(bytes, e.compressed);
      Put32(bytes, e.size);
    }
  }
}
void End(uint16_t count, uint32_t offset, std::string* bytes) {
  const auto size = bytes->size() - offset;
  Put32(bytes, kEnd);
  Put16(bytes, 0);
  Put16(bytes, 0);
  Put16(bytes, count);
  Put16(bytes, count);
  Put32(bytes, size);
  Put32(bytes, offset);
  Put16(bytes, 0);
}
ObjectReply Expand(const Entry& e, const BinaryAccess& access,
                   std::string* value) {
  if (!e.method) {
    Check(e.size == e.compressed);
    for (size_t i = 0; i < e.size; i += 65536) {
      if (auto r = Live(access); !r.ok()) return r;
      value->append(e.payload.substr(i, 65536));
    }
  } else {
    ObjectReply live;
    const io::ZipActive active = [&] {
      live = Live(access);
      return live.ok();
    };
    io::ZipDecoded decoded = io::ZipDecoded::kLegacy;
    if (e.method == 8) {
      decoded = io::InflateRaw(e.payload, e.size, active, value)
                    ? io::ZipDecoded::kOk
                    : io::ZipDecoded::kInvalid;
    } else if (e.method == 12) {
      decoded = io::ReadBzip2(e.payload, e.size, active, value);
    } else if (e.method == 93) {
      decoded = io::ReadZipZstd(e.payload, e.size, active, value);
    } else if (e.method == 95) {
      decoded = io::ReadZipXz(e.payload, e.size, active, value);
    } else if (e.method == 14) {
      decoded =
          io::ReadZipLzma(e.payload, e.size, (e.flags & 2) != 0, active, value);
    }
    if (!live.ok()) return live;
    Check(decoded != io::ZipDecoded::kInvalid);
    if (decoded == io::ZipDecoded::kLegacy) {
      if (!LegacyZipReady())
        return Error(503, kLegacyZipRequired,
                     "Legacy ZIP method requires isolated codec");
      Entry member = e;
      member.name = "entry";
      member.flags &= 6;
      member.offset = 0;
      std::string wrapped;
      wrapped.reserve(e.compressed + 160);
      Record(member, false, &wrapped);
      const auto start = wrapped.size();
      Record(member, true, &wrapped);
      End(1, start, &wrapped);
      auto r = DecodeLegacyEntry(wrapped, e.size, access, value);
      if (!r.ok()) return r;
    }
  }
  Check(value->size() == e.size && io::PngCrc32(*value) == e.crc);
  return {};
}

ObjectReply Extract(View bytes, const PackageLimits& limits,
                    const BinaryAccess& access, Package* output,
                    std::vector<std::string>* directory_names) {
  if (bytes.size() > kFileInputBytes) throw Capacity{};
  if (auto r = Live(access); !r.ok()) return r;
  auto dir = Locate(bytes);
  size_t end = dir.index.data() - bytes.data() - dir.prefix;
  if (dir.count > limits.max_entries) throw Capacity{};
  std::vector<Entry> entries;
  entries.reserve(dir.count);
  std::set<View> names;
  uint64_t remaining = limits.max_bytes;
  bool legacy = false;
  for (uint64_t i = 0; i < dir.count; ++i) {
    if (auto r = Live(access); !r.ok()) return r;
    auto entry = Central(&dir.index);
    if (entry.size > limits.max_entry_bytes || entry.size > remaining)
      throw Capacity{};
    remaining -= entry.size;
    if (entry.method != 0 && entry.method != 8) {
      Check(entry.method == 12 || entry.method == 14 || entry.method == 93 ||
            entry.method == 95 || entry.method == 98);
      legacy |= entry.method == 98;
    }
    entries.push_back(entry);
  }
  Check(dir.index.empty());
  std::sort(entries.begin(), entries.end(),
            [](const Entry& a, const Entry& b) { return a.offset < b.offset; });
  for (auto it = entries.rbegin(); it != entries.rend(); ++it) {
    Check(it->offset < end);
    Local(Slice(bytes, dir.prefix + it->offset, end - it->offset), &*it);
    Check(names.insert(it->name).second);
    end = it->offset;
  }
  if (legacy && !LegacyZipReady())
    return Error(503, kLegacyZipRequired,
                 "Legacy ZIP method requires isolated codec");
  Package files;
  std::vector<std::string> directories;
  for (const auto& entry : entries) {
    if (auto r = Live(access); !r.ok()) return r;
    PackageEntry item{std::string(entry.name), {}};
    if (auto r = Expand(entry, access, &item.bytes); !r.ok()) return r;
    if (!entry.directory)
      files.push_back(std::move(item));
    else if (directory_names)
      directories.push_back(std::move(item.name));
  }
  Check(!files.empty());
  if (auto r = Live(access); !r.ok()) return r;
  *output = std::move(files);
  if (directory_names) *directory_names = std::move(directories);
  return {};
}
}  // namespace

ObjectReply ReadPackage(std::string_view bytes, const PackageLimits& limits,
                        const BinaryAccess& access, Package* output,
                        std::vector<std::string>* directory_names) {
  if (output) output->clear();
  if (!output || !ValidPackageLimits(limits))
    return Error(500, "file_document_budget_invalid",
                 "Invalid container budget");
  try {
    return Extract(bytes, limits, access, output, directory_names);
  } catch (const Invalid&) {
    return Error(400, "invalid_file_document", "Invalid document container");
  } catch (const Capacity&) {
    return Error(413, "file_document_capacity",
                 "Document container capacity exceeded");
  }
}

ObjectReply WriteSkillZip(const Package& files, const BinaryAccess& access,
                          size_t limit, std::string* archive) {
  auto capacity = [] {
    return Error(413, "skill_bundle_capacity", "Skill bundle exceeds capacity");
  };
  if (!archive || limit > UINT32_MAX || files.size() > UINT16_MAX ||
      files.empty() || limit < 22)
    return capacity();
  std::string bytes, central;
  size_t remaining = limit - 22;
  for (const auto& file : files) {
    if (auto r = Live(access); !r.ok()) return r;
    // Local and central headers, both extra fields and a signed descriptor.
    const auto overhead = 30 + 46 + 40 + 16 + 2 * file.name.size();
    if (file.name.size() > UINT16_MAX || file.bytes.size() > UINT32_MAX ||
        overhead > remaining)
      return capacity();
    remaining -= overhead;
    std::string compressed;
    if (!io::EncodeZlib(file.bytes, remaining + 6, &compressed))
      return capacity();
    Entry entry;
    entry.flags = 8;
    if (std::any_of(file.name.begin(), file.name.end(),
                    [](unsigned char c) { return c >= 128; }))
      entry.flags |= 0x0800;
    entry.method = 8;
    entry.crc = io::PngCrc32(file.bytes);
    entry.size = file.bytes.size();
    entry.name = file.name;
    entry.offset = bytes.size();
    // The zlib wrapper contains a two-byte header and four-byte Adler-32.
    entry.payload = View(compressed).substr(2, compressed.size() - 6);
    entry.compressed = entry.payload.size();
    if (entry.compressed > remaining) return capacity();
    remaining -= entry.compressed;
    Record(entry, false, &bytes);
    Record(entry, true, &central);
  }
  const auto offset = bytes.size();
  bytes += central;
  End(files.size(), offset, &bytes);
  if (bytes.size() > limit) return capacity();
  if (auto r = Live(access); !r.ok()) return r;
  *archive = std::move(bytes);
  return {};
}
}  // namespace q4t::server::file_detail
