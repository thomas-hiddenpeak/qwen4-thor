// Observe initial, active and discovered declarations without execution.
// No model, external service, tool execution or persistent response.
#include <iostream>
#include <string>

#include "q4t/server/request_json.h"
#include "q4t/server/responses_plan.h"
#include "q4t/server/responses_tool_search.h"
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
    if (status)
      status = PrepareResponsesGeneration(envelope, *row.Find("resolved"),
                                          config, &plan, &error);
    auto discovered = Array();
    if (status && row.Has("lookup")) {
      ResponsesToolCatalog catalog;
      status = PlanResponsesToolCatalog(*request.GetArray("tools"), &catalog,
                                        &error);
      if (status)
        status = DiscoverResponsesTools(catalog, *row.Find("lookup"),
                                         &discovered, &error);
    }
    if (!status) {
      std::cerr << row.GetString("name") << " " << error.param << " "
                << status.message() << "\n";
      return 3;
    }
    std::cout << OutputJson(Object({
        {"name", String(row.GetString("name"))},
        {"beta", Boolean(config.responses_multi_agent)},
        {"initial", plan.effective_tools},
        {"active", plan.active_tools},
        {"discovered", discovered},
        {"constrained", Boolean(plan.chat.constraints.active)}})) << '\n';
  }
}
