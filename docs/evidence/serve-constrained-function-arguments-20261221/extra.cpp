// Native Responses planning and direct function argument validation.
// No model, external service, tool execution or persistent response.
#include <iostream>
#include <string>

#include "q4t/server/request_json.h"
#include "q4t/server/responses_plan.h"
#include "q4t/server/schema_graph.h"
#include "src/server/object_protocol.h"

int main() {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json row;
    if (!q4t::io::ParseJson(line, &row, true, kSchemaJsonLimits)) return 2;
    const auto& request = *row.Find("request");
    ChatPlanConfig config;
    config.model = "qwen3.8-flash-next";
    config.max_len = 8192;
    config.token_vocab = 300000;
    config.structured = true;
    config.responses_multi_agent = row.GetBool("beta");
    ResponsesEnvelope envelope;
    ResponsesGenerationPlan plan;
    ChatPlanError error;
    auto status = ParseResponsesEnvelope(request, config, &envelope, &error);
    // PrepareContinuation removes exhausted hosted tools and relaxes the
    // required choice after its first native call.
    if (status && row.GetInt("spent")) {
      envelope.native_tools_exhausted = true;
      if (request.GetString("tool_choice") == "required")
        Set(&envelope.request, "tool_choice", String("auto"));
    }
    if (status)
      status = PrepareResponsesGeneration(envelope, *request.Find("input"),
                                          config, &plan, &error);
    if (!status) {
      std::cerr << row.GetString("name") << " " << error.param << " "
                << status.message() << "\n";
      return 3;
    }
    const auto name = ResponsesToolModelName(row.GetString("namespace"),
                                             "lookup", "function");
    const auto& constraints = plan.chat.constraints;
    if (!constraints.AllowsTool(name)) return 4;
    const auto* tools = plan.generation_request.GetArray("tools");
    if (!tools) return 5;
    const Json* fn = nullptr;
    for (const auto& tool : tools->array) {
      const auto* body = tool.Find("function");
      if (body && body->GetString("name") == name) {
        if (fn) return 6;
        fn = body;
      }
    }
    if (!fn || !fn->Has("parameters")) return 7;
    const auto& schema = *fn->Find("parameters");
    bool accepted = true;
    bool completion = false;
    if (constraints.active) {
      OutputSchemaGraph graph;
      status = graph.Init(schema, fn->GetBool("strict"), &error.param);
      if (!status && !fn->GetBool("strict") &&
          !status.message().starts_with("schema_resource_exhausted:")) {
        status = graph.Init(schema, false, &error.param, "parameters",
                            OutputSchemaPurpose::kToolResult);
        completion = true;
      }
      if (!status) return 8;
      accepted = graph.Check(*row.Find("value")).ok();
    }
    std::cout << OutputJson(Object({
        {"name", String(row.GetString("name"))},
        {"beta", Boolean(config.responses_multi_agent)},
        {"strict", Boolean(fn->GetBool("strict"))},
        {"parameters", schema},
        {"active", Boolean(constraints.active)},
        {"completion", Boolean(completion)},
        {"accepted", Boolean(accepted)}})) << '\n';
  }
}
