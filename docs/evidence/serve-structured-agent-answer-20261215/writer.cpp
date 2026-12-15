#include <iostream>
#include <string>

#include "q4t/server/output_schema.h"
#include "q4t/server/responses_output.h"
#include "src/server/responses_json.h"

int main() {
  using namespace q4t::server;
  using namespace responses_detail;
  const auto schema = Object(
      {{"type", String("object")},
       {"required", Array({String("id")})},
       {"properties", Object({{"id", Object({{"type", String("integer")}})}})},
       {"additionalProperties", Boolean(false)}});
  const auto format = Object({{"type", String("json_schema")},
                              {"name", String("record")},
                              {"strict", Boolean(true)},
                              {"schema", schema}});
  const auto tool =
      Object({{"type", String("function")}, {"name", String("read")}});
  for (const std::string mode :
       {"typed", "bad-schema", "child-only", "child-refusal", "required",
        "root-refusal", "wait", "wrong-json", "truncated"}) {
    const bool required = mode == "required";
    const bool action = mode == "wait" || required;
    auto options = Object({{"model", String("native-cpu")},
                           {"tools", action ? Array({tool}) : Array()},
                           {"tool_choice", required ? tool : String("auto")},
                           {"store", Boolean(true)},
                           {"parallel_tool_calls", Boolean(false)}});
    if (!required) Set(&options, "text", Object({{"format", format}}));
    ResponsesOutput output;
    std::string wire, part;
    std::string id = "resp_" + mode;
    for (char& ch : id)
      if (ch == '-') ch = '_';
    if (!output.Init(options, id, 42, false) || !output.Start(&wire)) return 1;
    const bool refused = required || mode == "child-refusal";
    auto body = refused ? Object({{"type", String("refusal")},
                                  {"refusal", String("私有信息")}})
                        : Object({{"type", String("output_text")},
                                  {"text", String(R"({"id":7})")},
                                  {"annotations", Array()},
                                  {"logprobs", Array()}});
    auto item = Object({{"type", String("message")},
                        {"role", String("assistant")},
                        {"id", String("msg_helper")},
                        {"status", String("completed")},
                        {"agent", Object({{"agent_name", String("helper")}})},
                        {"content", Array({body})}});
    if (!output.AppendAgentItem(item, &part)) return 2;
    wire += part;
    if (mode != "child-only" && !refused) {
      ResponseDelta delta;
      if (mode == "wait") {
        delta.kind = ResponseDelta::Kind::kTool;
        delta.call = {0, "call_client", "read", "{}"};
      } else if (mode == "root-refusal") {
        delta.kind = ResponseDelta::Kind::kRefusal;
        delta.text = "无法回答";
      } else {
        delta.kind = ResponseDelta::Kind::kContent;
        delta.text = mode == "typed"        ? R"({"id":9007199254740993})"
                     : mode == "bad-schema" ? R"({"id":"other"})"
                     : mode == "truncated"  ? R"({"id":)"
                                            : "not-json";
      }
      if (!output.Append(delta, "null", &part)) return 3;
      wire += part;
    }
    if (!output.Finish(mode == "truncated", mode == "wait" ? 1 : 0,
                       {30, 0, 10, 0}, 43, &part))
      return 4;
    wire += part;
    Set(&options, "input", String("project record"));
    Set(&options, "stream", Boolean(true));
    std::cout << OutputJson(Object({{"name", String(mode)},
                                    {"request", options},
                                    {"response", output.Snapshot()},
                                    {"sse", String(wire)}}))
              << '\n';
  }
}
