#include "skill_manifest.h"

#include <locale.h>
#include <wchar.h>
#include <wctype.h>

#include "object_protocol.h"
#include "skill_yaml.h"

namespace q4t::server::skill_detail {
namespace {
using object_detail::Error;
locale_t Locale() {
  static const auto locale = newlocale(LC_CTYPE_MASK, "C.UTF-8", nullptr);
  return locale;
}
ObjectReply Invalid() {
  return Error(400, "invalid_skill_manifest", "Invalid SKILL.md front matter");
}
ObjectReply Unavailable() {
  return Error(503, "skill_manifest_codec_unavailable",
               "Skill manifest parser is unavailable");
}
bool Text(std::string_view value, size_t limit, bool skill_name = false) {
  if (value.empty() ||
      (skill_name && (value.front() == '-' || value.back() == '-' ||
                      value.find("--") != value.npos)))
    return false;
  std::mbstate_t state{};
  size_t chars = 0;
  bool nonspace = false;
  while (!value.empty()) {
    wchar_t point;
    const auto used = std::mbrtowc(&point, value.data(), value.size(), &state);
    if (!used || used > value.size() ||
        static_cast<unsigned>(point) > 0x10ffff || ++chars > limit)
      return false;
    if (skill_name && point != '-' &&
        (!iswalnum_l(point, Locale()) ||
         towlower_l(point, Locale()) != static_cast<wint_t>(point)))
      return false;
    nonspace |= !iswspace_l(point, Locale());
    value.remove_prefix(used);
  }
  return nonspace;
}

bool FrontMatter(std::string_view markdown, std::string_view* output) {
  // Accept LF/CRLF delimiters at column zero. Indented dashes inside a YAML
  // block scalar belong to the description.
  auto line = [&](size_t start, size_t* next) {
    const auto end = markdown.find('\n', start);
    *next = end == markdown.npos ? markdown.size() : end + 1;
    auto content =
        markdown.substr(start, end == markdown.npos ? end : end - start);
    if (content.ends_with('\r')) content.remove_suffix(1);
    return content;
  };
  if (markdown.starts_with("\xef\xbb\xbf")) markdown.remove_prefix(3);
  size_t start;
  if (line(0, &start) != "---") return false;
  for (size_t pos = start; pos < markdown.size();) {
    size_t next;
    if (line(pos, &next) == "---") {
      *output = markdown.substr(start, pos - start);
      return true;
    }
    pos = next;
  }
  return false;
}
}  // namespace

ObjectReply LoadManifestRuntime() {
  // Select UTF-8 on each worker thread before entering its syscall sandbox.
  // Filename conversion and skill name checks both depend on this locale.
  return Locale() && uselocale(Locale()) ? ObjectReply{} : Unavailable();
}

ObjectReply ReadManifest(std::string_view folder, std::string_view markdown,
                         Manifest* output) {
  if (!output || !Locale()) return Unavailable();
  if (!Text(markdown, markdown.size())) return Invalid();
  std::string_view header;
  if (!FrontMatter(markdown, &header)) return Invalid();
  SkillFields fields;
  if (!ParseSkillHeader(header, &fields)) return Invalid();
  Manifest result;
  for (const auto& [key, text] : fields) {
    if (key == "name") {
      if (text != folder || !Text(text, 64, true)) return Invalid();
      result.name = text;
    } else if (key == "description") {
      if (!Text(text, 1024)) return Invalid();
      result.description = text;
    } else if (key == "compatibility") {
      if (!Text(text, 500)) return Invalid();
    } else if ((key != "license" && key != "allowed-tools") || text.empty()) {
      return Invalid();
    }
  }
  if (result.name.empty() || result.description.empty()) return Invalid();
  *output = std::move(result);
  return {};
}
}  // namespace q4t::server::skill_detail
