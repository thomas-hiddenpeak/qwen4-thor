// Run only in an isolated process since this binds the shared service ledger.
#include "tests/server_chat_storage_test.cpp"
namespace {
Q4T_TEST(stored_save_probe) {
  static bool allowed = true;
  auto budget = OptionalMemoryBudget::Service([](uint64_t) { return allowed; });
  Fixture fixture;
  ObjectStore objects(fixture.options);
  StoredChats chats(objects);
  Q4T_CHECK(chats.Retrieve("warmup", Access()).http_status == 404);
  auto baseline = budget->Used();
  auto input = Input();
  auto parts = Parse("[]");
  parts.array.assign(250, Parse(R"({"type":"text","text":"x "})"));
  auto messages = *input.GetArray("messages");
  Set(&messages.array.front(), "content", parts);
  Set(&input, "messages", messages);
  auto wire = OutputJson(Output());
  allowed = false;
  const auto result = FinalizeStoredChat(&objects, input, wire, Access());
  const auto small = chats.Save(Input(), Output("small"), Access());
  allowed = true;
  auto record = ReadRecord(objects, "chatcmpl_test");
  std::printf("save=%d code=%s stored=%d small=%d before=%lu after=%lu input=%zu\n",
              result.http_status, result.code.c_str(), record.http_status,
              small.http_status, baseline, budget->Used(), OutputJson(input).size());
  Q4T_CHECK(small.ok() && budget->Used() == baseline);
  return true;
}
}  // namespace
