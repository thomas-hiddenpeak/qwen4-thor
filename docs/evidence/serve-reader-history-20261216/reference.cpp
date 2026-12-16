#include <iostream>

#include "q4t/server/conversation_state.h"
#include "q4t/server/responses_state.h"
#include "q4t/server/responses_tool_search.h"
#include "tests/server_responses_compaction_test.cpp"

namespace {
bool ProbeReference() {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ConversationState conversations(objects);
  ResponsesState state(objects);
  const auto input = Parse(R"([{"type":"additional_tools","role":"developer",
    "tools":[{"type":"function","name":"read_project_record","strict":true,
    "parameters":{"type":"object","additionalProperties":false,
    "properties":{"path":{"type":"string","format":"hostname"}},
    "required":["path"]}}]}])");
  const auto original = state.ResolveItems(input, Access());
  Q4T_CHECK(Ok(original));
  Q4T_CHECK(Ok(conversations.Create(Parse("{}"), original.value, Access())));
  const auto& item = original.value.array[0];
  for (auto ref : {Parse(R"([{"type":"item_reference"}])"),
                   Parse(R"([{"type":null}])"), Parse("[{}]")}) {
    String(&ref.array[0], "id", item.GetString("id"));
    auto restored = state.ResolveItems(ref, Access());
    Q4T_CHECK(Ok(restored));
    Q4T_CHECK(OutputJson(restored.value) == OutputJson(original.value));
    ResponsesToolHistory plan;
    ChatPlanError error;
    Q4T_CHECK(ResolveResponsesToolHistory(Parse("[]"), restored.value, &plan,
                                          &error));
    Q4T_CHECK(plan.activations.size() == 1);
    Q4T_CHECK(OutputJson(plan.active) == OutputJson(*item.Find("tools")));
    Q4T_CHECK(state.ResolveItems(ref, Access("client:other")).http_status ==
              404);
    std::cout << "restored=1 activated=1 wrong_tenant=404\n";
  }
  return true;
}
}  // namespace

int main(int argc, char** argv) {
  int worker = q4t::server::MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  return ProbeReference() ? 0 : 1;
}
