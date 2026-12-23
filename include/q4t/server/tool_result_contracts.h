#pragma once

#include <span>
#include <string_view>

#include "q4t/server/responses_state.h"

namespace q4t::server {

bool IsResultBoundToolCall(const io::Json& item);
// Resolve only omitted/null function output IDs on a private working copy.
// Both spans must already belong to the same authenticated request history.
ObjectReply ResolveFunctionOutputIds(std::span<const io::Json> history,
                                     std::span<io::Json> incoming,
                                     std::string_view param);
// Private invocation-time bindings. Null schema means explicitly unbound, not
// permission to inherit a later request's declaration. No public item changes.
ObjectReply MergeToolResultContracts(const io::Json& source,
                                     const io::Json& items,
                                     io::Json* contracts);
ObjectReply BindToolResultContracts(const io::Json& request,
                                    const io::Json& items, io::Json* contracts,
                                    bool authenticated_program = false);
// Before committing a conversation, check only new declarations and outputs
// against the merged, invocation-time bindings. Storage allows partial history.
ObjectReply CheckConversationToolResults(std::span<const io::Json> history,
                                         std::span<const io::Json> incoming,
                                         const io::Json& contracts,
                                         const StateAccess& access);
ObjectReply CheckToolResultContracts(const io::Json& request,
                                     const io::Json& history,
                                     const io::Json& contracts,
                                     const StateAccess& access);

}  // namespace q4t::server
