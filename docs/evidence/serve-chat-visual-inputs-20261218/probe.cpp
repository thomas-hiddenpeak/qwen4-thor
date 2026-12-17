// CPU-only Chat source and breakpoint admission. No URL or file-ID reads.
#include <chrono>
#include <iostream>
#include <string>
#include <vector>

#include "q4t/server/chat_contract.h"
#include "q4t/server/file_input.h"
#include "q4t/server/media_admission.h"
#include "q4t/server/prompt_cache_policy.h"
#include "q4t/server/request_json.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;

std::string Check(const Json& request) {
  std::string error;
  auto valid = ValidateChatContract(request, "qwen3.8-flash-next", true, &error,
                                    false, true, {}, false, true);
  if (!valid) return "contract " + error;
  const auto* messages = request.GetArray("messages");
  if (!messages || messages->array.size() != 1) return "fixture";
  std::vector<PromptCacheInputBoundary> boundaries;
  if (!CollectChatCacheBoundaries(*messages, &boundaries, &error))
    return "marker " + error;
  const auto* parts = messages->array.front().GetArray("content");
  if (!parts || parts->array.size() != 1) return "fixture";
  const auto& part = parts->array.front();
  if (part.Has("image_url")) {
    FileInputSource source;
    auto parsed = ParseImageInputSource(part, FileInputProfile::kChat, "part",
                                        &source);
    if (!parsed.ok()) return "image";
    if (source.kind == FileInputSource::Kind::kInline) {
      const BinaryAccess access{"local",
                                std::chrono::steady_clock::time_point::max(),
                                {}};
      FileInputContent content;
      FileInputBudget budget;
      if (!ReadLocalFileInput(nullptr, access, source, &budget, &content).ok() ||
          content.bytes.empty())
        return "base64";
    }
  }
  if (const auto* frames = part.GetArray("video_frames")) {
    for (const auto& frame : frames->array) {
      auto url = frame.IsString() ? frame.str : frame.GetString("url");
      std::string bytes;
      const char* code = nullptr;
      if (!DecodeMediaUrl(url, &bytes, &code)) return std::string("frame ") + code;
    }
  }
  return "ok";
}
}  // namespace

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    Json request;
    if (!q4t::io::ParseJson(line, &request, true, kApplicationJsonLimits))
      return 1;
    std::cout << Check(request) << '\n';
  }
}
