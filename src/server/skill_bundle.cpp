#include "skill_bundle.h"

#include <algorithm>
#include <set>

#include "file_zip.h"
#include "object_protocol.h"

namespace q4t::server::skill_detail {
namespace {
using object_detail::Error;
ObjectReply Invalid() {
  return Error(400, "invalid_skill_bundle",
               "Expected one skill root and SKILL.md");
}
ObjectReply Capacity() {
  return Error(413, "skill_bundle_capacity", "Skill bundle exceeds capacity");
}
ObjectReply CheckRequest(const BinaryAccess& access) {
  if (access.cancelled && access.cancelled())
    return Error(499, "request_cancelled", "Skill processing cancelled");
  if (std::chrono::steady_clock::now() >= access.deadline)
    return Error(408, "request_deadline_exceeded",
                 "Skill processing timed out");
  return {};
}
bool IsManifest(std::string_view leaf) {
  constexpr std::string_view name = "skill.md";
  if (leaf.size() != name.size()) return false;
  for (size_t i = 0; i < name.size(); ++i) {
    char c = leaf[i];
    if (c >= 'A' && c <= 'Z') c = static_cast<char>(c + ('a' - 'A'));
    if (c != name[i]) return false;
  }
  return true;
}
ObjectReply Inspect(const file_detail::Package& files,
                    const BinaryAccess& access, Manifest* output) {
  if (files.empty()) return Invalid();
  if (files.size() > kSkillMaxFiles) return Capacity();
  std::string_view root;
  const file_detail::PackageEntry* manifest = nullptr;
  std::set<std::string_view> names, directories;
  size_t total = 0;
  for (const auto& entry : files) {
    if (auto status = CheckRequest(access); !status.ok()) return status;
    const std::string_view name = entry.name;
    const auto slash = name.find('/');
    if (!file_detail::ValidPackageMemberName(name, false) ||
        slash == name.npos || directories.contains(name) ||
        !names.insert(name).second)
      return Invalid();
    if (root.empty()) root = name.substr(0, slash);
    if (name.substr(0, slash) != root) return Invalid();
    for (size_t i = slash; i != name.npos; i = name.find('/', i + 1)) {
      const auto prefix = name.substr(0, i);
      if (names.contains(prefix)) return Invalid();
      directories.insert(prefix);
    }
    if (entry.bytes.size() > kSkillFileBytes ||
        entry.bytes.size() > file_detail::PackageLimits{}.max_bytes - total)
      return Capacity();
    total += entry.bytes.size();
    if (IsManifest(name.substr(name.rfind('/') + 1))) {
      if (manifest || name.find('/', slash + 1) != name.npos) return Invalid();
      manifest = &entry;
    }
  }
  if (!manifest) return Invalid();
  return ReadManifest(root, manifest->bytes, output);
}
}  // namespace

ObjectReply LoadSkillRuntime(bool legacy) {
  auto result = LoadManifestRuntime();
  if (result.ok() && legacy) return file_detail::LoadLegacyZip();
  return result;
}

ObjectReply ReadSkillArchive(std::string archive, const BinaryAccess& access,
                             Bundle* output) {
  if (!output || archive.empty()) return Invalid();
  if (archive.size() > kSkillArchiveBytes) return Capacity();
  file_detail::PackageLimits limits;
  // Directory entries do not count toward the documented file limit. The
  // package reader separately bounds all administrative entries.
  limits.max_entry_bytes = kSkillFileBytes;
  Bundle next;
  std::vector<std::string> directories;
  auto parsed = file_detail::ReadPackage(archive, limits, access, &next.members,
                                         &directories);
  if (!parsed.ok()) return parsed;
  auto inspected = Inspect(next.members, access, &next.manifest);
  if (!inspected.ok()) return inspected;
  std::set<std::string_view> files;
  for (const auto& member : next.members) files.insert(member.name);
  for (const auto& dir : directories) {
    std::string_view name = dir;
    if (name.substr(0, name.find('/')) != next.manifest.name) return Invalid();
    for (auto slash = name.find('/'); slash != name.npos;
         slash = name.find('/', slash + 1))
      if (files.contains(name.substr(0, slash))) return Invalid();
  }
  next.archive = std::move(archive);
  *output = std::move(next);
  return {};
}
ObjectReply MakeSkillArchive(file_detail::Package files,
                             const BinaryAccess& access, Bundle* output) {
  if (!output) return Invalid();
  Bundle next;
  auto inspected = Inspect(files, access, &next.manifest);
  if (!inspected.ok()) return inspected;
  auto status = file_detail::WriteSkillZip(files, access, kSkillArchiveBytes,
                                           &next.archive);
  if (!status.ok()) return status;
  next.members = std::move(files);
  *output = std::move(next);
  return {};
}
}  // namespace q4t::server::skill_detail
