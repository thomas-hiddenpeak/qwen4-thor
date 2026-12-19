#include "q4t/server/responses_plan.h"

#include "q4t/server/chat_prompt.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
Json Read(const std::string& text) {
  Json result;
  if (!q4t::io::ParseJson(text, &result, true))
    throw std::runtime_error("context fixture JSON");
  return result;
}
struct Fixture {
  ChatPlanConfig config;
  ResponsesEnvelope envelope;
  ResponsesGenerationPlan plan;
  ChatPlanError error;
  Fixture() {
    config.model = "context-fixture";
    config.max_len = 1024;
    config.structured = true;
  }
  bool Prepare(const std::string& input, const std::string& extra = "") {
    const auto request = Read(R"({"reasoning":{"effort":"none"},"store":false,)"
                              R"("truncation":"auto","input":)" +
                              input + extra + '}');
    return ParseResponsesEnvelope(request, config, &envelope, &error) &&
           PrepareResponsesGeneration(envelope, *request.Find("input"), config,
                                      &plan, &error);
  }
  q4t::Status Measure(const ResponsesGenerationPlan& candidate,
                      ChatPlanError* failure) {
    const auto& request = candidate.chat.Request(candidate.generation_request);
    std::string prompt;
    std::vector<VisionItem> media;
    auto status =
        PrepareChatPrompt(request, candidate.chat.constraints, &prompt, &media,
                          &failure->param, &failure->code);
    if (!status) return status;
    std::vector<uint32_t> tokens;
    ChatPromptBudget budget;
    // A deterministic byte-token fixture measures the real rendered template;
    // actual Qwen tokenization is covered by the later HTTP short validation.
    return EncodeChatPrompt(
        request, config, prompt,
        [](std::string_view text, std::vector<uint32_t>* out) {
          out->assign(text.begin(), text.end());
          return q4t::Status();
        },
        &tokens, &budget, failure);
  }
  bool Fit() {
    return FitResponsesContext(
               envelope, config,
               [this](const auto& candidate, auto* failure) {
                 return Measure(candidate, failure);
               },
               &plan, &error)
        .ok();
  }
};
std::string Message(const std::string& role, const std::string& text) {
  return "{\"role\":\"" + role + "\",\"content\":\"" + text + "\"}";
}
std::string AgentListHistory(const std::string& text) {
  return R"({"type":"multi_agent_call","action":"list_agents","call_id":"ac",)"
         R"("arguments":"{}"},{"type":"multi_agent_call_output",)"
         R"("action":"list_agents","call_id":"ac","output":[)"
         R"({"type":"output_text","annotations":[],"text":")" +
         text + R"("}]})";
}
}  // namespace

Q4T_TEST(responses_context_preserves_fitting_input_and_disabled_contract) {
  Fixture f;
  Q4T_CHECK(f.Prepare(R"("short input")"));
  const auto original = OutputJson(f.plan.generation_request);
  Q4T_CHECK(f.Fit() && f.plan.truncated_items == 0);
  Q4T_CHECK(OutputJson(f.plan.generation_request) == original);
  f.envelope.truncate = false;
  bool measured = false;
  Q4T_CHECK(FitResponsesContext(
      f.envelope, f.config,
      [&](const auto&, auto*) {
        measured = true;
        return q4t::Status::Fail("disabled must not trim");
      },
      &f.plan, &f.error));
  Q4T_CHECK(!measured);
  return true;
}

Q4T_TEST(
    responses_context_trims_old_prefix_keeps_instructions_and_active_turn) {
  Fixture f;
  const auto input = '[' + Message("user", std::string(2000, 'a')) + ',' +
                     Message("assistant", std::string(2000, 'b')) + ',' +
                     Message("user", "current question") + ']';
  Q4T_CHECK(f.Prepare(input, R"(,"instructions":"Keep this instruction.")"));
  const auto original = OutputJson(f.envelope.request);
  Q4T_CHECK(f.Fit() && f.plan.truncated_items == 2);
  Q4T_CHECK(f.plan.input.items.array.size() == 1);
  Q4T_CHECK(f.plan.input.items.array[0].GetString("content") ==
            "current question");
  Q4T_CHECK(f.plan.input.messages.array[0].GetString("content") ==
            "Keep this instruction.");
  Q4T_CHECK(f.plan.input.message_paths.back() == "input[2]");
  Q4T_CHECK(OutputJson(f.envelope.request) == original);
  return true;
}

Q4T_TEST(responses_context_never_drops_oversized_active_user_request) {
  Fixture f;
  Q4T_CHECK(f.Prepare('[' + Message("user", std::string(2000, 'x')) + ']'));
  const auto before = OutputJson(f.plan.input.items);
  Q4T_CHECK(!f.Fit() && f.error.code == "context_length_exceeded");
  Q4T_CHECK(f.error.param == "input");
  Q4T_CHECK(OutputJson(f.plan.input.items) == before &&
            !f.plan.truncated_items);
  return true;
}

Q4T_TEST(responses_context_parallel_calls_and_outputs_are_not_split) {
  Fixture f;
  const auto input =
      '[' + Message("assistant", std::string(2000, 'x')) +
      R"(,{"type":"function_call","call_id":"a","name":"read","arguments":"{}"},)"
      R"({"type":"custom_tool_call","call_id":"b","name":"query","input":"opaque"},)"
      R"({"type":"custom_tool_call_output","call_id":"b","output":"second"},)"
      R"({"type":"function_call_output","call_id":"a","output":"first"}])";
  Q4T_CHECK(f.Prepare(input));
  std::vector<size_t> measured;
  const auto status = FitResponsesContext(
      f.envelope, f.config,
      [&](const auto& candidate, auto* error) {
        measured.push_back(candidate.input.items.array.size());
        return f.Measure(candidate, error);
      },
      &f.plan, &f.error);
  Q4T_CHECK(status && f.plan.truncated_items == 1);
  Q4T_CHECK(measured == std::vector<size_t>({5, 4}));
  f.config.max_len = 32;
  Q4T_CHECK(!f.Fit() && f.plan.input.items.array.size() == 4);
  return true;
}

Q4T_TEST(responses_context_reasoning_remains_attached_to_following_item) {
  Fixture f;
  const auto input =
      '[' + Message("assistant", std::string(2000, 'x')) +
      R"(,{"type":"reasoning","id":"rs_context","summary":[],)"
      R"("content":[{"type":"reasoning_text","text":"prior analysis"}]},)" +
      Message("assistant", "answer") + ']';
  Q4T_CHECK(f.Prepare(input));
  Q4T_CHECK(f.Fit() && f.plan.truncated_items == 1);
  Q4T_CHECK(f.plan.input.items.array.size() == 2);
  Q4T_CHECK(f.plan.input.items.array[0].GetString("type") == "reasoning");
  return true;
}

Q4T_TEST(responses_context_does_not_hide_invalid_tool_history_or_quota) {
  Fixture f;
  Q4T_CHECK(!f.Prepare(
      '[' + Message("assistant", std::string(2000, 'x')) +
      R"(,{"type":"function_call_output","call_id":"missing","output":"x"},)" +
      Message("user", "question") + ']'));
  Q4T_CHECK(f.Prepare('[' + Message("user", "question") + ']'));
  ClientLimits limits;
  limits.max_prompt_tokens = 1;
  f.config.client_limits = &limits;
  Q4T_CHECK(!f.Fit() && f.error.code == "client_prompt_limit_exceeded");
  Q4T_CHECK(f.plan.truncated_items == 0);
  return true;
}

Q4T_TEST(responses_context_callback_error_does_not_partially_replace_plan) {
  Fixture f;
  Q4T_CHECK(f.Prepare('[' + Message("user", std::string(2000, 'x')) + ',' +
                      Message("user", "current") + ']'));
  const auto before = OutputJson(f.plan.input.items);
  int calls = 0;
  Q4T_CHECK(!FitResponsesContext(
      f.envelope, f.config,
      [&](const auto& candidate, auto* error) {
        if (++calls == 1) return f.Measure(candidate, error);
        *error = {"request_cancelled", "input", 499};
        return q4t::Status::Fail("cancelled");
      },
      &f.plan, &f.error));
  Q4T_CHECK(calls == 2 && f.error.http_status == 499);
  Q4T_CHECK(OutputJson(f.plan.input.items) == before);
  return true;
}

Q4T_TEST(responses_context_preserves_source_parts_through_phase_and_guidance) {
  Fixture f;
  Q4T_CHECK(f.Prepare(R"([{"role":"user","content":"old"},
      {"role":"assistant","phase":"commentary",
       "content":[{"type":"input_text","text":"progress"}]},
      {"role":"assistant","phase":"final_answer","content":"done"},
      {"role":"user","content":[{"type":"input_text",
       "text":"[Response phase: commentary]\n"}]}])",
      R"(,"instructions":"Read carefully","text":{"verbosity":"low"})"));
  const auto map = [&](std::string param) {
    ResponsesInputErrorParam(f.plan.input, &param);
    return param;
  };
  Q4T_CHECK(map("messages[0].content") == "input");
  Q4T_CHECK(map("messages[1].content") == "instructions");
  Q4T_CHECK(map("messages[3].content[0].text") == "input[1].phase");
  Q4T_CHECK(map("messages[3].content[1].text") == "input[1].content[0].text");
  Q4T_CHECK(map("messages[4].content[1].text") == "input[2].content");
  Q4T_CHECK(map("messages[5].content[0]") == "input[3].content[0]");
  int calls = 0;
  Q4T_CHECK(!FitResponsesContext(
      f.envelope, f.config,
      [&](const auto&, auto* error) {
        if (++calls == 1)
          *error = {"context_length_exceeded", "input"};
        else
          *error = {"invalid_request", "messages[2].content[1].text"};
        return q4t::Status::Fail("fixture measurement");
      },
      &f.plan, &f.error));
  Q4T_CHECK(calls == 2 && f.error.param == "input[1].content[0].text");
  // Simulate a prior turn plus an item reference. If measurement discovers
  // the problem after a cut, the reference still exposes no private parts.
  using Kind = ResponsesInputOrigin::Kind;
  f.plan.input.public_origins = {{Kind::kConversation}, {Kind::kReference, 0},
                                {Kind::kMessage, 1}, {Kind::kMessage, 2}};
  calls = 0;
  Q4T_CHECK(FitResponsesContext(
      f.envelope, f.config,
      [&](const auto&, auto* error) -> q4t::Status {
        if (++calls == 2) return {};
        *error = {"context_length_exceeded", "input"};
        return q4t::Status::Fail("fixture measurement");
      },
      &f.plan, &f.error));
  Q4T_CHECK(f.plan.truncated_items == 1);
  Q4T_CHECK(map("messages[2].content[1].text") == "input[0]");
  Q4T_CHECK(map("messages[3].content[1].text") == "input[1].content");
  Q4T_CHECK(map("messages[4].content[0].text") == "input[2].content[0].text");
  return true;
}

Q4T_TEST(responses_context_removes_a_patch_call_with_its_failed_result) {
  Fixture f;
  Q4T_CHECK(f.Prepare(R"([{"type":"apply_patch_call","call_id":"patch",
    "status":"completed","operation":{"type":"delete_file","path":"draft.md"}},
    {"type":"apply_patch_call_output","call_id":"patch","status":"failed",
     "output":"file absent"},{"role":"user","content":"next"}])"));
  std::vector<size_t> measured;
  Q4T_CHECK(FitResponsesContext(
      f.envelope, f.config,
      [&](const auto& candidate, auto* error) -> q4t::Status {
        measured.push_back(candidate.input.items.array.size());
        if (measured.back() == 1) return {};
        error->code = "context_length_exceeded";
        return q4t::Status::Fail("fixture context limit");
      },
      &f.plan, &f.error));
  Q4T_CHECK(measured == std::vector<size_t>({3, 1}) &&
            f.plan.truncated_items == 2);
  return true;
}

Q4T_TEST(responses_context_keeps_shell_history_with_its_command_output) {
  Fixture f;
  Q4T_CHECK(f.Prepare(R"([{"type":"shell_call","call_id":"s",
    "action":{"commands":["read project"]}},
    {"type":"shell_call_output","call_id":"s","output":[{"stdout":"line",
     "stderr":"","outcome":{"type":"exit","exit_code":0}}]},
    {"role":"user","content":"next"}])"));
  std::vector<size_t> measured;
  Q4T_CHECK(FitResponsesContext(
      f.envelope, f.config,
      [&](const auto& candidate, auto* error) -> q4t::Status {
        measured.push_back(candidate.input.items.array.size());
        if (measured.back() == 1) return {};
        error->code = "context_length_exceeded";
        return q4t::Status::Fail("fixture context limit");
      },
      &f.plan, &f.error));
  Q4T_CHECK(measured == std::vector<size_t>({3, 1}) &&
            f.plan.truncated_items == 2);
  return true;
}

Q4T_TEST(responses_context_removes_a_completed_agent_turn_as_a_pair) {
  Fixture f;
  f.config.responses_multi_agent = true;
  Q4T_CHECK(f.Prepare('[' + AgentListHistory(std::string(2000, 'x')) + ',' +
                      Message("user", "next") + ']'));
  const auto before = OutputJson(f.envelope.request);
  std::vector<size_t> measured;
  const auto fit = FitResponsesContext(
      f.envelope, f.config,
      [&](const auto& candidate, auto* error) {
        measured.push_back(candidate.input.items.array.size());
        return f.Measure(candidate, error);
      },
      &f.plan, &f.error);
  Q4T_CHECK(fit && measured == std::vector<size_t>({3, 1}));
  Q4T_CHECK(f.plan.truncated_items == 2);
  Q4T_CHECK(f.plan.input_source_indices == std::vector<size_t>({2}));
  Q4T_CHECK(f.plan.input.message_paths.back() == "input[2]");
  Q4T_CHECK(f.plan.input.items.array.back().GetString("content") == "next");
  Q4T_CHECK(OutputJson(f.envelope.request) == before);
  return true;
}

Q4T_TEST(responses_context_protects_an_active_agent_result_and_its_call) {
  Fixture f;
  f.config.responses_multi_agent = true;
  Q4T_CHECK(f.Prepare('[' + Message("assistant", std::string(2000, 'x')) +
                      ',' + AgentListHistory("one worker") + ']'));
  Q4T_CHECK(f.Fit() && f.plan.truncated_items == 1);
  Q4T_CHECK(f.plan.input_source_indices == std::vector<size_t>({1, 2}));
  const auto retained = OutputJson(f.plan.input.items);
  Q4T_CHECK(f.plan.input.messages.array.back().GetString("tool_call_id") ==
            "ac");
  f.config.max_len = 32;
  Q4T_CHECK(!f.Fit() && f.error.code == "context_length_exceeded");
  Q4T_CHECK(f.plan.truncated_items == 1 &&
            OutputJson(f.plan.input.items) == retained);
  return true;
}
