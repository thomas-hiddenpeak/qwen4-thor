#pragma once

#include <cstdint>
#include <span>
#include <string>
#include <string_view>
#include <vector>

#include "q4t/io/json.h"
#include "q4t/server/chat_plan.h"
#include "q4t/server/prompt_cache_policy.h"
#include "q4t/status.h"

namespace q4t::server {

inline constexpr char kShellToolName[] = "q4t_builtin_shell";
inline constexpr char kApplyPatchToolName[] = "q4t_builtin_apply_patch";
io::Json ResponsesPatchFunction();
io::Json ResponsesShellFunction(const io::Json& tool);
Status ParseResponsesShellAction(const std::string& arguments,
                                 io::Json* action);

// One entry per resolved item. Late errors may arrive after the execution
// owner has gone away (notably on the input_tokens route).
struct ResponsesInputOrigin {
  enum class Kind {
    kUnmapped,
    kMessage,
    kToolCall,
    kToolOutput,
    kComputerOutput,
    kProgramOutput,
    kReference,
    kInput,
    kPrompt,
    kConversation,
    kPrevious
  };
  Kind kind = Kind::kUnmapped;
  size_t index = 0;
  struct FileRange {
    size_t first, count;
  };
  // Only explicit messages and tool results expose a public part index.
  std::vector<FileRange> files = {};
};

void ProjectResponsesInputParam(std::span<const ResponsesInputOrigin> origins,
                                std::string* param);

// Transient during preparation. Multiple items can share the same message.
struct ResponsesReasoningOrigin {
  size_t item_index;
  size_t message_index;
};

struct ResponsesInputPlan {
  io::Json items;     // Original canonical items, including metadata for A08.
  io::Json messages;  // Native model adapter; no internal HTTP request.
  std::vector<std::string> message_paths;
  // Index in messages, before optional guidance. Paths may later be remapped
  // to an earlier, untruncated request and cannot serve as array indices.
  struct PhaseOrigin {
    size_t message_index;
    bool scalar_content;
  };
  std::vector<PhaseOrigin> phase_origins;
  std::vector<ResponsesInputOrigin> public_origins;
  bool prepended_guidance = false;
  std::vector<PromptCacheInputBoundary> cache_boundaries;
  // Bound to historical call items, never inferred from today's tools.
  std::vector<std::string> async_tool_call_ids;
  std::vector<ChatToolCallFormat> tool_call_formats;
};

struct ResponsesToolIdentity {
  std::string type, name, name_space, model_name, path;
  bool async = false;
  bool direct = true;
  bool programmatic = false;
  // Only the preview computer tool declares a bounded coordinate space.
  int64_t display_width = 0;
  int64_t display_height = 0;
};
// Stable model names are independent of declaration order and current tools,
// so stored calls keep their identity even when a later turn changes tools.
std::string ResponsesToolModelName(std::string_view name_space,
                                   std::string_view name,
                                   std::string_view type);
Status PlanResponsesToolIdentities(
    const io::Json& request, std::vector<ResponsesToolIdentity>* identities,
    ChatPlanError* error);

// Object/file/encrypted references must be resolved by the owning request's
// client-scoped state layer first. This function never performs external I/O.
Status NormalizeResponsesInput(const io::Json& request,
                               ResponsesInputPlan* result, ChatPlanError* error,
                               bool allow_empty = false,
                               bool preparing_files = false,
                               bool preparing_mcp = false,
                               const io::Json* mcp_content = nullptr,
                               bool prepared_file_media = false,
                               const io::Json* web_content = nullptr,
                               bool multi_agent = false,
                               std::vector<ResponsesReasoningOrigin>*
                                   reasoning_origins = nullptr);
// preparing_files validates and retains unresolved file/image parts for the
// preparation owner. Its output must not be sent to the model/template.
// Maps shared-generation errors back to the caller's Responses input path.
void ResponsesInputErrorParam(const ResponsesInputPlan& plan,
                              std::string* param);
struct ShellNetworkPolicy;
enum class ResponsesToolUse { kGeneration, kRegistration, kInputCount };
Status NormalizeResponsesTools(
    const io::Json& request, io::Json* tools, io::Json* choice,
    ChatPlanError* error, io::Json* effective_tools = nullptr,
    io::Json* header_tools = nullptr, io::Json* active_tools = nullptr,
    ResponsesToolUse use = ResponsesToolUse::kGeneration,
    const ShellNetworkPolicy* deployment = nullptr);
// Registration checks remote MCP selectors without a remote catalog. Input
// counting renders the full model declaration without activating its executor.
// Leaf definition adapter used by the request-local discovery planner. It
// does not load history or grant access to deferred definitions by itself.
Status NormalizeResponsesCallableTools(const io::Json& request, io::Json* tools,
                                       io::Json* choice, ChatPlanError* error,
                                       io::Json* effective_tools = nullptr,
                                       bool definitions_only = false);
}  // namespace q4t::server
