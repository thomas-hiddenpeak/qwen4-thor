// CPU-only Responses admission and error rendering. No model or HTTP listener.
#include <chrono>
#include <iostream>
#include <string>
#include <string_view>

#include "q4t/server/http_response.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_api.h"
#include "q4t/server/responses_plan.h"
#include "q4t/server/responses_tokens.h"

namespace {
using namespace q4t::server;

void Result(int status, const std::string& message, std::string_view code,
            std::string_view param) {
  std::cout << "{\"status\":" << status << ",\"body\":"
            << detail::ErrorJson(status, message, code, param) << "}\n";
}

void Result(const ObjectReply& reply) {
  Result(reply.http_status, reply.ClientMessage(), reply.ClientCode(),
         reply.value.GetString("param"));
}
}  // namespace

int main() {
  using namespace q4t::server;
  ChatPlanConfig config;
  config.model = "cpu";
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json row;
    if (!q4t::io::ParseJson(line, &row, true, kSchemaJsonLimits)) return 2;
    const auto method = row.GetString("method");
    auto target = row.GetString("path");
    NormalizeResponsesPostTarget(method, target);
    if (row.GetBool("pressure")) {
      // Render only. No connection or memory pressure is applied here.
      Result(503, "connection capacity exhausted", "capacity_exhausted", "");
      continue;
    }
    if (method == "POST" &&
        (target == "/v1/responses" || target == "/v1/responses/compact" ||
         target == "/v1/responses/input_tokens")) {
      const auto* body = row.Find("body");
      if (!body || !body->Has("unknown_option")) return 3;
      ResponsesEnvelope envelope;
      if (target == "/v1/responses/input_tokens") {
        // Fail on an unknown option before opening any store.
        ObjectStore store(ObjectStoreOptions{});
        StateAccess access{"local:cpu", std::chrono::steady_clock::now() +
                                            std::chrono::seconds(5), {}};
        ResponsesGenerationPlan generation;
        auto count = config;
        count.count_input_only = true;
        auto reply = PrepareResponsesTokenCount(*body, count, store, access,
                                                &envelope, &generation);
        if (reply.ok()) return 4;
        Result(reply);
        continue;
      }
      ChatPlanError error;
      q4t::io::Json normalized;
      const auto status =
          target == "/v1/responses"
              ? ParseResponsesEnvelope(*body, config, &envelope, &error)
              : NormalizeResponsesCompactRequest(*body, config, &normalized,
                                                 &error);
      if (status) return 5;
      Result(error.http_status, status.message(), error.code, error.param);
    } else {
      ResponsesReadPlan plan;
      auto control = target;
      if (const auto pos = control.find(row.GetString("rid"));
          pos == std::string::npos) {
        return 7;
      } else {
        control.replace(pos, 129, "resp_known");
      }
      if (!PlanResponsesRead(method, control, "", &plan).ok()) return 8;
      auto reply = PlanResponsesRead(method, target, "", &plan);
      if (reply.ok()) return 6;
      Result(reply);
    }
  }
}
