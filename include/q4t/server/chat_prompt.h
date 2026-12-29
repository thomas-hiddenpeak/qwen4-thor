#pragma once

#include <string>
#include <vector>

#include "q4t/io/json.h"
#include "q4t/server/output_constraints.h"
#include "q4t/server/chat_template.h"
#include "q4t/status.h"
#include "q4t/vision/processor.h"

namespace q4t::server {

// Transport-decoded media, in template order. No model or CUDA ownership.
struct VisionItem {
  enum Kind { kImage, kVideo };
  Kind kind = kImage;
  std::vector<std::string> frames;
  size_t message_index = 0;
  size_t part_index = 0;
  vision::ImageDetail detail = vision::ImageDetail::kAuto;
};

struct ChatPromptLayout {
  std::vector<ChatMessageSpan> messages;
  // Per-message source-byte ends of the rendered content parts, including
  // visual placeholders. A string content has one entry.
  std::vector<std::vector<size_t>> part_ends;
};

// Bind only the rendered prompt, never prediction.content or a second string
// that happens to have the same length, to the trusted control boundaries.
class ChatSegments {
 public:
  explicit ChatSegments(bool enabled) : enabled_(enabled) {}
  explicit ChatSegments(const text::Tokenizer* tokenizer)
      : enabled_(tokenizer &&
                 tokenizer->profile() == text::TokenizerProfile::kQwen4Moe) {}
  std::vector<text::TokenSegment>* Render(const std::string& target) {
    target_ = &target;
    segments_.clear();
    return enabled_ ? &segments_ : nullptr;
  }
  std::span<const text::TokenSegment> For(std::string_view input) const {
    if (target_ && input.data() == target_->data() &&
        input.size() == target_->size())
      return segments_;
    return {};
  }

 private:
  bool enabled_;
  const std::string* target_ = nullptr;
  std::vector<text::TokenSegment> segments_;
};

// Shared by generation and preflight after ValidateChatContract. The same
// constraint adapter and renderer determine the actual generation prefix.
Status PrepareChatPrompt(
    const io::Json& request, const OutputConstraints& constraints,
    std::string* prompt, std::vector<VisionItem>* items,
    std::string* error_param, std::string* error_code = nullptr,
    ChatPromptLayout* layout = nullptr, bool allow_empty = false,
    std::span<const std::string> async_call_ids = {},
    bool responses_tool_media = false, const io::Json* header_tools = nullptr,
    std::span<const ChatToolCallFormat> call_formats = {},
    bool prepared_source_data = false, bool compress_images = false,
    std::vector<text::TokenSegment>* segments = nullptr);

}  // namespace q4t::server
