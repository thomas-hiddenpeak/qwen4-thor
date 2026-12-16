// Compare stored Chat inputs to native admission without network, file lookup,
// image decoding or inference. Video frame checks include the media header.
#include "q4t/server/chat_contract.h"
#include "q4t/server/file_input.h"
#include "q4t/server/media_admission.h"

#include <chrono>
#include <iostream>
#include <string>

using namespace q4t::server;

std::string Check(const q4t::io::Json& request) {
  std::string param;
  const auto valid = ValidateChatContract(request, "qwen3.8-flash-next", true,
                                          &param, false, true, {}, false, true);
  if (!valid) return "reject " + param + " " + valid.message();
  const BinaryAccess access{
      "local", std::chrono::steady_clock::time_point::max(), {}};
  for (const auto& msg : request.GetArray("messages")->array) {
    for (const auto& part : msg.Find("content")->array) {
      if (const auto* frames = part.GetArray("video_frames")) {
        for (const auto& frame : frames->array) {
          std::string bytes;
          const char* code = "ok";
          if (!DecodeMediaUrl(
                  frame.IsString() ? frame.str : frame.GetString("url"), &bytes,
                  &code))
            return std::string("reject ") + code;
        }
      } else if (part.Has("image_url")) {
        FileInputSource source;
        const auto parsed = ParseImageInputSource(part, FileInputProfile::kChat,
                                                  "image", &source);
        if (!parsed.ok()) return "reject " + parsed.message;
        if (source.kind != FileInputSource::Kind::kInline) continue;
        FileInputBudget budget;
        FileInputContent content;
        if (!ReadLocalFileInput(nullptr, access, source, &budget, &content)
                 .ok())
          return "reject base64";
      }
    }
  }
  return "accept";
}

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson(line, &request, true)) return 2;
    std::cout << Check(request) << '\n';
  }
}
