#pragma once

#include "q4t/server/chat_plan.h"

namespace q4t::server {
inline constexpr char kPythonToolName[] = "q4t_builtin_code_interpreter";
// Apply Responses defaults only on a private copy of the auto configuration.
void NormalizePythonContainerOptions(io::Json* options);
Status ValidatePythonTool(const io::Json& tool, ChatPlanError* error,
                          const std::string& path);
io::Json PythonToolFunction();
bool ParsePythonCode(const std::string& arguments, std::string* code);
std::string ProgramPythonContainerId(const io::Json& program,
                                     const io::Json& declaration);
}  // namespace q4t::server
