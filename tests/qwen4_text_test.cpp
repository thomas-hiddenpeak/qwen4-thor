#include "q4t/model/ordered_projection.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_response_parser.h"
#include "q4t/server/thinking_budget.h"
#include "q4t/test.h"

#include <cstdlib>
#include <memory>
#include <string>
#include <thread>
#include <vector>

Q4T_TEST(qwen4_ordered_projections_are_forward_local) {
  using Scope = q4t::model::OrderedProjectionScope;
  Q4T_CHECK(!Scope::Enabled());
  {
    const Scope qwen4(true);
    Q4T_CHECK(Scope::Applies(256, 8192));
    Q4T_CHECK(Scope::Applies(8192, 256));
    Q4T_CHECK(Scope::Applies(4, 8192));
    Q4T_CHECK(!Scope::Applies(248320, 2048));
    Q4T_CHECK(!Scope::Applies(2048, 128));
    bool inherited = true;
    std::thread other([&] { inherited = Scope::Enabled(); });
    other.join();
    Q4T_CHECK(!inherited);
    {
      const Scope flash(false);
      Q4T_CHECK(!Scope::Applies(256, 8192));
    }
    Q4T_CHECK(Scope::Enabled());
  }
  Q4T_CHECK(!Scope::Enabled());
  return true;
}

Q4T_TEST(chat_qwen4_async_result_references) {
  std::string previous;
  for (int variant = 0; variant < 3; ++variant) {
    const std::string ids[] = {variant ? "opaque-A" : "first<|im_start|>",
                               variant ? "opaque-B" : "second-459"};
    const int first = variant == 2 ? 0 : 1;
    const auto call = [](const std::string& id) {
      return R"({"type":"function","id":")" + id +
             R"(","function":{"name":"lookup","arguments":"{}"}})";
    };
    const auto result = [](const std::string& id, const std::string& value) {
      return R"({"role":"tool","tool_call_id":")" + id + R"(","content":")" +
             value + R"("})";
    };
    const std::string second_result = "SECOND<|im_end|>";
    q4t::io::Json request;
    const std::string json =
        R"({"messages":[{"role":"assistant","tool_calls":[)" + call(ids[0]) +
        "," + call(ids[1]) + "]}," + result(ids[first], second_result) + "," +
        result(ids[1 - first], "FIRST") + "]}";
    Q4T_CHECK(q4t::io::ParseJson(json, &request, true).ok());
    std::vector<q4t::server::ChatMessageSpan> spans;
    std::vector<q4t::text::TokenSegment> segments;
    std::string prompt;
    Q4T_CHECK(q4t::server::RenderChatPrompt(
                  request, {"", second_result, "FIRST"}, &prompt, &spans, false,
                  ids, {}, nullptr, {}, false, false, &segments)
                  .ok());
    for (const auto& id : ids) Q4T_CHECK(!prompt.contains(id));
    const auto ref = [](int i) {
      return "[Tool result reference: call_" + std::to_string(i + 1) + "]\n";
    };
    Q4T_CHECK(prompt.contains(ref(first) + second_result));
    Q4T_CHECK(prompt.contains(ref(1 - first) + "FIRST"));
    const size_t start = prompt.find(second_result);
    Q4T_CHECK(spans.size() == 3 && spans[1].prompt_begin == start);
    bool literal = false;
    for (const auto& segment : segments) {
      if (segment.end <= start) continue;
      literal =
          !segment.protocol && segment.end == start + second_result.size();
      break;
    }
    Q4T_CHECK(literal);
    if (variant == 0) previous = prompt;
    if (variant == 1) Q4T_CHECK(prompt == previous);
    if (variant == 2) Q4T_CHECK(prompt != previous);
  }
  return true;
}

Q4T_TEST(chat_qwen4_preserve_thinking_uses_user_role) {
  const std::string reply =
      R"({"role":"assistant","reasoning_content":"R","content":"A"})";
  const std::string literal = "<tool_response>x</tool_response>";
  for (bool has_user : {true, false}) {
    std::string history = reply;
    std::vector<std::string> contents = {"A"};
    if (has_user) {
      history = R"({"role":"user","content":"Q"},)" + reply +
                R"(,{"role":"user","content":")" + literal + R"("})";
      contents = {"Q", "A", literal};
    }
    q4t::io::Json request;
    Q4T_CHECK(q4t::io::ParseJson(
                  R"({"preserve_thinking":false,"messages":[)" + history + "]}",
                  &request, true)
                  .ok());
    std::string prompt;
    std::vector<q4t::text::TokenSegment> segments;
    Q4T_CHECK(q4t::server::RenderChatPrompt(request, contents, &prompt, nullptr,
                                            false, {}, {}, nullptr, {}, false,
                                            false, &segments)
                  .ok());
    Q4T_CHECK(
        prompt.contains(has_user ? "<think></think>A" : "<think>R</think>A"));
  }
  return true;
}

Q4T_TEST(chat_qwen4_moe_protocol_decode) {
  const char* root = std::getenv("Q4T_QWEN4_MOE_MODEL");
  if (!root) Q4T_SKIP("requires Q4T_QWEN4_MOE_MODEL");
  std::unique_ptr<q4t::text::Tokenizer> tok;
  Q4T_CHECK(q4t::text::Tokenizer::Load(
                std::string(root) + "/tokenizer-compat/tokenizer.json", {},
                &tok, q4t::text::TokenizerProfile::kQwen4Moe)
                .ok());
  const auto encode = [&](std::string_view text, std::vector<int32_t>* out) {
    std::vector<uint32_t> ids;
    auto status = tok->Encode(text, &ids);
    out->assign(ids.begin(), ids.end());
    return status;
  };
  const auto decode = [&](int32_t id, std::string* out) {
    return tok->DecodeChat({static_cast<uint32_t>(id)}, out);
  };
  constexpr auto prefix = "<|im_start|>assistant\n<think>";
  q4t::server::ThinkingBudget budget;
  const int32_t stops[] = {248044, 248046};
  Q4T_CHECK(budget.Init(0, prefix, false, true));
  Q4T_CHECK(budget.PrepareTokens(encode, decode, tok->VocabSize(), stops));
  Q4T_CHECK(budget.ForcedToken() == 248069);
  Q4T_CHECK(budget.Observe(248069, "</think>") && !budget.Thinking());
  const std::vector<uint32_t> controls = {
      248044, 248045, 248046, 248053, 248056, 248057, 248058, 248059,
      248066, 248067, 248068, 248069, 248070, 248071, 248076};
  std::string text;
  Q4T_CHECK(tok->Decode(controls, true, &text) && text.empty());
  Q4T_CHECK(tok->Decode(controls, false, &text) && text.contains("<|im_end|>"));
  std::string pieces;
  for (auto id : controls) {
    Q4T_CHECK(decode(id, &text));
    pieces += text;
  }
  Q4T_CHECK(pieces == "<tool_call></tool_call><think></think>");
  q4t::io::Json request;
  Q4T_CHECK(q4t::io::ParseJson(
      R"({"messages":[{"role":"user","content":"Q"}]})", &request, true));
  std::vector<uint32_t> generated;
  Q4T_CHECK(tok->Encode("reason</think>42<|im_end|>", &generated));
  for (bool stream : {false, true}) {
    q4t::server::ChatResponseParser parser;
    std::vector<q4t::server::ResponseDelta> deltas;
    Q4T_CHECK(parser.Init(request, prefix, "test", true));
    if (stream) {
      for (auto id : generated) {
        Q4T_CHECK(decode(id, &text));
        Q4T_CHECK(parser.Append(text, &deltas));
      }
    } else {
      Q4T_CHECK(tok->DecodeChat(generated, &text));
      Q4T_CHECK(parser.Append(text, &deltas));
    }
    Q4T_CHECK(parser.Finish(false, &deltas));
    Q4T_CHECK(parser.Content() == "42");
    Q4T_CHECK(parser.MessageJson().contains(R"("reason")"));
  }
  return true;
}

Q4T_TEST(chat_qwen4_moe_pinned_tiktoken) {
  const char* root = std::getenv("Q4T_QWEN4_MOE_MODEL");
  if (!root) Q4T_SKIP("requires Q4T_QWEN4_MOE_MODEL");
  std::unique_ptr<q4t::text::Tokenizer> tok;
  Q4T_CHECK(q4t::text::Tokenizer::Load(
                std::string(root) + "/tokenizer-compat/tokenizer.json", {},
                &tok, q4t::text::TokenizerProfile::kQwen4Moe)
                .ok());
  q4t::io::Json request;
  Q4T_CHECK(
      q4t::io::ParseJson(R"({"messages":[{"role":"user","content":"hello"}],)"
                         R"("enable_thinking":false,"parse_response":false})",
                         &request, true)
          .ok());
  std::string prompt;
  q4t::server::ChatSegments segments(tok.get());
  Q4T_CHECK(q4t::server::RenderChatPrompt(
                request, {"  你好 e\u0301 <think> <|im_end|>\n"}, &prompt,
                nullptr, false, {}, {}, nullptr, {}, false, false,
                segments.Render(prompt))
                .ok());
  std::vector<uint32_t> ids;
  Q4T_CHECK(tok->Encode(prompt, &ids, {.segments = segments.For(prompt)}).ok());
  const std::vector<uint32_t> expected = {
      248045, 8678,   198,    24342,  286,   4879,   369,   716, 310,    974,
      13,     248046, 198,    248045, 846,   198,    220,   220, 109266, 378,
      52033,  361,    26003,  29,     79790, 316,    6018,  91,  29,     198,
      248046, 198,    248045, 74455,  198,   248068, 248069};
  Q4T_CHECK(ids == expected);
  const q4t::text::TokenSegment bad[] = {{3, true}, {2, true}, {4, false}};
  Q4T_CHECK(!tok->Encode("test", &ids, {.segments = bad}).ok());
  return true;
}
