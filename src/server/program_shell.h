// Durable ownership of workspace tool calls made by a sealed Responses program.
#pragma once

#include "q4t/server/responses_state.h"

namespace q4t::server {
struct ResponsesProgramState;
inline constexpr char kProgramPythonIntent[] = "q4t_program_python_intent";
inline constexpr char kProgramShellIntent[] = "q4t_program_shell_intent";

bool IsHostedProgramShell(const io::Json& declaration);
io::Json ProgramShellEnvironment(const io::Json& program,
                                 const io::Json& declaration);
bool SameProgramShellValue(const io::Json& left, const io::Json& right);
io::Json ProgramShellOutput(const io::Json& call, io::Json rows);

// Bind a completed program answer to the exact host-observed result prefix.
ObjectReply BindProgramWorkspaceAnswer(ObjectStore* objects,
                                   const StateAccess& access,
                                   const ResponsesProgramState& program,
                                   const io::Json& item, bool publish);
ObjectReply ReadProgramShell(ObjectStore& objects, const StateAccess& access,
                             const std::string& call_id);
ObjectReply ReadProgramPython(ObjectStore& objects, const StateAccess& access,
                              const std::string& id);
struct ProgramWorkspaceClaim {
  ObjectRequest write;
  io::Json replay;
};
// The only successful writer can include this revision in the workspace
// transaction. A retained result is returned verbatim for a repeated call.
ObjectReply ClaimProgramWorkspace(ObjectStore& objects, const StateAccess& access,
                              const io::Json& intent, int64_t expires,
                              ProgramWorkspaceClaim* claim);
void ReleaseProgramWorkspace(ObjectStore& objects, ProgramWorkspaceClaim claim);
}  // namespace q4t::server
