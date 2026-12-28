#include "containers_internal.h"

#include <algorithm>
#include <ctime>
#include <map>
#include <set>
#include <unordered_map>

#include "file_package.h"
#include "object_protocol.h"
#include "q4t/io/base64.h"
#include "q4t/server/file_input.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/shell_network.h"
#include "q4t/server/http_response.h"
#include "q4t/server/state_cipher.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using container_detail::Stored;
constexpr size_t kFile = 8ULL << 20;
constexpr size_t kWorkspace = 16ULL << 20;
constexpr size_t kEntries = 256;
constexpr std::string_view kData = "/mnt/data/";

ObjectReply Capacity() {
  return Error(413, "code_interpreter_workspace_capacity",
               "Interpreter workspace exceeds the configured tool limits");
}
ObjectReply InvalidWorker() {
  return Error(503, "code_interpreter_worker_invalid",
               "Invalid interpreter result");
}
struct Snapshot {
  Json files = Array();
  std::set<std::string> paths;
  std::unordered_map<std::string, std::string> manifests;
  size_t bytes = 0;

  ObjectReply Add(std::string path, std::string_view data, bool writable) {
    if (data.size() > kFile || data.size() > kWorkspace - bytes ||
        files.array.size() >= kEntries)
      return Capacity();
    if (!paths.insert(path).second) return container_detail::Corrupt();
    std::string encoded;
    if (!io::EncodeBase64(data, 2 * kFile, &encoded)) return Capacity();
    bytes += data.size();
    files.array.push_back(Object({{"path", String(std::move(path))},
                                  {"data", String(std::move(encoded))},
                                  {"writable", Boolean(writable)}}));
    return {};
  }
};

ObjectReply LoadFiles(ObjectStore& objects, const StateAccess& access,
                      const Stored& state, Snapshot* snapshot) {
  const BinaryAccess owner{access.scope, access.deadline, access.cancelled};
  BinaryStore binary(objects);
  for (const auto& file : state.workspace.data.GetArray("files")->array) {
    ChatPlanError error;
    if (!ValidateContainer(file, ContainerShape::kFileCreated, &error) ||
        file.GetString("container_id") != state.metadata.id)
      return container_detail::Corrupt();
    const auto size = file.GetInt("bytes", -1);
    if (size < 0 || static_cast<uint64_t>(size) > kFile ||
        static_cast<uint64_t>(size) > kWorkspace - snapshot->bytes)
      return Capacity();
    std::vector<BinaryRead> pins(1);
    ScopeExit close(
        [&] { container_detail::CloseFiles(objects, access, &pins); });
    auto& pin = pins.front();
    Json data;
    auto opened = binary.Open(owner, ObjectKind::kContainerFile,
                              file.GetString("id"), 60, &pin, &data);
    if (!opened.ok()) return opened;
    if (!data.Find("resource") ||
        OutputJson(*data.Find("resource")) != OutputJson(file) ||
        pin.manifest.bytes != static_cast<uint64_t>(size))
      return container_detail::Corrupt();
    snapshot->manifests[file.GetString("id")] =
        Digest(OutputJson(*data.Find("blob")));
    std::string bytes;
    bytes.reserve(size);
    for (size_t i = 0; i < pin.manifest.chunks.size(); ++i) {
      std::string part;
      auto read = binary.Read(owner, pin, i, &part);
      if (!read.ok()) return read;
      bytes += part;
    }
    auto added = snapshot->Add(file.GetString("path"), bytes, true);
    if (!added.ok()) return added;
  }
  return {};
}

ObjectReply WriteDelta(ObjectStore& objects, const StateAccess& access,
                       Stored* state, const Json& change, std::string path,
                       std::vector<BinaryStage>* stages,
                       std::vector<ObjectRequest>* writes, Json* output) {
  auto& entries = Field(state->workspace.data, "files").array;
  auto found = std::ranges::find_if(
      entries, [&](const Json& f) { return f.GetString("path") == path; });
  ObjectRequest file;
  file.scope = access.scope;
  file.kind = ObjectKind::kContainerFile;
  file.ttl_seconds = 0;
  const bool exists = found != entries.end();
  if (exists) {
    file.id = found->GetString("id");
    auto current = objects.Execute(file, access.deadline, access.cancelled);
    if (!current.ok()) return current;
    const auto* data = current.value.Find("data");
    if (!data || !data->Find("resource") ||
        OutputJson(*data->Find("resource")) != OutputJson(*found))
      return Error(409, "object_revision_conflict", "Container file changed");
    file.expected_revision = current.value.GetInt("revision");
    file.created_at = current.value.GetInt("created_at");
  }
  if (const auto* removed = change.Find("deleted")) {
    if (!exists || !removed->IsBool() || !removed->boolean)
      return InvalidWorker();
    file.operation = ObjectOperation::kErase;
    writes->push_back(std::move(file));
    entries.erase(found);
    return {};
  }
  const auto* encoded = change.Find("data");
  if (!encoded || !encoded->IsString()) return InvalidWorker();
  const BinaryAccess owner{access.scope, access.deadline, access.cancelled};
  FileInputContent content;
  if (!encoded->str.empty()) {
    FileInputBudget budget;
    budget.max_bytes = kFile;
    FileInputSource source;
    source.value = encoded->str;
    source.filename = "output.bin";
    source.mime_type = "application/octet-stream";
    source.param = "code_interpreter";
    auto decoded =
        ReadLocalFileInput(nullptr, owner, source, &budget, &content);
    if (!decoded.ok()) return decoded;
  }
  if (!exists) {
    file.id = NewObjectId(file.kind);
    if (file.id.empty())
      return Error(503, "object_entropy_unavailable", "No file ID");
  }
  Json resource = exists ? *found
                         : Object({{"object", String("container.file")},
                                   {"id", String(file.id)},
                                   {"container_id", String(state->metadata.id)},
                                   {"created_at", Number(std::time(nullptr))},
                                   {"path", String(std::move(path))},
                                   {"source", String("assistant")}});
  Set(&resource, "bytes", Number(content.bytes.size()));
  ChatPlanError error;
  if (!ValidateContainer(resource, ContainerShape::kFileCreated, &error))
    return InvalidWorker();
  file.operation = ObjectOperation::kPut;
  file.data = Object(
      {{"format", String("q4t.container_file.v1")}, {"resource", resource}});
  auto& stage = stages->emplace_back();
  BinaryStore binary(objects);
  auto created = binary.Begin(owner, kFile, 60, &stage);
  if (!created.ok()) return created;
  std::string_view rest(content.bytes);
  while (!rest.empty()) {
    auto part = rest.substr(0, kBinaryChunkBytes);
    auto appended = binary.Append(owner, &stage, part);
    if (!appended.ok()) return appended;
    rest.remove_prefix(part.size());
  }
  auto prepared = binary.PreparePublish(owner, stage, std::move(file), writes);
  if (!prepared.ok()) return prepared;
  if (exists)
    *found = resource;
  else
    entries.push_back(resource);
  output->array.push_back(std::move(resource));
  return {};
}
// This session exists in the trusted process for one workspace transaction.
struct ShellResourceSession {
  const ShellNetworkPolicy* deployment = nullptr;
  Json environment;
  std::map<std::string, std::string> bearers;

  ~ShellResourceSession() {
    for (auto& [handle, value] : bearers) CryptoWipe(&value);
  }

  ObjectReply Prepare(ObjectStore& objects, const StateAccess& access,
                      const Stored& state) {
    const auto* resource = state.metadata.data.Find("resource");
    const auto* policy = resource ? resource->Find("network_policy") : nullptr;
    if (!policy) return container_detail::Corrupt();
    auto authorized = CheckShellNetworkPolicy(*policy, deployment);
    if (!authorized.ok() || policy->GetString("type") == "disabled")
      return authorized;
    const auto* hosts = policy->GetArray("allowed_domains");
    if (!hosts || hosts->array.empty()) return {};
    authorized =
        AuthorizeShellResource(*deployment, access.scope, deployment->endpoint);
    if (!authorized.ok()) return authorized;
    environment = Object();
    const auto* sealed = state.workspace.data.Find("execution_options");
    if (!sealed) return {};
    std::string plain;
    ScopeExit wipe([&] { CryptoWipe(&plain); });
    const auto& id = state.metadata.id;
    auto opened = StateCipher(objects).Open(
        sealed->str, {"q4t-containers", id, "execution-options", id}, access,
        &plain);
    if (!opened.ok()) return opened;
    Json options;
    if (!Parse(plain, &options)) return container_detail::Corrupt();
    const auto* secrets = options.GetArray("domain_secrets");
    if (!secrets) return {};
    auto valid = ValidateShellResourceCredentials(*secrets, *deployment);
    if (!valid.ok()) return valid;
    for (const auto& secret : secrets->array) {
      const auto name = secret.GetString("name");
      const auto* value = secret.Find("value");
      auto handle = detail::NewRequestId("q4t_shell_");
      Set(&environment, name, String(handle));
      bearers.emplace(std::move(handle), value->str);
    }
    return {};
  }

  ObjectReply Read(const Json& frame, BinaryAccess access) const {
    const auto* handle = frame.Find("authorization");
    const auto* url = frame.Find("url");
    if (environment.IsNull() || frame.object.size() != 3 || !url ||
        !url->IsString() || !handle || !handle->IsString() ||
        (!handle->str.empty() && !bearers.contains(handle->str)))
      return Error(403, "shell_resource_denied",
                   "Shell resource request denied");
    const std::string_view bearer =
        handle->str.empty() ? std::string_view{} : bearers.at(handle->str);
    auto result = ReadShellResource(*deployment, access, url->str, bearer);
    if (result.ok())
      for (const auto& [key, value] : bearers)
        if (result.value.str.find(value) != std::string::npos) {
          CryptoWipe(&result.value.str);
          return Error(502, "shell_resource_invalid",
                       "Invalid shell text resource");
        }
    return result;
  }
};

template <class Run>
ObjectReply ExecuteWorkspace(ObjectStore& objects, const StateAccess& access,
                             std::string_view container,
                             ShellResourceSession* shell, Run execute,
                             const ObjectRequest* claim = nullptr) {
  std::vector<FilePackageEntry> skills;
  auto opened = ReadContainerSkillFiles(objects, access, container, &skills);
  if (!opened.ok()) return opened;
  Stored state;
  opened = container_detail::Read(objects, access, container, &state);
  if (opened.ok())
    opened = container_detail::OpenWorkspace(objects, access, &state);
  if (!opened.ok()) return opened;
  if (shell) {
    auto ready = shell->Prepare(objects, access, state);
    if (!ready.ok()) return ready;
  }
  Snapshot snapshot;
  for (const auto& item : skills) {
    auto added = snapshot.Add("/mnt/skills/" + item.name, item.bytes, false);
    if (!added.ok()) return added;
  }
  const auto skill_bytes = snapshot.bytes;
  const auto skill_files = snapshot.paths.size();
  auto loaded = LoadFiles(objects, access, state, &snapshot);
  if (!loaded.ok()) return loaded;
  auto run =
      execute(std::move(snapshot.files),
              BinaryAccess{access.scope, access.deadline, access.cancelled});
  if (!run.ok()) return run;
  const auto* files = run.value.GetArray("files");
  if (!files || files->array.size() > kEntries) return InvalidWorker();
  const auto& changes = files->array;
  std::set<std::string> paths;
  std::vector<ObjectRequest> writes;
  std::vector<BinaryStage> stages;
  ScopeExit cleanup(
      [&] { container_detail::FinishSkillStages(objects, access, &stages); });
  Json output = Array();
  for (const auto& change : changes) {
    auto path = change.GetString("path");
    if (!change.IsObject() || change.object.size() != 2 ||
        !path.starts_with(kData) ||
        !file_detail::ValidPackageMemberName(
            std::string_view(path).substr(kData.size()), false) ||
        !paths.insert(path).second)
      return InvalidWorker();
    auto staged = WriteDelta(objects, access, &state, change, std::move(path),
                             &stages, &writes, &output);
    if (!staged.ok()) return staged;
  }
  // The worker is an untrusted producer. Recount the committed workspace even
  // when a consumer deliberately returns a forged or oversized file delta.
  size_t total = skill_bytes;
  const auto& entries = state.workspace.data.GetArray("files")->array;
  if (entries.size() > kEntries - skill_files) return Capacity();
  for (const auto& entry : entries) {
    const auto bytes = entry.GetInt("bytes", -1);
    if (bytes < 0 || static_cast<uint64_t>(bytes) > kWorkspace - total)
      return Capacity();
    total += static_cast<size_t>(bytes);
  }
  auto generated = Array();
  for (const auto& write : writes)
    if (write.kind == ObjectKind::kContainerFile &&
        write.operation == ObjectOperation::kPut)
      snapshot.manifests[write.id] =
          Digest(OutputJson(*write.data.Find("blob")));
  for (const auto& entry : entries) {
    if (entry.GetString("source") != "assistant") continue;
    auto copy = entry;
    Set(&copy, "blob_sha256",
        String(snapshot.manifests.at(entry.GetString("id"))));
    generated.array.push_back(std::move(copy));
  }
  if (claim) {
    ObjectRequest completed = *claim;
    Set(&completed.data, "state", String("completed"));
    if (claim->data.GetString("format") == "q4t.program_python.v1") {
      const auto* logs = run.value.Find("logs");
      const auto* error = run.value.Find("error");
      if (!logs || !logs->IsString() || !error || !error->IsBool())
        return InvalidWorker();
      Set(&completed.data, "result",
          Object({{"logs", *logs},
                  {"error", *error},
                  {"generated_files", generated}}));
    } else {
      Set(&completed.data, "output", *run.value.GetArray("output"));
      Set(&completed.data, "generated_files", generated);
    }
    writes.push_back(std::move(completed));
  }
  auto committed = container_detail::Commit(objects, access, std::move(state),
                                            std::move(writes));
  for (auto& stage : stages) {
    stage.closed = committed.ok();
    stage.commit_unknown = stage.commit_unknown || committed.commit_unknown;
  }
  if (!committed.ok()) return committed;
  Set(&run.value, "files", std::move(output));
  Set(&run.value, "generated_files", std::move(generated));
  Set(&run.value, "container_id", String(std::string(container)));
  return run;
}

}  // namespace

ObjectReply ExecuteContainerPython(ObjectStore& objects,
                                   const StateAccess& access,
                                   std::string_view container,
                                   std::string_view code,
                                   const ObjectRequest* program_claim) {
  if (code.empty() || code.size() > (64 << 10))
    return Error(400, "code_interpreter_code_invalid",
                 "Expected a bounded Python program");
  return ExecuteWorkspace(
      objects, access, container, nullptr,
      [&](Json files, const auto& owner) {
        auto run =
            ExecutePythonWorker(Object({{"code", String(std::string(code))},
                                        {"files", std::move(files)}}),
                                owner);
        if (run.ok() && run.value.GetString("logs").size() > (68 << 10))
          return InvalidWorker();
        return run;
      },
      program_claim);
}

ObjectReply ExecuteContainerShell(
    ObjectStore& objects, const StateAccess& access, std::string_view container,
    const Json& commands, size_t output_characters,
    const std::function<bool(const Json&)>& progress,
    const std::function<bool(size_t, const Json&)>& delta,
    std::optional<size_t> per_command, std::optional<size_t> timeout_ms,
    const ObjectRequest* program_claim, const ShellNetworkPolicy* deployment) {
  if (output_characters > 65536)
    return Error(400, "shell_action_invalid", "Shell output exceeds capacity");
  ShellResourceSession session;
  session.deployment = deployment;
  return ExecuteWorkspace(
      objects, access, container, &session,
      [&](Json files, const auto& owner) {
        auto request = Object({{"commands", commands},
                               {"output_characters", Number(output_characters)},
                               {"files", std::move(files)}});
        if (per_command) Set(&request, "per_command", Number(*per_command));
        if (timeout_ms) Set(&request, "timeout_ms", Number(*timeout_ms));
        if (session.environment.IsNull())
          return ExecuteShellWorker(request, owner, progress, delta);
        Set(&request, "resource_env", session.environment);
        return ExecuteShellWorker(
            request, owner, progress, delta,
            [&](const Json& frame, auto deadline) {
              auto access = owner;
              access.deadline = std::min(access.deadline, deadline);
              return session.Read(frame, std::move(access));
            });
      },
      program_claim);
}

namespace {
bool MatchesGeneratedFile(const Json& stored, const Json& file) {
  const auto* original = stored.Find("resource");
  const auto* blob = stored.Find("blob");
  return original && blob &&
         original->GetString("id") == file.GetString("id") &&
         original->GetString("container_id") ==
             file.GetString("container_id") &&
         original->GetString("path") == file.GetString("path") &&
         original->GetString("source") == "assistant" &&
         original->GetInt("bytes", -1) == file.GetInt("bytes", -2) &&
         file.GetString("blob_sha256") == Digest(OutputJson(*blob));
}
}  // namespace

Status container_detail::CheckGeneratedFile(ObjectStore& objects,
                                            const StateAccess& access,
                                            const Json& file, bool* current) {
  // Reading a historical receipt must neither revive nor touch its container.
  *current = false;
  Stored state;
  auto owner = Read(objects, access, file.GetString("container_id"), &state);
  if (owner.http_status == 404) return {};
  if (!owner.ok()) return Status::Fail(owner.ClientMessage());
  if (std::time(nullptr) >= state.expires) return {};
  ObjectRequest read;
  read.scope = access.scope;
  read.kind = ObjectKind::kContainerFile;
  read.id = file.GetString("id");
  auto row = objects.Execute(read, access.deadline, access.cancelled);
  if (row.http_status == 404) return {};
  if (!row.ok()) return Status::Fail(row.ClientMessage());
  const auto* data = row.value.Find("data");
  *current = data && MatchesGeneratedFile(*data, file);
  return {};
}

std::string AssistantOutputFileId(const std::string& message,
                                  const std::string& container_file) {
  return "file_" + Digest(message + "/" + container_file).substr(0, 32);
}

ObjectReply ExportAssistantOutputFile(ObjectStore& objects,
                                      const StateAccess& access,
                                      const std::string& message,
                                      const Json& file) {
  const auto container = file.GetString("container_id");
  const auto id = file.GetString("id");
  if (!ValidId(message) || !ValidId(container) || !ValidId(id) ||
      file.GetString("source") != "assistant")
    return container_detail::Corrupt();
  const BinaryAccess owner{access.scope, access.deadline, access.cancelled};
  BinaryStore binary(objects);
  std::vector<BinaryRead> pins(1);
  ScopeExit close(
      [&] { container_detail::CloseFiles(objects, access, &pins); });
  Json stored;
  auto pinned = binary.Open(owner, ObjectKind::kContainerFile, id, 60,
                            &pins.front(), &stored);
  if (!pinned.ok()) return pinned;
  if (!MatchesGeneratedFile(stored, file))
    return Error(409, "container_file_changed",
                 "Generated file changed before citation");
  ObjectRequest write;
  write.kind = ObjectKind::kFile;
  write.scope = access.scope;
  write.id = AssistantOutputFileId(message, id);
  write.ttl_seconds = 0;
  write.operation = ObjectOperation::kPut;
  write.created_at = std::time(nullptr);
  const auto path = file.GetString("path");
  const auto resource =
      Object({{"id", String(write.id)},
              {"object", String("file")},
              {"bytes", *file.Find("bytes")},
              {"created_at", Number(write.created_at)},
              {"filename", String(path.substr(path.rfind('/') + 1))},
              {"purpose", String("assistants_output")},
              {"status", String("processed")}});
  write.data = Object({{"format", String("q4t.file.v1")},
                       {"file", resource},
                       {"mime_type", String("application/octet-stream")},
                       {"blob", BinaryManifestJson(pins.front().manifest)}});
  return objects.Execute(write, access.deadline, access.cancelled);
}
}  // namespace q4t::server
