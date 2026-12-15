#include <iostream>
#include <string>

#include "q4t/server/output_schema.h"
#include "q4t/server/responses_output.h"
#include "src/server/responses_json.h"

int main() {
  using namespace q4t::server;
  using namespace responses_detail;
  for (bool cut : {false, true}) {
    auto options = Object({{"model", String("native-cpu")},
                           {"tools", Array()},
                           {"tool_choice", String("auto")},
                           {"store", Boolean(true)}});
    ResponsesOutput output;
    std::string wire, part;
    if (!output.Init(options, cut ? "resp_partial" : "resp_complete", 42,
                     false) ||
        !output.Start(&wire))
      return 1;
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kReasoning;
    delta.text = "first step";
    if (!output.Append(delta, {}, &part)) return 2;
    wire += part;
    if (!output.AppendSummary("任务摘要", &part)) return 3;
    wire += part;
    if (!output.Finish(cut, 0, {8, 0, 4, 0}, 43, &part)) return 4;
    wire += part;
    Set(&options, "input", String("project record"));
    Set(&options, "stream", Boolean(true));
    std::cout << OutputJson(Object({{"name", String(cut ? "partial" : "summary")},
                                    {"request", options},
                                    {"response", output.Snapshot()},
                                    {"sse", String(wire)}}))
              << '\n';
  }
}
