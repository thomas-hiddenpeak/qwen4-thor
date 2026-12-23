#include <iostream>
#include <string>

#include "q4t/server/input_contract.h"
#include "q4t/server/responses_agent_tree.h"
#include "responses_json.h"

// Compare the expanded tool set with the exact same native name validator.
int main() {
  using namespace q4t::server;
  using namespace q4t::server::responses_detail;
  for (bool managed : {false, true}) {
    const auto hosted = ResponsesAgentTree::ModelTools(managed);
    const int size = static_cast<int>(hosted.array.size());
    if (size != (managed ? 8 : 6)) return 1;
    for (const auto& definition : hosted.array) {
      const auto name = definition.Find("function")->GetString("name");
      if (ResponsesAgentTree::ActionName(name, managed).empty()) return 2;
      const auto tool = Object({{"type", String("custom")},
                                {"custom", Object({{"name", String(name)}})}});
      auto group = Array({tool});
      if (!ValidateToolDefinitions(Object({{"tools", group}}))) return 3;
      group.array.insert(group.array.end(), hosted.array.begin(),
                         hosted.array.end());
      std::string field;
      if (ValidateToolDefinitions(Object({{"tools", group}}), &field) ||
          field != "tools[" + std::to_string(&definition - hosted.array.data() + 1) +
                       "].function.name")
        return 4;
      std::cout << size << " " << name << " " << field << "\n";
    }
    auto full = hosted;
    for (int i = size; i <= 128; ++i) {
      auto name = String("client_" + std::to_string(i));
      full.array.push_back(Object({{"type", String("function")},
                                  {"function", Object({{"name", name}})}}));
      if (i >= 127) {
        auto ok = ValidateToolDefinitions(Object({{"tools", full}})).ok();
        if (ok != (i == 127)) return 5;
        std::cout << size << " " << (i - size + 1) << " " << ok << "\n";
      }
    }
  }
}
