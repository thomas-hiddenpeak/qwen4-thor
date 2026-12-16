#pragma once

#include <string>
#include <string_view>
#include <vector>

#include "q4t/server/chat_plan.h"

namespace q4t::server {
enum class ResponsesItemShape { kInput, kOutput, kConversation };
// Returns the client result type for a call that requires an external answer.
// Hosted calls and ordinary message output have no client result.
std::string ResponsesClientResultType(const io::Json& call);
enum class MultiAgentShape {
  kConfiguration, kInputCall, kInputResult, kOutputCall, kOutputResult, kOutputMessage
};
Status ValidateMultiAgentShape(const io::Json& value, MultiAgentShape shape,
                               ChatPlanError* error, std::string_view path);

// Validates a hosted shell environment declaration without opening a container.
Status ValidateHostedShellEnvironment(const io::Json& environment,
                                      ChatPlanError* error,
                                      std::string_view path);

// Preserve first-seen order for projection and background stream replay.
Status ParseResponseIncludes(const io::Json& values,
                             std::vector<std::string>* selections,
                             ChatPlanError* error);

// Citation offsets and probability domains are checked at ingress and again
// before older, resolved history is rendered. Read-only GETs stay available.
Status ValidateResponsesHistoryMetadata(const io::Json& item,
                                        std::string_view path,
                                        ChatPlanError* error);

// SDK data shapes, including open maps and partial tool history. This performs
// no model/tool/media execution, and does not replace endpoint limits, resource
// authorization, or the generation planner's call/result consistency checks.
Status ValidateResponsesItemShape(const io::Json& item,
                                  ResponsesItemShape shape,
                                  ChatPlanError* error,
                                  std::string_view path = "input",
                                  bool multi_agent = false);
}  // namespace q4t::server
