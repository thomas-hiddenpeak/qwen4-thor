// L1 oracle for source admission only. Never fetch URLs, open IDs or decode media.
#include <chrono>
#include <cstdint>
#include <iostream>
#include <string>

#include "q4t/server/file_input.h"
#include "q4t/server/request_json.h"
#include "src/server/object_protocol.h"

int main() {
  using namespace q4t::server;
  using namespace object_detail;
  const BinaryAccess access{"test", std::chrono::steady_clock::time_point::max(), {}};
  constexpr auto profile = FileInputProfile::kChat;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json envelope;
    if (!q4t::io::ParseJson(line, &envelope, true, kApplicationJsonLimits))
      return 1;
    FileInputBudget budget;
    budget.max_bytes = envelope.Find("limit")->AsInt();
    const auto& messages = envelope.Find("messages")->array;
    int status = 200;
    size_t row = 0, index = 0;
    for (size_t i = 0; status == 200 && i < messages.size(); ++i) {
      const auto& parts = messages[i].Find("content")->array;
      for (size_t j = 0; j < parts.size(); ++j) {
        const auto& part = parts[j];
        const auto type = part.GetString("type");
        if (type != "file" && type != "image_url") continue;
        FileInputSource source;
        auto reply = type == "file"
                         ? ParseFileInputSource(part, profile, "part", &source)
                         : ParseImageInputSource(part, profile, "part", &source);
        if (!reply.ok()) return 2;
        if (source.kind != FileInputSource::Kind::kInline) continue;
        FileInputContent content;
        reply = ReadLocalFileInput(nullptr, access, source, &budget, &content);
        if (!reply.ok()) {
          if (reply.code != "file_input_capacity_exceeded" ||
              !content.bytes.empty())
            return 3;
          status = reply.http_status;
          row = i;
          index = j;
          break;
        }
      }
    }
    std::cout << status << " " << budget.used_bytes << " " << row << " "
              << index << std::endl;
  }
}
