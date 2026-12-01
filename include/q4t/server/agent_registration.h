#pragma once
#include "q4t/server/responses_state.h"

namespace q4t::server {
enum class AgentRegistrationShape { kCreate, kUpdate, kResource, kDeleted };
Status ValidateAgentRegistration(const io::Json& value,
                                 AgentRegistrationShape shape,
                                 ChatPlanError* error);
// Translate a normalized Agent web-search declaration for Responses.
// A disabled declaration contributes no executable tool.
io::Json NativeAgentWebSearch(const io::Json& tool);
// Public Responses declaration for one registered service-side MCP tool.
ObjectReply NativeAgentMcp(const io::Json& tool);
ObjectReply HandleAgentRegistration(ObjectStore& objects,
                                    std::string_view method,
                                    std::string_view target,
                                    const std::string& body,
                                    const ChatPlanConfig& config,
                                    const StateAccess& access);
}  // namespace q4t::server
