// Run in a fresh process. The registered observer lives for that process.
#include "q4t/server/auxiliary_resources.h"
#include "server_batch_results_test.cpp"

namespace {
uint64_t extra_limit;
bool HasRoom(uint64_t bytes) {
  return bytes <= OptionalMemoryBudget::kMargin + extra_limit;
}
}  // namespace

Q4T_TEST(batch_rehydration_memory_pressure_does_not_corrupt_storage) {
  Fixture fixture;
  ObjectStore objects(fixture.OpenOptions());
  auto ready = Ready(objects, 1, 120000);
  Q4T_CHECK(Ok(Files(objects).Erase(Access(), ready.file)));
  auto budget = OptionalMemoryBudget::Service(HasRoom);
  BatchState batches(objects);
  BatchInputRow row;
  row.custom_id = "unchanged";
  for (uint64_t room : {0U, 1U << 20}) {
    extra_limit = room;
    const auto result = batches.ReadInputRow(Access(), ready.id, 0, &row);
    std::printf("headroom=%lu status=%d code=%s held=%lu\n", room,
                result.http_status, result.code.c_str(), budget->Used());
    Q4T_CHECK(result.http_status == 503 &&
              result.code == "batch_input_memory_exhausted" &&
              row.custom_id == "unchanged" && !budget->Used());
  }
  extra_limit = 4U << 20;
  Q4T_CHECK(Ok(batches.ReadInputRow(Access(), ready.id, 0, &row)));
  Q4T_CHECK(row.custom_id == ready.rows.at(0).custom_id &&
            OutputJson(row.body) == OutputJson(ready.rows.at(0).body));
  std::printf("restored=%lu held=%lu\n", row.wire_bytes, budget->Used());
  Q4T_CHECK(budget->Used() > (1U << 20));
  row = {};
  Q4T_CHECK(budget->Used() == 0);
  auto checkpoint = batches.Row(Access(), ready.id, 0);
  Q4T_CHECK(Ok(checkpoint) && checkpoint.value.GetString("status") == "pending");
  return true;
}
