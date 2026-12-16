#include "q4t/server/conversation_state.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/server/responses_state.h"
#include "q4t/test.h"

#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>

Q4T_TEST(assistant_history_metadata_probe) {
  using namespace q4t::server;
  namespace fs = std::filesystem;
  const auto root = fs::path(std::getenv("Q4T_TEST_OUTPUT_DIR"));
  ObjectStoreOptions options;
  options.directory = (root / "objects").string();
  ObjectStore storage(options);
  ResponsesState responses(storage);
  ConversationState conversations(storage);
  std::ifstream input(std::getenv("Q4T_HISTORY_INPUT"));
  std::ofstream result(root / "observed.tsv");
  Q4T_CHECK(input.good() && result.good());
  std::string line;
  int count = 0;
  while (std::getline(input, line)) {
    q4t::io::Json row;
    Q4T_CHECK(q4t::io::ParseJson(line, &row, true));
    const auto* items = row.GetArray("items");
    Q4T_CHECK(items && items->array.size() == 1);
    const auto& item = items->array[0];
    StateAccess access{"client:history", std::chrono::steady_clock::now() +
                                             std::chrono::seconds(5), {}};
    ChatPlanError error;
    const auto valid = ValidateResponsesItemShape(
        item, ResponsesItemShape::kInput, &error, "input[0]");
    const auto resolved = responses.ResolveItems(*items, access);
    const auto created = conversations.Create({}, *items, access);
    const auto param = [](const ObjectReply& r) {
      return r.ok() ? std::string("ok") :
          r.code + "/" + std::to_string(r.http_status) + "/" +
              r.value.GetString("param");
    };
    result << row.GetString("case") << '\t'
           << (valid.ok() ? "ok" : error.param) << '\t'
           << param(resolved) << '\t' << param(created) << '\n';
    ++count;
  }
  Q4T_CHECK(input.eof() && count > 0 && result.good());
  return true;
}
