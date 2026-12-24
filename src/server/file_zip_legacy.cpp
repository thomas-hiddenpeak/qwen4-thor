#include "file_zip.h"

#include <dlfcn.h>
#include <sys/types.h>

#include <array>
#include <chrono>

#include "object_protocol.h"
#include "q4t/server/lifetime.h"

// libarchive 13 uses opaque handles. Only the compatibility worker for
// historical compression methods loads these seven C functions. The library
// receives a single member with a fixed name and a rebuilt directory.
struct archive;
struct archive_entry;

namespace q4t::server::file_detail {
namespace {
using object_detail::Error;
struct Legacy {
  archive* (*create)() = nullptr;
  int (*release)(archive*) = nullptr;
  int (*filter)(archive*) = nullptr;
  int (*format)(archive*) = nullptr;
  int (*open)(archive*, const void*, size_t) = nullptr;
  int (*header)(archive*, archive_entry**) = nullptr;
  ssize_t (*read)(archive*, void*, size_t) = nullptr;
};
Legacy& Api() {
  static Legacy api;
  return api;
}
ObjectReply Missing() {
  return Error(503, "file_package_dependency_unavailable",
               "Legacy ZIP compression codec unavailable");
}
ObjectReply Invalid() {
  return Error(400, "invalid_file_document", "Invalid document container");
}
}  // namespace

bool LegacyZipReady() { return Api().read != nullptr; }
ObjectReply LoadLegacyZip() {
  if (LegacyZipReady()) return {};
  void* handle =
      dlopen(Q4T_SYSTEM_ARCHIVE_LIBRARY, RTLD_NOW | RTLD_LOCAL | RTLD_NODELETE);
  if (!handle) return Missing();
  ScopeExit close([&] { dlclose(handle); });
  Legacy api;
#define Q4T_LOAD(member, symbol)                                               \
  api.member = reinterpret_cast<decltype(api.member)>(dlsym(handle, #symbol)); \
  if (!api.member) return Missing()
  Q4T_LOAD(create, archive_read_new);
  Q4T_LOAD(release, archive_read_free);
  Q4T_LOAD(filter, archive_read_support_filter_none);
  Q4T_LOAD(format, archive_read_support_format_zip_seekable);
  Q4T_LOAD(open, archive_read_open_memory);
  Q4T_LOAD(header, archive_read_next_header);
  Q4T_LOAD(read, archive_read_data);
#undef Q4T_LOAD
  Api() = api;
  return {};
}

ObjectReply DecodeLegacyEntry(std::string_view single_entry, size_t size,
                              const BinaryAccess& access, std::string* output) {
  if (!LegacyZipReady()) return Missing();
  auto& api = Api();
  auto* reader = api.create();
  if (!reader)
    return Error(413, "file_document_capacity",
                 "Document container capacity exceeded");
  ScopeExit close([&] { api.release(reader); });
  archive_entry* entry = nullptr;
  if (api.filter(reader) != 0 || api.format(reader) != 0 ||
      api.open(reader, single_entry.data(), single_entry.size()) != 0 ||
      api.header(reader, &entry) != 0 || !entry)
    return Invalid();
  std::array<char, 65536> chunk;
  std::string next;
  for (;;) {
    if (access.cancelled && access.cancelled())
      return Error(499, "request_cancelled", "Document extraction cancelled");
    if (std::chrono::steady_clock::now() >= access.deadline)
      return Error(408, "request_deadline_exceeded",
                   "Document extraction timed out");
    const auto n = api.read(reader, chunk.data(), chunk.size());
    if (!n) break;
    if (n < 0 || static_cast<size_t>(n) > chunk.size() ||
        static_cast<size_t>(n) > size - next.size())
      return Invalid();
    next.append(chunk.data(), n);
  }
  if (next.size() != size) return Invalid();
  *output = std::move(next);
  return {};
}
}  // namespace q4t::server::file_detail
