#include <fstream>
#include "tests/server_chat_storage_test.cpp"

namespace {
Q4T_TEST(chat_save_wire_probe) {
  const char* dir = std::getenv("Q4T_TEST_OUTPUT_DIR");
  Q4T_CHECK(dir);
  for (const auto& [status, code] :
       {std::pair{503, "chat_save_memory_exhausted"},
        std::pair{409, "object_revision_conflict"},
        std::pair{504, "object_commit_unknown"},
        std::pair{429, "object_quota_exceeded"},
        std::pair{400, "invalid_request"}}) {
    for (const bool current : {false, true}) {
      const std::string message = "save failed; completion_id=save-guard-json";
      const auto wire = CaptureErrorWire(false, [&](int fd) {
        if (current) {
          SendChatStorageError(fd, status, message, code);
        } else {
          detail::SendError(fd, status, message, {}, code, "store");
        }
      });
      const std::string name =
          std::to_string(status) + (current ? "-after" : "-before");
      std::ofstream file(std::filesystem::path(dir) / name);
      file << wire;
      file.close();
      Q4T_CHECK(file.good());
    }
  }
  return true;
}
}  // namespace
