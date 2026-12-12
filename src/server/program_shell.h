// Durable ownership for offline shell calls made by a sealed Responses program.
#pragma once

#include "q4t/server/responses_state.h"

namespace q4t::server {
struct ResponsesProgramState;
inline constexpr char kProgramShellIntent[] = "q4t_program_shell_intent";

bool IsHostedProgramShell(const io::Json& declaration);
io::Json ProgramShellEnvironment(const io::Json& program,
                                 const io::Json& declaration);
bool SameProgramShellValue(const io::Json& left, const io::Json& right);
io::Json ProgramShellOutput(const io::Json& call, io::Json rows);

// Bind a completed program answer to the exact host-observed result prefix.
ObjectReply BindProgramShellAnswer(ObjectStore* objects,
                                   const StateAccess& access,
                                   const ResponsesProgramState& program,
                                   const io::Json& item, bool publish);
ObjectReply ReadProgramShell(ObjectStore& objects, const StateAccess& access,
                             const std::string& call_id);
struct ProgramShellClaim {
  ObjectRequest write;
  io::Json replay;
};
// The only successful writer can include this revision in the workspace
// transaction. A retained result is returned verbatim for a repeated call.
ObjectReply ClaimProgramShell(ObjectStore& objects, const StateAccess& access,
                              const io::Json& intent, int64_t expires,
                              ProgramShellClaim* claim);
void ReleaseProgramShell(ObjectStore& objects, ProgramShellClaim claim);
}  // namespace q4t::server
