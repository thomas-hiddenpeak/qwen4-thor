#include "agent_environment_internal.h"

#include "object_protocol.h"
#include "q4t/io/base64.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/file_input.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/skills.h"
#include "q4t/server/request_limits.h"

namespace q4t::server::environment_detail {
using namespace object_detail;

namespace {
ObjectReply ReadReferencedSkill(ObjectStore& objects, const StateAccess& access,
                                const Json& spec, const std::string& field,
                                Json* installed, std::string* archive) {
  const auto version = spec.GetString("version");
  if (!version.empty() && version != "latest" &&
      !ValidSkillVersionNumber(version)) {
    auto failure = Error(400, "invalid_request", "Invalid skill version");
    failure.value = Object({{"param", String(field + ".version")}});
    return failure;
  }
  const auto skill = spec.GetString("skill_id");
  BinaryRead pin;
  auto opened = OpenSkillVersion(objects, access, skill, version, &pin);
  if (!opened.ok()) return opened;
  BinaryStore blobs(objects);
  const BinaryAccess owner{access.scope, access.deadline, access.cancelled};
  ScopeExit release([&] {
    const BinaryAccess cleanup{
        access.scope,
        std::chrono::steady_clock::now() + std::chrono::seconds(2),
        {}};
    try {
      if (!blobs.Close(cleanup, &pin).ok())
        objects.RecordAuxiliaryCleanupFailure();
    } catch (...) {
      objects.RecordAuxiliaryCleanupFailure();
    }
  });
  if (!pin.manifest.bytes || pin.manifest.bytes > kFileInputBytes)
    return Error(503, "skill_state_invalid", "Invalid stored skill size");
  archive->reserve(pin.manifest.bytes);
  for (size_t i = 0; i < pin.manifest.chunks.size(); ++i) {
    std::string part;
    auto read = blobs.Read(owner, pin, i, &part);
    if (!read.ok()) return read;
    archive->append(part);
  }
  if (archive->size() != pin.manifest.bytes)
    return Error(503, "skill_state_invalid", "Incomplete stored skill");
  SkillPackage packed, checked;
  packed.archive = std::move(*archive);
  auto valid = ProcessSkillPackage(std::move(packed), false, owner, &checked);
  if (!valid.ok() && valid.http_status != 400) return valid;
  if (!valid.ok() || checked.name != opened.value.GetString("name") ||
      checked.description != opened.value.GetString("description"))
    return Error(503, "skill_state_invalid", "Stored skill manifest differs");
  *archive = std::move(checked.archive);
  *installed = Object({{"type", String("skill_reference")},
                       {"skill_id", String(skill)},
                       {"version", *opened.value.Find("version")},
                       {"name", *opened.value.Find("name")},
                       {"description", *opened.value.Find("description")}});
  return {};
}
}  // namespace

ObjectReply InstallSkills(ObjectStore& objects, const StateAccess& access,
                          const Json& skills, WorkspaceCopies& copies,
                          Json* installed) {
  FileInputBudget budget;
  budget.max_files = skills.array.size();
  const BinaryAccess owner{access.scope, access.deadline, access.cancelled};
  auto result = Array();
  for (const auto& spec : skills.array) {
    const size_t index = result.array.size();
    const auto field = "environment.skills[" + std::to_string(index) + "]";
    Json metadata;
    SkillPackage package;
    if (spec.GetString("type") == "inline") {
      auto decoded =
          ReadHostedInlineSkill(spec, owner, &budget, field, &package);
      if (!decoded.ok()) return decoded;
      metadata =
          Object({{"type", String("inline")},
                  {"name", String(std::move(package.name))},
                  {"description", String(std::move(package.description))}});
    } else {
      auto read = ReadReferencedSkill(objects, access, spec, field, &metadata,
                                      &package.archive);
      if (!read.ok()) return read;
    }
    auto stored = copies.StoreSkill(index, metadata, package.archive);
    if (!stored.ok()) return stored;
    result.array.push_back(std::move(metadata));
  }
  *installed = std::move(result);
  return {};
}

ObjectReply SnapshotFile(const Json& source, WorkspaceCopies& copies,
                         std::string param, Json* installed, Json* content) {
  const bool stored = source.GetString("type") == "file_id";
  const auto id = NewObjectId(ObjectKind::kFile);
  if (id.empty())
    return Error(503, "environment_file_id_unavailable", "No file ID");
  uint64_t bytes = 0;
  if (stored) {
    auto result =
        copies.CopyFile(source, id, std::move(param), &bytes, content);
    if (!result.ok()) return result;
  } else {
    const auto* data = source.Find("data");
    size_t count = 0;
    if (!data || !data->IsString() || !io::Base64DecodedSize(data->str, &count))
      return Error(400, "invalid_request", "Invalid inline environment file");
    bytes = count;
    *content = source;
  }
  *installed = Object({{"type", String(stored ? "file_id" : "inline")},
                       {"id", String(id)},
                       {"path", *source.Find("path")},
                       {"size_bytes", Number(bytes)}});
  if (stored) Set(installed, "file_id", *source.Find("file_id"));
  return {};
}

ObjectReply CheckWorkspaceSettings(const Json& definition, const Json& settings) {
  // Record only equipment actually provisioned. Installing packages, starting
  // desktop services or running a setup command requires its execution owner.
  const auto nonempty = [](const Json& value, const char* field) {
    const auto* list = value.GetArray(field);
    return list && !list->array.empty();
  };
  const auto& packages = *settings.Find("packages");
  if (settings.Find("desktop")->GetBool("enabled") ||
      nonempty(definition, "setup_commands") || nonempty(settings, "plugins") ||
      nonempty(settings, "capability_directories") ||
      nonempty(packages, "system") || nonempty(packages, "python") ||
      nonempty(packages, "npm") ||
      settings.Find("network")->GetString("access") != "disabled")
    return Error(
        503, "environment_executor_unavailable",
        "Requested environment features require a provisioned executor");
  const auto* files = definition.GetArray("files");
  if (files && files->array.size() > 50) {
    auto failure = Error(400, "invalid_request", "Expected at most 50 workspace files");
    failure.value = Object({{"param", String("environment.files")}});
    return failure;
  }
  return {};
}

Json EnvironmentResource(const std::string& id, const char* status) {
  return Object({{"id", String(id)}, {"object", String("agent.environment")},
                 {"type", String("openai_hosted")}, {"status", String(status)},
                 {"files", Array()}, {"plugins", Array()}, {"skills", Array()}});
}

ObjectReply InstallWorkspace(const std::string& id, Json* definition,
                             WorkspaceCopies& copies, const Json& skills) {
  auto metadata = Array(), snapshots = Array();
  if (const auto* files = definition->GetArray("files")) {
    for (const auto& file : files->array) {
      Json installed, content;
      auto copy =
          SnapshotFile(file, copies,
                       "environment.files[" +
                           std::to_string(metadata.array.size()) + "].file_id",
                       &installed, &content);
      if (!copy.ok()) return copy;
      metadata.array.push_back(std::move(installed));
      snapshots.array.push_back(std::move(content));
    }
  }
  Set(definition, "files", std::move(snapshots));
  Json resource = EnvironmentResource(id, "ready");
  Set(&resource, "files", std::move(metadata));
  Set(&resource, "skills", skills);
  ChatPlanError error;
  if (!ValidateEnvironment(resource, EnvironmentShape::kResource, &error))
    return Error(503, "environment_record_invalid",
                 "Invalid installed environment metadata");
  ObjectReply result;
  result.value = std::move(resource);
  return result;
}
}  // namespace q4t::server::environment_detail
