// Exercise the actual CPU Chat planner and expose conditional tool defaults.
#include <iostream>
#include <string>
#include <vector>

#include "q4t/io/json.h"
#include "q4t/server/chat_plan.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_response_parser.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/request_json.h"

int main() {
  using namespace q4t::server;
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.structured = true;
  config.token_vocab = 300000;
  std::cout << std::boolalpha;
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json input;
    if (!q4t::io::ParseJson(line, &input, true, kSchemaJsonLimits)) return 1;
    ChatRequestPlan plan;
    ChatPlanError error;
    auto status = PlanChatRequest(input, config, &plan, &error);
    const auto& request = plan.Request(input);
    ChatStorageOptions storage;
    std::string prompt;
    std::vector<VisionItem> media;
    if (status)
      status = ParseChatStorageOptions(request, &storage, &error.param);
    if (status)
      status = PrepareChatPrompt(request, plan.constraints, &prompt, &media,
                                 &error.param);
    if (status) {
      ChatResponseParser parser;
      status = parser.Init(request, prompt, "tool-projection", true,
                           plan.legacy_output);
    }
    if (!status) {
      std::cout << detail::ErrorJson(error.http_status, status.message(),
                                     error.code, error.param)
                << '\n';
      continue;
    }
    const auto& tool = plan.constraints;
    std::cout << R"({"normalized":)" << EncodeSchemaJson(request)
              << R"(,"choice":)" << static_cast<int>(tool.choice)
              << R"(,"named_tool":")" << detail::JsonEscape(tool.named_tool)
              << R"(","named_type":")" << detail::JsonEscape(tool.named_type)
              << R"(","parallel":)" << tool.parallel
              << R"(,"restricted":)" << tool.restrict_tools
              << R"(,"active":)" << tool.active
              << R"(,"legacy":)" << plan.legacy_output
              << R"(,"schema_receipts":)" << tool.schema_receipts
              << R"(,"json_output":)" << tool.json_output
              << R"(,"structural_tag":")"
              << detail::JsonEscape(tool.structural_tag)
              << R"(","prompt":")" << detail::JsonEscape(prompt)
              << R"(","store":)" << storage.store
              << R"(,"stream":)" << request.GetBool("stream", false)
              << R"(,"choices":)" << plan.sampling.choices << "}\n";
  }
  return std::cin.eof() ? 0 : 2;
}
