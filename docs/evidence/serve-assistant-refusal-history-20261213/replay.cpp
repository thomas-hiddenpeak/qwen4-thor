// Rebuild a Run's model input from a captured Assistant and thread history.
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#include "assistant_runs_internal.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_plan.h"
#include "responses_json.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::responses_detail;

void Check(const q4t::Status& status) {
  if (!status) throw std::runtime_error(status.message());
}

std::string Prompt(const Json& request, const ChatRequestPlan& plan) {
  std::vector<VisionItem> media;
  std::string prompt, param;
  Check(PrepareChatPrompt(plan.Request(request), plan.constraints, &prompt,
                          &media, &param));
  return prompt;
}

Json Replay(const Json& capture) {
  const auto& assistant = *capture.Find("assistant");
  ChatPlanConfig config;
  config.model = assistant.GetString("model");
  const auto record = Object({{"data", Object({
      {"assistant", assistant}, {"reasoning_effort", String("none")}})}});
  Json run, native;
  auto result = assistant_detail::PrepareRunSettings(
      record, *capture.Find("thread"), *capture.Find("request"), config,
      "run_replay", 1, &run, &native);
  if (!result.ok()) throw std::runtime_error(result.message);
  ChatPlanError error;
  ResponsesEnvelope envelope;
  Check(ParseResponsesEnvelope(native, config, &envelope, &error));
  ResponsesGenerationPlan plan;
  Check(PrepareResponsesGeneration(envelope, *native.Find("input"), config,
                                   &plan, &error));
  const auto& direct = *capture.Find("chat");
  ChatRequestPlan chat;
  Check(PlanChatRequest(direct, config, &chat, &error));
  const auto generated = Prompt(plan.generation_request, plan.chat);
  return Object({{"input", *native.Find("input")},
                 {"run_prompt", String(generated)},
                 {"chat_prompt", String(Prompt(direct, chat))}});
}
}  // namespace

int main() {
  try {
    std::string line;
    while (std::getline(std::cin, line)) {
      q4t::io::Json capture;
      Check(q4t::io::ParseJson(line, &capture));
      std::cout << q4t::server::OutputJson(Replay(capture)) << '\n';
    }
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
