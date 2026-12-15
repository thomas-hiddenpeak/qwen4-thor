#include "program_shell.h"

#include <algorithm>
#include <chrono>
#include <ctime>

#include "object_protocol.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/responses_program.h"

namespace q4t::server {
using namespace object_detail;
namespace {
ObjectRequest Record(const StateAccess& access, const std::string& id) {
  ObjectRequest request;
  request.kind = ObjectKind::kToolRun;
  request.scope = access.scope;
  request.id =
      (id.starts_with("ci_p_") ? "program_python_" : "program_shell_") +
      Digest(id);
  return request;
}
}  // namespace

bool IsHostedProgramShell(const Json& declaration) {
  const auto* env = declaration.Find("environment");
  return declaration.GetString("type") == "shell" &&
         (!env || env->GetString("type") != "local");
}

Json ProgramShellEnvironment(const Json& program, const Json& declaration) {
  const auto* env = declaration.Find("environment");
  if (env && env->GetString("type") == "local")
    return Object({{"type", String("local")}});
  if (env && env->GetString("type") == "container_reference") return *env;
  // The program ID is generated before sealing. All of its auto calls and
  // replays address one lazily created, tenant-scoped workspace.
  return Object(
      {{"type", String("container_reference")},
       {"container_id",
        String("cntr_" +
               Digest(program.GetString("id") + "/shell").substr(0, 32))}});
}

bool SameProgramShellValue(const Json& left, const Json& right) {
  std::string a, b;
  return InputValueIdentity(left, &a) && InputValueIdentity(right, &b) &&
         a == b;
}

Json ProgramShellOutput(const Json& call, Json rows) {
  const auto id = call.GetString("call_id");
  return Object(
      {{"id", String("sho_" + Digest(id).substr(0, 56))},
       {"type", String("shell_call_output")},
       {"call_id", String(id)},
       {"caller", *call.Find("caller")},
       {"max_output_length", *call.Find("action")->Find("max_output_length")},
       {"output", std::move(rows)},
       {"status", String("completed")}});
}

ObjectReply BindProgramWorkspaceAnswer(ObjectStore* objects,
                                   const StateAccess& access,
                                   const ResponsesProgramState& program,
                                   const Json& item, bool publish) {
  if (item.GetString("type") != "program_output" ||
      item.GetString("status") != "completed" ||
      !std::ranges::any_of(program.tools.array, [](const Json& tool) {
        return tool.GetString("type") == "code_interpreter" ||
               (tool.GetString("type") == "shell" &&
                IsHostedProgramShell(*tool.Find("definition")));
      }))
    return {};
  if (!objects)
    return Error(400, "invalid_program_state",
                 "Missing hosted program authority");
  auto context = Object({{"program", *program.program.Find("id")},
                         {"calls", *program.worker_input.Find("calls")},
                         {"results", *program.worker_input.Find("results")},
                         {"answer", *item.Find("result")}});
  std::string identity;
  if (!InputValueIdentity(context, &identity))
    return Error(503, "program_shell_state_invalid",
                 "Unrepresentable program outcome");
  auto record = Record(access, identity);
  record.id = "program_answer_" + identity;
  if (publish) {
    auto write = record;
    write.operation = ObjectOperation::kPut;
    write.expires_at = write.mutate_before =
        program.worker_input.GetInt("expires_at");
    write.data = Object({{"outcome_id", *item.Find("id")}});
    auto inserted = objects->Execute(write, access.deadline, access.cancelled);
    if (inserted.ok() || inserted.http_status != 409) return inserted;
  }
  auto read = objects->Execute(record, access.deadline, access.cancelled);
  if (!read.ok() && read.http_status != 404) return read;
  if (!read.ok() ||
      (item.Has("id") && item.GetString("id") !=
                             read.value.Find("data")->GetString("outcome_id")))
    return Error(400, "invalid_program_state",
                 "Program answer differs from its committed execution");
  return {};
}

ObjectReply ReadProgramShell(ObjectStore& objects, const StateAccess& access,
                             const std::string& call_id) {
  auto result = objects.Execute(Record(access, call_id), access.deadline,
                                access.cancelled);
  if (!result.ok()) return result;
  const auto* data = result.value.Find("data");
  const auto* intent = data ? data->Find("intent") : nullptr;
  const auto* call = intent ? intent->Find("call") : nullptr;
  if (!data || data->GetString("format") != "q4t.program_shell.v1" || !call ||
      call->GetString("call_id") != call_id || !call->Find("caller") ||
      !intent->GetArray("positions"))
    return Error(503, "program_shell_state_invalid", "Invalid shell receipt");
  const auto state = data->GetString("state");
  if ((state != "running" && state != "interrupted" && state != "completed") ||
      (state == "completed" && !data->GetArray("output")) ||
      (data->Has("generated_files") && !data->GetArray("generated_files")))
    return Error(503, "program_shell_state_invalid", "Invalid shell receipt");
  return result;
}

ObjectReply ReadProgramPython(ObjectStore& objects, const StateAccess& access,
                              const std::string& id) {
  auto result =
      objects.Execute(Record(access, id), access.deadline, access.cancelled);
  if (!result.ok()) return result;
  const auto* data = result.value.Find("data");
  const auto* intent = data ? data->Find("intent") : nullptr;
  const auto* saved = data ? data->Find("result") : nullptr;
  if (!intent || data->GetString("format") != "q4t.program_python.v1" ||
      intent->GetString("type") != kProgramPythonIntent ||
      intent->GetString("id") != id || !intent->GetArray("positions") ||
      !intent->Find("invocation") || !intent->Find("invocation")->IsObject() ||
      intent->GetString("parent_call_id").empty())
    return Error(503, "program_python_state_invalid",
                 "Invalid program Python receipt");
  const auto state = data->GetString("state");
  if ((state != "running" && state != "interrupted" && state != "completed") ||
      (state == "completed" &&
       (!saved || !saved->Find("logs") || !saved->Find("logs")->IsString() ||
        !saved->Find("error") || !saved->Find("error")->IsBool() ||
        !saved->GetArray("generated_files"))))
    return Error(503, "program_python_state_invalid",
                 "Invalid program Python result");
  return result;
}

ObjectReply ClaimProgramWorkspace(ObjectStore& objects, const StateAccess& access,
                              const Json& intent, int64_t expires,
                              ProgramWorkspaceClaim* claim) {
  const bool python = intent.GetString("type") == kProgramPythonIntent;
  const auto id = python ? intent.GetString("id")
                         : intent.Find("call")->GetString("call_id");
  auto write = Record(access, id);
  const auto now = static_cast<int64_t>(std::time(nullptr));
  if (expires <= now)
    return Error(400, "invalid_program_state", "Workspace program expired");
  auto read = python ? ReadProgramPython(objects, access, id)
                     : ReadProgramShell(objects, access, id);
  if (read.ok()) {
    const auto& data = *read.value.Find("data");
    if (!SameProgramShellValue(*data.Find("intent"), intent))
      return Error(409, "invalid_program_state", "Workspace dispatch changed");
    if (data.GetString("state") == "completed") {
      if (python) {
        claim->replay = *data.Find("result");
      } else {
        claim->replay = Object({{"output", *data.GetArray("output")}});
        // Old shell receipts attest only to stdout/stderr. Do not infer
        // files from the current contents of a possibly reused workspace.
        if (const auto* files = data.GetArray("generated_files"))
          Set(&claim->replay, "generated_files", *files);
      }
      return {};
    }
    if (data.GetString("state") == "running" &&
        data.GetInt("claim_until") > now)
      return Error(
          409,
          python ? "program_python_in_progress" : "program_shell_in_progress",
          "Workspace call already active");
    write.expected_revision = read.value.GetInt("revision");
  } else if (read.http_status != 404) {
    return read;
  }
  // A killed owner cannot retain the claim indefinitely. An overlapping
  // attempt still cannot publish files after another writer changes revision.
  write.operation = ObjectOperation::kPut;
  write.expires_at = write.mutate_before = expires;
  write.data = Object({{"format", String(python ? "q4t.program_python.v1"
                                                : "q4t.program_shell.v1")},
                       {"state", String("running")},
                       {"intent", intent},
                       {"claim_until", Number(std::min(expires, now + 60))}});
  auto saved = objects.Execute(write, access.deadline, access.cancelled);
  if (!saved.ok()) return saved;
  write.expected_revision = saved.value.GetInt("revision");
  if (write.expected_revision < 1)
    return Error(503, "program_shell_state_invalid", "Missing claim revision");
  claim->write = std::move(write);
  return {};
}

void ReleaseProgramWorkspace(ObjectStore& objects, ProgramWorkspaceClaim claim) {
  if (claim.write.expected_revision == 0) return;
  Set(&claim.write.data, "state", String("interrupted"));
  const auto until = std::chrono::steady_clock::now() + std::chrono::seconds(1);
  // CAS also protects a completed transaction whose acknowledgement was lost.
  objects.Execute(claim.write, until);
}
}  // namespace q4t::server
