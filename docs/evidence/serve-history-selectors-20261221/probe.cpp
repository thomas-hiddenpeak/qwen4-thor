// CPU-only projection of an already assembled page. No model or transport.
#include <iostream>
#include <string>

#include "q4t/server/conversation_state.h"
#include "q4t/server/request_json.h"
#include "src/server/object_protocol.h"

int main() {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json task;
    if (!q4t::io::ParseJson(line, &task, true) || !task.GetArray("items") ||
        !task.Has("query"))
      return 2;
    ItemViewOptions options;
    ChatPlanError error;
    if (!ParseItemViewOptions(*task.Find("query"), &options, &error)) return 3;
    const auto view = task.GetBool("conversation") ? StoredItemView::kConversation
                                                  : StoredItemView::kInputList;
    const auto page = PageStoredItems(*task.Find("items"), options, view);
    if (!page.ok()) return 4;
    std::cout << OutputJson(page.value) << '\n';
  }
}
