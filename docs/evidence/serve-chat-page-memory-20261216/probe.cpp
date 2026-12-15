#include "q4t/server/auxiliary_resources.h"
#include "tests/server_chat_storage_test.cpp"

namespace {
bool permitted = true;
size_t observations = 0;
bool Headroom(uint64_t) {
  ++observations;
  return permitted;
}
}
Q4T_TEST(projected_read_pressure) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto budget = OptionalMemoryBudget::Service(Headroom);
  StoredChats chats(objects);
  auto input = Input();
  const std::string text(38 * 1024, ' ');
  auto history = Parse(
      R"([{"role":"user","content":"first"},{"role":"assistant","content":[{"type":"refusal","refusal":")" +
      text + R"("}]},{"role":"user","content":"next"}])");
  Set(&input, "messages", std::move(history));
  Q4T_CHECK(Ok(chats.Save(input, Output(), Access())));
  const auto raw = ReadRecord(objects, "chatcmpl_test");
  Q4T_CHECK(Ok(raw));
  const auto bytes = OutputJson(raw.value).size();
  const auto url = "/v1/chat/completions/chatcmpl_test/messages";
  const auto normal = HandleStoredChatRequest(objects, "GET", url, "", Access());
  Q4T_CHECK(Ok(normal));
  const auto body = OutputJson(normal.value);
  Q4T_CHECK(bytes < 64 * 1024 && body.size() > 64 * 1024);
  const auto before = budget->Used();
  observations = 0;
  permitted = false;
  const auto reply = HandleStoredChatRequest(objects, "GET", url, "", Access());
  std::printf("stored=%zu public=%zu status=%d code=%s observations=%zu reserved=%lu now=%lu\n",
              bytes, body.size(), reply.http_status, reply.code.c_str(), observations,
              before, budget->Used());
  permitted = true;
  Q4T_CHECK(reply.http_status == 503 && reply.code == "chat_page_memory_exhausted");
  Q4T_CHECK(before == budget->Used());
  return true;
}
