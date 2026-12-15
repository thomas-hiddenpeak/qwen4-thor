#include <iostream>
#include <string>

#include "q4t/server/output_schema.h"
#include "q4t/server/responses_output.h"
#include "src/server/responses_json.h"

int main() {
  using namespace q4t::server;
  using namespace responses_detail;
  const auto options = Object({{"model", String("native-cpu")},
                               {"tools", Array()},
                               {"tool_choice", String("auto")},
                               {"background", Boolean(false)},
                               {"store", Boolean(true)},
                               {"parallel_tool_calls", Boolean(false)}});
  for (const auto& example :
       {std::pair{"agentop_root_", "multi_agent_close_subagent"},
        std::pair{"agentop_child_", "multi_agent_resume_subagent"},
        std::pair{"agentskill_", "read_skill_file"},
        std::pair{"agentskill_", "read_skill_file_2"},
        std::pair{"agentauto_", "manage_automation"}}) {
    const std::string prefix = example.first, name = example.second;
    const bool agent = prefix.starts_with("agentop_");
    const bool skill = prefix == "agentskill_";
    const std::string arguments = agent   ? R"({"target":"worker"})"
                                  : skill ? R"({"skill":0})"
                                          : R"({"action":"list"})";
    const std::string result = prefix == "agentop_child_"
                                   ? R"({"owner":"worker","result":{}})"
                               : agent ? R"({"owner":"root","result":{}})"
                                       : R"({"data":[]})";
    for (const bool mixed : {false, true}) {
      ResponsesOutput output;
      std::string wire, part;
      if (!output.Init(options, "resp_" + name, 42, false) ||
          !output.Start(&wire))
        return 1;
      for (bool done : {false, true}) {
        auto item = Object(
            {{"type", String(done ? "function_call_output" : "function_call")},
             {"name", String(name)},
             {"id", String(prefix + (done ? "2" : "1"))},
             {"call_id", String("call_hosted")},
             {"status", String("completed")},
             {done ? "output" : "arguments",
              String(done ? result : arguments)}});
        if (!output.AppendAgentItem(item, &part)) return 2;
        wire += part;
      }
      ResponseDelta delta;
      if (mixed) {
        delta.kind = ResponseDelta::Kind::kTool;
        delta.call = {0, "call_client", name, "{}"};
      } else {
        delta.kind = ResponseDelta::Kind::kContent;
        delta.text = "recorded";
      }
      if (!output.Append(delta, "null", &part)) return 3;
      wire += part;
      if (!output.Finish(false, mixed ? 1 : 0, {10, 0, 3, 0}, 43, &part))
        return 4;
      wire += part;
      std::cout << OutputJson(Object({{"name", String(name)},
                                      {"mixed", Boolean(mixed)},
                                      {"resource", output.Snapshot()},
                                      {"sse", String(wire)}}))
                << '\n';
    }
  }
}
