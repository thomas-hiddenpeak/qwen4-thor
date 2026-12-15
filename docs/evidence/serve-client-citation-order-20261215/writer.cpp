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
                               {"store", Boolean(true)},
                               {"parallel_tool_calls", Boolean(false)}});
  ResponsesOutput output;
  std::string wire, part;
  if (!output.Init(options, "resp_speakers", 42, false) || !output.Start(&wire))
    return 1;
  for (const bool refusal : {false, true}) {
    const auto message = refusal ? Object({{"type", String("refusal")},
                                           {"refusal", String("私有信息")}})
                                 : Object({{"type", String("output_text")},
                                           {"text", String("已核对")},
                                           {"annotations", Array()},
                                           {"logprobs", Array()}});
    const auto agent =
        Object({{"agent_name", String(refusal ? "guard" : "reader")}});
    auto item = Object({{"type", String("message")},
                        {"role", String("assistant")},
                        {"id", String(refusal ? "msg_guard" : "msg_reader")},
                        {"status", String("completed")},
                        {"agent", agent},
                        {"content", Array({message})}});
    if (!output.AppendAgentItem(item, &part)) return 2;
    wire += part;
  }
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "公开记录";
  if (!output.Append(delta, "null", &part)) return 3;
  wire += part;
  if (!output.Finish(false, 0, {30, 0, 10, 0}, 43, &part)) return 4;
  wire += part;
  std::cout << OutputJson(Object(
                   {{"response", output.Snapshot()}, {"sse", String(wire)}}))
            << '\n';
}
