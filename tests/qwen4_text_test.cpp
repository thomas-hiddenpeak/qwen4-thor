#include "q4t/server/chat_prompt.h"
#include "q4t/test.h"

#include <cstdlib>
#include <memory>
#include <string>
#include <vector>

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
