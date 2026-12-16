#include "q4t/server/conversation_state.h"
#include "q4t/server/responses_input.h"
#include "q4t/server/responses_state.h"
#include "q4t/test.h"

#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>

Q4T_TEST(assistant_history_read_and_replay) {
  using namespace q4t::server;
  using q4t::io::Json;
  namespace fs = std::filesystem;
  const auto root = fs::path(std::getenv("Q4T_TEST_OUTPUT_DIR"));
  ObjectStoreOptions options;
  options.directory = (root / "objects").string();
  ObjectStore storage(options);
  ResponsesState responses(storage);
  ConversationState conversations(storage);
  std::ifstream input(std::getenv("Q4T_HISTORY_IDS"));
  std::ofstream result(root / "replay.tsv");
  Q4T_CHECK(input.good() && result.good());
  std::string id, thread;
  size_t count = 0;
  while (input >> id >> thread) {
    StateAccess access{"client:history", std::chrono::steady_clock::now() +
                                             std::chrono::seconds(5), {}};
    const auto saved = conversations.RetrieveItem(thread, id, {}, access);
    Q4T_CHECK(saved.ok() && saved.value.GetString("id") == id);
    Json request, refs;
    Q4T_CHECK(q4t::io::ParseJson(
        R"([{"type":"item_reference","id":")" + id + R"("}])", &refs, true));
    auto reply = responses.ResolveItems(refs, access);
    Q4T_CHECK(reply.ok() && reply.value.array.size() == 1 &&
              reply.value.array.front().GetString("id") == id);
    Q4T_CHECK(q4t::io::ParseJson("{}", &request));
    request.object.emplace_back("input", std::move(reply.value));
    ResponsesInputPlan plan;
    ChatPlanError error;
    const auto status = NormalizeResponsesInput(request, &plan, &error);
    result << id << "\tread\t" << (status ? "ok" : error.param) << '\t'
           << plan.messages.array.size() << '\n';
    ++count;
  }
  Q4T_CHECK(input.eof() && count > 0 && result.good());
  return true;
}
