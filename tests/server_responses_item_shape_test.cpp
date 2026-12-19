#include "q4t/server/responses_item_shape.h"

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <set>

#include "q4t/server/responses_item_types_data.h"
#include "q4t/trace/sha256.h"
#include "q4t/test.h"

Q4T_TEST(responses_history_message_phase_and_retained_text) {
  using namespace q4t::server;
  for (const auto shape :
       {ResponsesItemShape::kInput, ResponsesItemShape::kConversation}) {
    for (const std::string role : {"user", "system", "developer", "assistant"}) {
      for (const std::string phase :
           {"null", R"("commentary")", R"("final_answer")"}) {
        const auto body =
            R"({"type":"message","id":"msg_1","status":"completed","role":")" +
            role + R"(","phase":)" + phase +
            R"(,"content":[{"type":"input_text","text":"792"}]})";
        q4t::io::Json item;
        Q4T_CHECK(q4t::io::ParseJson(body, &item, true));
        ChatPlanError error;
        const auto status =
            ValidateResponsesItemShape(item, shape, &error, "items[1]");
        Q4T_CHECK(status.ok() == (role == "assistant" || phase == "null"));
        if (!status) {
          Q4T_CHECK(error.param == "items[1].phase" &&
                    error.http_status == 400);
        }
        Q4T_CHECK(!ValidateResponsesItemShape(
            item, ResponsesItemShape::kOutput, &error, "output[0]"));
      }
    }
  }
  return true;
}

Q4T_TEST(responses_history_citations_are_relative_to_each_text_part) {
  using namespace q4t::server;
  for (const auto shape :
       {ResponsesItemShape::kInput, ResponsesItemShape::kConversation}) {
    for (const bool agent : {false, true}) {
      if (agent && shape == ResponsesItemShape::kConversation) continue;
      const std::string head =
          R"({"type":"message","id":"msg_a","role":"assistant",)" +
          std::string(agent ? R"("agent":{"agent_name":"reviewer"},)" : "") +
          R"("status":"completed","content":[
              {"type":"output_text","text":"earlier","annotations":[]},
              {"type":"output_text","text":"中🌱","annotations":[)";
      const auto check = [&](std::string ref, std::string field) {
        q4t::io::Json item;
        if (!q4t::io::ParseJson(head + ref + "]}]}", &item, true)) return false;
        ChatPlanError error;
        const auto status =
            ValidateResponsesItemShape(item, shape, &error, "items[2]", agent);
        if (field.empty()) return status.ok();
        return !status && error.http_status == 400 &&
               error.code == "invalid_request" &&
               error.param == "items[2].content[1].annotations[0]." + field;
      };
      const std::string url = R"({"type":"url_citation","url":"doc:a",)"
                              R"("title":"","start_index":1,"end_index":)";
      Q4T_CHECK(check(url + "2}", ""));
      for (const auto* end : {"0", "1", "1.5", "3", "7", "2.00000000000000001"})
        Q4T_CHECK(check(url + end + "}", "end_index"));
      Q4T_CHECK(check(R"({"type":"file_path","file_id":"f","index":0})", ""));
      Q4T_CHECK(check(R"({"type":"file_path","file_id":"f","index":-1})",
                      "index"));
      Q4T_CHECK(check(R"({"type":"file_citation","file_id":"f",
                          "index":2,"filename":"file"})", ""));
      Q4T_CHECK(check(R"({"type":"container_file_citation","file_id":"f",
                          "filename":"../x","container_id":"box",
                          "start_index":0,"end_index":1})", "filename"));
    }
  }
  return true;
}

Q4T_TEST(responses_history_checks_multi_agent_output_before_replay) {
  using namespace q4t::server;
  q4t::io::Json item;
  Q4T_CHECK(q4t::io::ParseJson(R"({
    "type":"multi_agent_call_output","action":"list_agents","call_id":"ac",
    "output":[{"type":"output_text","text":"🌱","annotations":[
       {"type":"file_citation","file_id":"f","index":2,"filename":"a"}]}]
  })", &item, true));
  ChatPlanError error;
  Q4T_CHECK(!ValidateResponsesItemShape(item, ResponsesItemShape::kInput,
                                        &error, "input[4]", true));
  Q4T_CHECK(error.http_status == 400 &&
            error.param == "input[4].output[0].annotations[0].index");
  return true;
}

Q4T_TEST(responses_history_checks_sampled_and_alternative_tokens) {
  using namespace q4t::server;
  const auto check = [](std::string score, std::string candidate,
                        std::string field) {
    const auto wire =
        R"({"type":"message","id":"msg_a","role":"assistant",)"
        R"("status":"completed","content":[{"type":"output_text",)"
        R"("text":"a","annotations":[],"logprobs":[{"token":"a",)" +
        score + R"(,"top_logprobs":[{"token":"b",)" + candidate + "}]}]}]}";
    q4t::io::Json item;
    if (!q4t::io::ParseJson(wire, &item, true)) return false;
    ChatPlanError error;
    const auto status = ValidateResponsesItemShape(
        item, ResponsesItemShape::kInput, &error, "input[0]");
    if (field.empty()) return status.ok();
    return !status && error.http_status == 400 &&
           error.param == "input[0].content[0].logprobs[0]." + field;
  };
  const std::string valid = R"("bytes":[0,255],"logprob":0)";
  Q4T_CHECK(check(valid, valid, ""));
  for (const auto* byte : {"-1", "256", "1.5", "1.00000000000000001"}) {
    const auto bad = std::string(R"("logprob":-2,"bytes":[0,)") + byte + "]";
    Q4T_CHECK(check(bad, valid, "bytes[1]"));
    Q4T_CHECK(check(valid, bad, "top_logprobs[0].bytes[1]"));
  }
  const std::string positive = R"("bytes":[],"logprob":0.1)";
  Q4T_CHECK(check(positive, valid, "logprob"));
  Q4T_CHECK(check(valid, positive, "top_logprobs[0].logprob"));
  return true;
}

Q4T_TEST(responses_item_errors_prefer_the_declared_type) {
  using namespace q4t::server;
  const auto rejected = [](const char* text, ResponsesItemShape shape,
                           const char* field) {
    q4t::io::Json item;
    Q4T_CHECK(q4t::io::ParseJson(text, &item));
    ChatPlanError error;
    Q4T_CHECK(!ValidateResponsesItemShape(item, shape, &error, "items[0]"));
    Q4T_CHECK(error.http_status == 400 && error.code == "invalid_request");
    Q4T_CHECK(error.param == std::string("items[0].") + field);
    return true;
  };
  for (const auto shape :
       {ResponsesItemShape::kInput, ResponsesItemShape::kOutput,
        ResponsesItemShape::kConversation}) {
    Q4T_CHECK(rejected(
        R"({"type":"function_call","name":"read","arguments":"{}",
            "call_id":"call_a","id":null,"status":"completed"})",
        shape, "id"));
    Q4T_CHECK(rejected(
        R"({"id":null,"name":"read","arguments":"{}","call_id":"call_a",
            "status":"completed","type":"function_call"})",
        shape, "id"));
    Q4T_CHECK(rejected(
        R"({"type":"function_call","name":"read","arguments":"{}",
            "id":"fc_a","call_id":"a","caller":{"type":"program",
            "caller_id":false},"status":"completed"})",
        shape, "caller.caller_id"));
  }
  Q4T_CHECK(rejected(
      R"({"role":"user","content":"hello","type":"message","status":null})",
      ResponsesItemShape::kInput, "status"));
  Q4T_CHECK(rejected(R"({"role":"user","content":"hello","type":null})",
                     ResponsesItemShape::kInput, "type"));
  return true;
}

Q4T_TEST(responses_item_shape_matches_actual_sdk_type_oracle) {
  namespace fs = std::filesystem;
  using namespace q4t::server;
  const char* override = std::getenv("Q4T_ITEM_SHAPE_VECTORS");
  const auto path = override ? fs::path(override)
                             : fs::path(__FILE__).parent_path() /
                                   "fixtures/responses_items/sdk_vectors.json";
  std::ifstream input(path);
  Q4T_CHECK(input.good());
  const std::string text{std::istreambuf_iterator<char>(input), {}};
  q4t::io::Json document;
  Q4T_CHECK(q4t::io::ParseJson(text, &document));
  Q4T_CHECK(document.GetString("profile") == "q4t-sdk-item-shape-oracle-v1");
  Q4T_CHECK(document.GetString("validation_mode") ==
            "concrete-sdk-union-members");
  const auto* http = document.Find("http_source");
  Q4T_CHECK(http && http->IsObject() &&
            http->GetString("component") == "WebSearchToolCall");
  Q4T_CHECK(http->GetString("sha256") ==
            "718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057");
  const auto& data = item_types::kData;
  const auto hash = q4t::trace::HexDigest(q4t::trace::Sha256(
      {reinterpret_cast<const uint8_t*>(data.data()), data.size()}));
  Q4T_CHECK(document.GetString("graph_sha256") == hash);
  const auto* vectors = document.GetArray("vectors");
  Q4T_CHECK(vectors && vectors->array.size() >= 600);
  size_t passed = 0, differences = 0, http_only = 0;
  std::set<std::string> http_shapes;
  std::set<std::string> observed_shapes;
  std::ofstream report;
  if (const auto* root = std::getenv("Q4T_TEST_OUTPUT_DIR"))
    report.open(fs::path(root) / "item-shape-differential.log");
  for (const auto& vector : vectors->array) {
    const auto shape = vector.GetString("shape");
    const bool shell = shape == "shell_auto" || shape == "shell_reference";
    Q4T_CHECK(shell || shape == "input_item" || shape == "output_item" ||
              shape == "conversation_item");
    observed_shapes.insert(shape);
    ChatPlanError error;
    const auto* value = vector.Find("input");
    Q4T_CHECK(value != nullptr);
    const bool sdk_expected = vector.GetBool("accepted");
    bool expected = sdk_expected;
    if (const auto* wire = vector.Find("http_accepted")) {
      Q4T_CHECK(wire->IsBool() && !sdk_expected && !value->Has("action") &&
                value->GetString("type") == "web_search_call");
      expected = wire->boolean;
      if (expected) {
        ++http_only;
        http_shapes.insert(shape);
      }
    }
    const auto status = [&] {
      if (shell) {
        return ValidateHostedShellEnvironment(*value, &error, "environment");
      }
      const auto kind = shape == "input_item"    ? ResponsesItemShape::kInput
                        : shape == "output_item" ? ResponsesItemShape::kOutput
                                                 : ResponsesItemShape::kConversation;
      return ValidateResponsesItemShape(*value, kind, &error);
    }();
    const bool equal = status.ok() == expected;
    if (equal)
      ++passed;
    else {
      ++differences;
      std::fprintf(stderr,
                   "Item shape mismatch: %s expected=%d native=%d %s %s\n",
                   vector.GetString("name").c_str(), expected,
                   status.ok(), error.param.c_str(), status.message().c_str());
    }
    if (report)
      report << vector.GetString("name") << ' ' << equal << ' '
             << expected << ' ' << status.ok() << ' '
             << error.code << ' ' << error.param << '\n';
  }
  std::printf("Item vectors: %zu matched, %zu differed, %zu HTTP-only\n",
              passed, differences, http_only);
  const std::set<std::string> expected_shapes = {
      "input_item", "output_item", "conversation_item"};
  Q4T_CHECK(http_only == 3 && http_shapes == expected_shapes);
  auto all_shapes = expected_shapes;
  all_shapes.insert("shell_auto");
  all_shapes.insert("shell_reference");
  Q4T_CHECK(observed_shapes == all_shapes);
  Q4T_CHECK(differences == 0);
  return true;
}
