#include <atomic>
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/conversation_api.h"
#include "q4t/server/responses_execution.h"
#include "tests/server_conversation_state_test.cpp"

namespace {
std::atomic<bool> permitted = true;
std::atomic<size_t> observations = 0;
bool Headroom(uint64_t) {
  ++observations;
  return permitted;
}
}
Q4T_TEST(conversation_read_low_headroom) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto budget = OptionalMemoryBudget::Service(Headroom);
  auto items = Items({"msg_a", "msg_b", "msg_c"});
  auto dense = Parse("[]");
  dense.array.assign(175, Parse(R"({"type":"input_text","text":"x"})"));
  Set(&items.array[1], "content", std::move(dense));
  auto created = ConversationState(objects).Create(Json(), items, Access());
  Q4T_CHECK(Ok(created));
  const auto path = "/v1/conversations/" + created.value.GetString("id") + "/items";
  const uint64_t baseline = budget->Used();
  int denied = 0;
  for (const std::string suffix : {"?order=asc", "/msg_b", "?limit=1&after=msg_c",
                                   "/msg_a", "?limit=1", "?order=asc&after=msg_b"}) {
    auto get = [&] {
      return HandleConversationRequest(objects, "GET", path + suffix, "", Access());
    };
    auto full = get();
    Q4T_CHECK(Ok(full));
    const auto size = responses_detail::MeasureInputJson(full.value);
    observations = 0;
    permitted = false;
    auto reply = get();
    permitted = true;
    std::printf("GET %s wire=%zu tree=%zu status=%d code=%s observations=%zu\n",
                suffix.c_str(), size.encoded, size.capacity, reply.http_status,
                reply.code.c_str(), observations.load());
    Q4T_CHECK(size.encoded < 65536 && baseline == budget->Used());
    if (size.capacity > 65536) {
      if (reply.http_status == 503 && reply.code == "conversation_read_memory_exhausted"
          && reply.value.IsNull() && !reply.commit_unknown)
        ++denied;
    } else {
      Q4T_CHECK(Ok(reply));
    }
  }
  Q4T_CHECK(denied == 3);
  return true;
}
