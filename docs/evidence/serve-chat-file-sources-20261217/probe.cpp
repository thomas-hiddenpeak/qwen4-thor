// CPU-only source checks. Never open a file, acquire a URL or start a decoder.
#include <chrono>
#include <iostream>
#include <string>

#include "q4t/server/chat_contract.h"
#include "q4t/server/file_expansion.h"
#include "q4t/server/request_json.h"
#include "src/server/object_protocol.h"

int main() {
  using namespace q4t::server;
  using namespace object_detail;
  const BinaryAccess access{"local",
                            std::chrono::steady_clock::time_point::max(), {}};
  constexpr auto profile = FileInputProfile::kChat;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json request;
    if (!q4t::io::ParseJson(line, &request, true, kApplicationJsonLimits))
      return 1;
    std::string param;
    auto valid = ValidateChatContract(request, "qwen3.8-flash-next", true,
                                      &param, false, true, {}, false, true);
    if (!valid) {
      std::cout << "400 " << param << " " << valid.message() << '\n';
      continue;
    }
    auto& items = Field(request, "messages");
    size_t index = 0;
    for (auto& item : items.array)
      Set(&item, "id", String("chatinput_" + std::to_string(index++)));
    // Verify the real scan stops before acquisition. Deliberately provide
    // no frozen bindings. A missing snapshot proves only that scanning
    // finished, never that the File exists or the PDF renders.
    if (HasFileInputs(items)) {
      FileExpansion check(nullptr, {});
      const auto receipt = check.Prepare(items, profile, Array(), access, true);
      if (receipt.http_status == 413) {
        std::cout << "413 " << receipt.code << '\n';
        continue;
      }
      if (receipt.code != "file_expansion_invalid" ||
          receipt.message != "Queued file input is missing its immutable snapshot") {
        std::cerr << receipt.code << ' ' << receipt.message;
        return 2;
      }
    }
    FileInputBudget budget;
    size_t stored = 0;
    ObjectReply status;
    for (const auto& item : items.array) {
      const auto* parts = item.GetArray("content");
      if (!parts) continue;
      for (const auto& part : parts->array) {
        if (part.GetString("type") != "file") continue;
        FileInputSource source;
        status = ParseFileInputSource(part, profile, "file", &source);
        if (!status.ok()) break;
        if (source.kind == FileInputSource::Kind::kStored) {
          ++stored;
          continue;
        }
        if (source.kind != FileInputSource::Kind::kInline || !source.pdf_only)
          return 3;
        FileSourceReceipt data;
        status = ResolveFileInput(nullptr, access, source, {}, &budget, &data);
        if (!status.ok()) break;
        if (data.content.bytes.empty()) {
          status = Error(400, "invalid_file_document", "Empty PDF");
          break;
        }
      }
      if (!status.ok()) break;
    }
    if (!status.ok()) {
      std::cout << status.http_status << ' ' << status.code << '\n';
    } else {
      std::cout << "source " << stored << ' ' << budget.used_files << ' '
                << budget.used_bytes << '\n';
    }
  }
  return std::cin.eof() ? 0 : 1;
}
