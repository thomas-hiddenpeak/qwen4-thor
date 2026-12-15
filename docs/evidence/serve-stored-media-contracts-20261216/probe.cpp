// Replay stored user messages only up to native field and base64 admission.
// No remote objects, file preparation, media decoding or inference.
#include "q4t/server/chat_audio_inputs.h"
#include "q4t/server/chat_contract.h"
#include "q4t/server/file_input.h"
#include "q4t/server/prompt_cache_policy.h"

#include <chrono>
#include <iostream>

using namespace q4t::server;

int main() {
  const BinaryAccess access{"local", std::chrono::steady_clock::time_point::max(), {}};
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json req;
    if (!q4t::io::ParseJson(line, &req, true)) return 2;
    const auto& messages = *req.GetArray("messages");
    std::vector<PromptCacheInputBoundary> boundaries;
    std::string param;
    auto valid = ValidateChatContract(req, "qwen3.8-flash-next", true, &param,
                                      false, true, {}, false, true);
    if (valid) valid = CollectChatCacheBoundaries(messages, &boundaries, &param);
    if (!valid) {
      std::cout << "reject " << param << " " << valid.message() << '\n';
      continue;
    }
    bool ok = true;
    for (const auto& msg : messages.array) {
      for (const auto& part : msg.Find("content")->array) {
        auto type = part.GetString("type");
        if (type != "input_audio" && type != "file") continue;
        FileInputSource source;
        auto parsed = type == "input_audio"
            ? ParseChatAudioSource(part, "user", "audio", &source)
            : ParseFileInputSource(part, FileInputProfile::kChat, "file", &source);
        if (!parsed.ok()) return 3;
        if (source.kind == FileInputSource::Kind::kInline) {
          FileInputBudget budget;
          FileInputContent content;
          if (!ReadLocalFileInput(nullptr, access, source, &budget, &content).ok())
            ok = false;
        }
      }
    }
    std::cout << (ok ? "accept" : "reject base64") << '\n';
  }
}
