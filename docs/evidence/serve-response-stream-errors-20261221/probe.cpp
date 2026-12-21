// Render a stored failed stream after an incomplete tool argument, CPU only.
#include <iostream>
#include <string>

#include "q4t/server/request_json.h"
#include "q4t/server/responses_output.h"
#include "q4t/server/responses_plan.h"
#include "src/server/object_protocol.h"

int main() {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  ChatPlanConfig config;
  config.max_len = 8192;
  config.token_vocab = 300000;
  config.structured = true;
  config.model = "org/alias";
  std::string text;
  if (!std::getline(std::cin, text)) return 1;
  q4t::io::Json body;
  if (!q4t::io::ParseJson(text, &body, true, kSchemaJsonLimits)) return 2;
  ResponsesEnvelope envelope;
  ChatPlanError error;
  if (auto status = ParseResponsesEnvelope(body, config, &envelope, &error);
      !status) {
    std::cerr << status.message() << '\n';
    return 3;
  }
  ResponsesGenerationPlan plan;
  if (auto status = PrepareResponsesGeneration(
          envelope, *body.Find("input"), config, &plan, &error);
      !status) {
    std::cerr << status.message() << '\n';
    return 8;
  }
  Set(&envelope.options, "tools", plan.effective_tools);
  Set(&envelope.options, "tool_choice", String("auto"));
  ResponsesOutput output;
  if (!output.Init(envelope.options, "resp_failure", 42, false)) return 4;
  std::string wire;
  if (!output.Start(&wire)) return 5;
  std::cout << wire;
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.tool_start = true;
  delta.call = {0, "call_0", "lookup", "{", false};
  if (!output.Append(delta, "null", &wire)) return 6;
  std::cout << wire;
  if (!output.Fail("explicit_cancel", "request cancelled", &wire)) return 7;
  std::cout << wire;
}
