#pragma once

#include "q4t/server/chatkit.h"

namespace q4t::server::chatkit_detail {
struct Grant;
// A model job and its pending thread revision share a journal transaction.
// Any reader can finish a completed response after a model or server restart.
ObjectReply ReadThread(ObjectStore& objects, const StateAccess& access,
                       const std::string& id, const Grant* grant = nullptr);
// A single-thread read uses the same history window as the browser list.
ObjectReply BrowserHistory(ObjectStore& objects, const StateAccess& access,
                           const Grant& grant, std::string_view only_id = {});
ObjectReply BrowserOperation(ObjectStore& objects, const StateAccess& access,
                             const Grant& grant, std::string_view operation,
                             const io::Json& params);
// On browser cancellation only nonblank assistant messages join public history.
bool HasPartialAssistantText(const io::Json& item);
io::Json BrowserAnnotation(const io::Json& annotation);
io::Json AssistantContent(const io::Json& part);
ObjectReply ProjectOutput(const io::Json& response,
                          const std::string& thread_id,
                          std::string_view form_tool = {},
                          const io::Json* times = nullptr,
                          const io::Json* previous_workflow = nullptr);
// Preserve rich browser parts while supplying the model with user-visible text.
ObjectReply AppendUserContent(const io::Json& parts, io::Json* content,
                              io::Json* model);
void ProjectManagementItem(io::Json* item);
bool IsHiddenItem(const io::Json& item);
io::Json BrowserPage(io::Json rows, bool has_more);
io::Json BrowserItemPage(io::Json items, bool has_more);
bool ValidImageDomains(const io::Json* domains);
// Pass stored items only when the browser requests the thread history.
io::Json ClientThread(const io::Json& thread,
                      const io::Json* stored_items = nullptr,
                      const io::Json* image_domains = nullptr);
io::Json ClientItem(io::Json item);
// Custom actions can read every field of the stored widget they are updating.
io::Json ActionSender(io::Json item);
}  // namespace q4t::server::chatkit_detail
