#include <atomic>
#include "q4t/server/auxiliary_resources.h"
#include "tests/server_responses_api_test.cpp"
namespace {
std::atomic<bool> permitted = true;
std::atomic<size_t> observations = 0;
bool Headroom(uint64_t) {
  ++observations;
  return permitted;
}
Json Dense() {
  auto in = Parse(R"({"input":[{"role":"user","content":"Please calculate."},
    {"role":"user","content":[]}],"tools":[{"type":"function","name":"lookup",
    "parameters":{"type":"object","properties":{"label":{"type":"string",
    "enum":[]}}}}],"tool_choice":"none","store":true,"stream":true,
    "reasoning":{"effort":"none"},"stream_options":{"include_obfuscation":false}})");
  using responses_detail::Field;
  auto& options = Field(Field(Field(Field(Field(in, "tools").array[0],
      "parameters"), "properties"), "label"), "enum");
  for (int i=0;i<540;i++)
    options.array.push_back(responses_detail::String("v"+std::to_string(i)));
  auto& parts=Field(Field(in,"input").array[1],"content");
  for(int i=0;i<175;i++)
    parts.array.push_back(Parse(R"({"type":"input_text","text":" "})"));
  parts.array.push_back(Parse(R"({"type":"input_text","text":"What is 17 + 25? Reply with just the number."})"));
  return in;
}
}
Q4T_TEST(projected_read_pressure) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  const auto budget = OptionalMemoryBudget::Service(Headroom);
  ResponsesExecution run(store);
  ChatPlanConfig config;
  config.model="cpu";
  config.structured=true;
  auto request=Dense();
  std::string wire;
  Q4T_CHECK(Ok(run.Prepare(request,config,Access(),42)));
  Q4T_CHECK(Ok(run.Begin(&wire)) && Finish(&run,&wire));
  const auto path="/v1/responses/"+run.Id();
  auto state=ResponsesState(store).ReadRecord(run.Id(),Access());
  Q4T_CHECK(Ok(state));
  const auto bytes=OutputJson(state.value).size();
  std::printf("record=%zu live=%zu\n",bytes,wire.size());
  Q4T_CHECK(bytes<64000);
  std::ofstream(std::filesystem::path(std::getenv("Q4T_TEST_OUTPUT_DIR")) / "request.json") << OutputJson(request);
  const auto before=budget->Used();
  int rejected=0;
  for (std::string suffix : {"","?stream=true&include_obfuscation=false","/input_items","/input_items?order=asc&limit=1"}) {
    ResponsesReplay replay;
    auto ordinary=Read(store,"GET",path+suffix,&replay);
    Q4T_CHECK(Ok(ordinary));
    auto cost=responses_detail::MeasureInputJson(ordinary.value);
    observations=0;
    permitted=false;
    auto denied=Read(store,"GET",path+suffix,&replay);
    permitted=true;
    std::printf("GET %s encoded=%zu tree=%zu status=%d code=%s queries=%zu bytes=%zu\n",
                suffix.c_str(),cost.encoded,cost.capacity,denied.http_status,denied.code.c_str(),observations.load(),replay.wire.size());
    if (denied.code=="response_read_memory_exhausted" && denied.http_status==503 && replay.wire.empty()) ++rejected;
    Q4T_CHECK(before==budget->Used());
    if(suffix.ends_with("limit=1")) Q4T_CHECK(Ok(denied));
  }
  Q4T_CHECK(rejected==3);
  return true;
}
