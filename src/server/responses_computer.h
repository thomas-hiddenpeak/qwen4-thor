// Client-owned computer actions. No desktop access from the model server.
#pragma once

#include "q4t/server/responses_input.h"

namespace q4t::server {
inline constexpr char kComputerToolName[] = "q4t_builtin_computer";
inline bool IsComputerTool(std::string_view type) {
  return type == "computer" || type == "computer_use_preview";
}
Status PlanComputerTool(const io::Json& tool, ResponsesToolIdentity* identity,
                        ChatPlanError* error);
io::Json ComputerFunction(const io::Json& tool);
Status CompleteComputerCall(const ResponsesToolIdentity& identity,
                            const std::string& arguments, io::Json* item);
// Both historical items have already passed the pinned SDK shape check.
Status CheckComputerCall(const io::Json& item, const std::string& path,
                         ChatPlanError* error);
Status CheckComputerResult(const io::Json& call, const io::Json& output,
                           const std::string& path, ChatPlanError* error);
}  // namespace q4t::server
