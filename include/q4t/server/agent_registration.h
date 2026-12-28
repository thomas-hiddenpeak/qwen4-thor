#pragma once
#include "q4t/server/responses_state.h"

namespace q4t::server {
enum class AgentRegistrationShape { kCreate, kUpdate, kResource, kDeleted };
Status ValidateAgentRegistration(const io::Json& value,
                                 AgentRegistrationShape shape,
                                 ChatPlanError* error);
// Copy the public Agent text configuration into a native Responses request.
void ApplyAgentTextOptions(const io::Json& agent, io::Json* request);
// Use the generation settings of the admitted Agent or signed workflow.
void ApplyAgentGenerationOptions(const io::Json& agent, io::Json* request);
// Translate a normalized Agent web-search declaration for Responses.
// A disabled declaration contributes no executable tool.
io::Json NativeAgentWebSearch(const io::Json& tool);
// Public Responses declaration for one registered service-side MCP tool.
ObjectReply NativeAgentMcp(const io::Json& tool);
// Project one normalized workflow tool onto the Responses execution contract.
// A disabled declaration leaves the result null.
ObjectReply NativeAgentTool(const io::Json& tool, bool programs);
ObjectReply HandleAgentRegistration(ObjectStore& objects,
                                    std::string_view method,
                                    std::string_view target,
                                    const std::string& body,
                                    const ChatPlanConfig& config,
                                    const StateAccess& access);
}  // namespace q4t::server
