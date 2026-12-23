#include "agent_session_tool.h"

#include <algorithm>
#include <charconv>
#include <limits>
#include <set>

#include "agent_automation_tool.h"
#include "agent_environment_internal.h"
#include "agent_session_internal.h"
#include "object_protocol.h"
#include "q4t/io/base64.h"
#include "q4t/server/http_framing.h"
#include "q4t/server/http_response.h"
#include "q4t/server/skill_worker.h"

namespace q4t::server::agent_detail {
namespace {
using namespace object_detail;
constexpr std::string_view kRead = "read_skill_file";
constexpr int64_t kReadBytes = 8192;
constexpr int64_t kListCount = 32;

ObjectReply Invalid(std::string field) {
  auto reply = Error(400, "invalid_request", "Invalid skill reader argument");
  reply.value = Object({{"param", String(std::move(field))}});
  return reply;
}

Json PageEnd(size_t end, size_t total) {
  return end < total ? Number(end) : Json{};
}

std::string_view Relative(const FilePackageEntry& member) {
  const auto slash = member.name.find('/');
  return std::string_view(member.name).substr(slash + 1);
}

bool Text(std::string_view bytes) {
  return std::ranges::none_of(bytes,
                              [](unsigned char c) {
                                return c < 0x20 && c != '\n' && c != '\r' &&
                                       c != '\t';
                              }) &&
         detail::NormalizeUtf8(bytes) == bytes;
}
}  // namespace

std::string SkillReaderName(uint16_t variant) {
  if (!variant) return {};
  return variant == 1 ? std::string(kRead)
                      : std::string(kRead) + "_" + std::to_string(variant);
}

uint16_t SkillReaderVariant(const Json& session) {
  const auto* env = session.Find("environment");
  const auto* skills = env ? env->GetArray("skills") : nullptr;
  if (!skills || skills->array.empty() ||
      env->GetString("type") != "openai_hosted")
    return 0;
  const auto* agent = session.Find("agent");
  const auto* tools = agent ? agent->GetArray("tools") : nullptr;
  if (!tools) return 0;
  std::set<std::string> names;
  for (const auto& tool : tools->array)
    if (tool.GetString("type") == "function")
      names.insert(tool.GetString("name"));
  // The validated public tools array is bounded well below this range.
  for (uint32_t i = 1; i <= std::numeric_limits<uint16_t>::max(); ++i)
    if (!names.contains(SkillReaderName(i))) return i;
  return 0;
}

Json SkillReaderTool(const Json& session, uint16_t variant) {
  auto catalog = Array();
  for (const auto& skill :
       session.Find("environment")->GetArray("skills")->array)
    catalog.array.push_back(
        Object({{"index", Number(catalog.array.size())},
                {"name", *skill.Find("name")},
                {"description", *skill.Find("description")}}));
  const auto number =
      Object({{"type", String("integer")}, {"minimum", Number(0)}});
  auto fields = Object(
      {{"skill", number},
       {"action", Object({{"type", String("string")},
                          {"enum", Array({String("list"), String("read")})}})},
       {"path", Object({{"type", String("string")}})},
       {"offset", number},
       {"limit",
        Object({{"type", String("integer")}, {"minimum", Number(1)}})}});
  return Object(
      {{"type", String("function")},
       {"name", String(SkillReaderName(variant))},
       {"description", String("Read installed skill files. Choose a skill by "
                              "index. Read SKILL.md "
                              "for instructions (the default path), then read "
                              "its supporting files "
                              "by relative path. Use list to see file names. "
                              "Offset and limit count "
                              "bytes on read or entries on list. Continue at "
                              "next_offset. Skills: " +
                              OutputJson(catalog))},
       {"parameters", Object({{"type", String("object")},
                              {"properties", std::move(fields)},
                              {"required", Array({String("skill")})},
                              {"additionalProperties", Boolean(false)}})}});
}

bool IsManagedSessionToolItem(const Json& item) {
  if (automation_detail::IsToolItem(item)) return true;
  const auto kind = item.GetString("type");
  if ((kind != "function_call" && kind != "function_call_output") ||
      !item.GetString("id").starts_with("agentskill_"))
    return false;
  const auto name = item.GetString("name");
  if (!name.starts_with(kRead)) return false;
  const auto suffix = std::string_view(name).substr(kRead.size());
  if (suffix.empty()) return true;
  if (!suffix.starts_with('_')) return false;
  uint16_t variant = 0;
  const auto number = suffix.substr(1);
  const auto end = number.data() + number.size();
  const auto parsed = std::from_chars(number.data(), end, variant);
  return parsed.ec == std::errc{} && parsed.ptr == end && variant > 1 &&
         SkillReaderName(variant) == name;
}

ObjectReply ReadSkillFile(ObjectStore& objects, const StateAccess& access,
                          const std::string& session, const Json& args) {
  if (!args.IsObject()) return Invalid("arguments");
  for (const auto& [key, value] : args.object)
    if (key != "skill" && key != "action" && key != "path" && key != "offset" &&
        key != "limit")
      return Invalid(key);
  const auto index = args.GetInt("skill", -1);
  if (index < 0) return Invalid("skill");
  const auto* action = args.Find("action");
  if (action &&
      (!action->IsString() || (action->str != "list" && action->str != "read")))
    return Invalid("action");
  const bool list = action && action->str == "list";
  const auto* path = args.Find("path");
  if (path && (list || !path->IsString() || path->str.empty()))
    return Invalid("path");
  const auto offset = args.Has("offset") ? args.GetInt("offset", -1) : 0;
  const auto maximum = list ? kListCount : kReadBytes;
  const auto limit = args.Has("limit") ? args.GetInt("limit", -1) : maximum;
  if (offset < 0) return Invalid("offset");
  if (limit < 1 || limit > maximum) return Invalid("limit");
  auto row = ReadRow(objects, session, access);
  if (!row.ok()) return row;
  auto settings = SessionSettings(Field(row.value, "data"));
  if (!settings.ok()) return settings;
  const auto* env = settings.value.Find("environment");
  if (!env || env->GetString("type") != "openai_hosted")
    return Error(404, "object_not_found", "Hosted environment not found");
  SkillPackage installed;
  auto opened = environment_detail::ReadHostedSkill(
      objects, access, env->GetString("id"), index, &installed);
  if (!opened.ok()) return opened;
  ObjectReply reply;
  if (list) {
    const auto size = installed.files.size();
    if (static_cast<uint64_t>(offset) > size) return Invalid("offset");
    const auto end = std::min(size, static_cast<size_t>(offset + limit));
    auto entries = Array();
    for (size_t i = offset; i < end; ++i) {
      const auto& file = installed.files[i];
      entries.array.push_back(
          Object({{"path", String(std::string(Relative(file)))},
                  {"size_bytes", Number(file.bytes.size())}}));
    }
    reply.value = Object(
        {{"files", std::move(entries)}, {"next_offset", PageEnd(end, size)}});
    return reply;
  }

  const std::string_view requested =
      path ? path->str : std::string_view("SKILL.md");
  const auto it = std::ranges::find_if(installed.files, [&](const auto& file) {
    const auto relative = Relative(file);
    return relative == requested ||
           (requested == "SKILL.md" && http::Lower(relative) == "skill.md");
  });
  if (it == installed.files.end())
    return Error(404, "skill_file_not_found", "File not found in this skill");
  const auto size = it->bytes.size();
  if (static_cast<uint64_t>(offset) > size) return Invalid("offset");
  const auto part = std::string_view(it->bytes).substr(offset, limit);
  const bool text = Text(part);
  std::string content;
  if (text)
    content.assign(part);
  else if (!io::EncodeBase64(part, 2 * kReadBytes, &content))
    return Error(503, "skill_content_invalid", "Skill bytes cannot be encoded");
  reply.value = Object({{"path", String(std::string(Relative(*it)))},
                        {"size_bytes", Number(size)},
                        {"offset", Number(offset)},
                        {"encoding", String(text ? "utf-8" : "base64")},
                        {"content", String(std::move(content))},
                        {"next_offset", PageEnd(offset + part.size(), size)}});
  return reply;
}
}  // namespace q4t::server::agent_detail
