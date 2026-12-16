#include <iostream>

#include "q4t/server/responses_tool_search.h"
#include "tests/server_responses_compaction_test.cpp"

namespace {
Json Tool(std::string name) {
  auto item = Parse(R"({"type":"additional_tools","role":"developer",
    "tools":[{"type":"function","name":"read_project_record","strict":true,
    "parameters":{"type":"object","additionalProperties":false,
    "properties":{"path":{"type":"string","pattern":"^docs/MODEL\\.md$"}},
    "required":["path"]}}]})");
  String(&item, "id", name);
  return item;
}

bool Activated(const Json& history, const Json& declarations) {
  ChatPlanError error;
  ResponsesToolHistory plan;
  auto status = ResolveResponsesToolHistory(Parse("[]"), history, &plan, &error);
  if (!status) std::cerr << status.message() << '\n';
  return status && plan.activations.size() == 1 &&
         OutputJson(plan.active) == OutputJson(declarations);
}

bool Probe() {
  const auto tool = Tool("declared");
  auto history = History();
  history.array.insert(history.array.begin() + 1, tool);
  Fixture fixture;
  ObjectStore store(fixture.options);
  StateCipher cipher(store);
  ChatPlanError error;
  auto other = tool;
  String(&Field(&other, "tools").array[0], "name", "unrelated");
  for (const auto mode : {ResponsesCompactionMode::kStandalone,
                          ResponsesCompactionMode::kAutomatic}) {
    const auto plan = Plan(history, mode);
    Q4T_CHECK(plan.compacted_items > 0);
    const auto id = mode == ResponsesCompactionMode::kStandalone
                        ? "cmp_standalone" : "cmp_auto";
    Json sealed, initial, window;
    Q4T_CHECK(Ok(SealResponsesCompaction(cipher, plan, "Summary.", id, Config(),
                                        Access(), &sealed, &initial)));
    Q4T_CHECK(ResponsesCompactionWindow(plan.retained, sealed, &window, &error));
    Q4T_CHECK(Activated(plan.retained, *tool.Find("tools")));
    for (auto prefix : {plan.source, plan.retained, Parse("[]")}) {
      Json expanded;
      const auto size = prefix.array.size();
      prefix.array.push_back(sealed);
      Q4T_CHECK(Ok(OpenResponsesReasoning(cipher, prefix, Config(), Access(),
                                          &expanded)));
      Q4T_CHECK(Activated(expanded, *tool.Find("tools")));
      Q4T_CHECK(OutputJson(expanded) == OutputJson(initial));
      std::cout << id << " prefix=" << size << " active=1\n";
      if (!size) continue;
      prefix.array[1] = other;
      Q4T_CHECK(!OpenResponsesReasoning(cipher, prefix, Config(), Access(),
                                        &expanded).ok());
      std::cout << id << " changed=" << size << " rejected=1\n";
    }
    Json expanded;
    Q4T_CHECK(!OpenResponsesReasoning(cipher, window, Config(),
                                      Access("client:other"), &expanded).ok());
    std::cout << id << " wrong_tenant=1\n";
  }
  auto thought = Parse(R"([{"type":"reasoning","id":"rs_a","summary":[],
    "status":"completed","content":[{"type":"reasoning_text","text":"Notes."}]}])");
  std::string opaque;
  Q4T_CHECK(Ok(SealResponsesReasoning(cipher, history, thought, 0,
                                     Config(), Access(), &opaque)));
  String(&thought.array[0], "encrypted_content", opaque);
  for (size_t start : {0u, 1u, 2u, 5u}) {
    auto supplied = thought;
    supplied.array.insert(supplied.array.begin(), history.array.begin()+start,
                          history.array.end());
    Json expanded;
    Q4T_CHECK(Ok(OpenResponsesReasoning(cipher, supplied, Config(), Access(),
                                        &expanded)));
    Q4T_CHECK(Activated(expanded, *tool.Find("tools")));
    std::cout << "reasoning omitted=" << start << " active=1\n";
  }
  return true;
}
}  // namespace

int main(int argc, char** argv) {
  int worker = q4t::server::MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  return Probe() ? 0 : 1;
}
