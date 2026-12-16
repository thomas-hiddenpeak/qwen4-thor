// Run in a separate process. The service memory observer is bound once.
#include <atomic>

#include "q4t/server/responses_jobs.h"
#include "tests/server_responses_api_test.cpp"

namespace {
std::atomic<bool> headroom = true;
std::atomic<int> inquiries = 0;

bool Permit(uint64_t) {
  ++inquiries;
  return headroom;
}

Json Dense() {
  auto request = Parse(R"({"input":"What is 17 plus 25? Reply with just the number.",
    "tools":[{"type":"function","name":"lookup","parameters":{"type":"object",
    "properties":{"label":{"type":"string","enum":[]}}}}],
    "tool_choice":"none","store":true,"background":true,
    "reasoning":{"effort":"none"}})");
  using responses_detail::Field;
  auto& tools = Field(request, "tools");
  auto& params = Field(tools.array[0], "parameters");
  auto& labels = Field(Field(params, "properties"), "label");
  auto& options = Field(labels, "enum");
  for (int i = 0; i < 620; ++i)
    options.array.push_back(responses_detail::String("v" + std::to_string(i)));
  return request;
}

std::string CancelHttp(ObjectStore& store, ResponsesJobs& jobs,
                       const std::string& id, bool available,
                       StateAccess access = Access()) {
  int fd[2];
  if (socketpair(AF_UNIX, SOCK_STREAM, 0, fd) != 0)
    throw std::runtime_error("cancel socket");
  inquiries = 0;
  headroom = available;
  {
    detail::HttpResponseContext http(fd[0]);
    ServeResponsesState(fd[0], store, "POST", "/v1/responses/" + id + "/cancel",
                        "", access, &jobs);
  }
  headroom = true;
  shutdown(fd[0], SHUT_WR);
  const auto wire = Receive(fd[1]);
  close(fd[0]);
  close(fd[1]);
  std::printf("cancel headroom=%d status=%.3s bytes=%zu inquiries=%d\n",
              available, wire.c_str() + 9, wire.size(), inquiries.load());
  return wire;
}
}  // namespace

Q4T_TEST(cancel_reply_memory) {
  const auto budget = OptionalMemoryBudget::Service(Permit);
  Fixture fixture;
  ObjectStore store(fixture.options);
  ResponsesJobs jobs(store, {}, [](ResponsesJobs::Job&) {});
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  auto request = Dense();
  std::ofstream(fs::path(std::getenv("Q4T_TEST_OUTPUT_DIR")) / "request.json")
      << OutputJson(request);
  for (bool complete : {true, false}) {
    ResponsesExecution run(store);
    Q4T_CHECK(Ok(run.Prepare(request, config, Access(), 42, true)));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
    Q4T_CHECK(complete ? Finish(&run, &wire) : Ok(run.Cancel()));
    auto state = ResponsesState(store).ReadRecord(run.Id(), Access());
    Q4T_CHECK(Ok(state));
    const auto bytes = OutputJson(state.value).size();
    auto cost = responses_detail::MeasureInputJson(*state.value.Find("response"));
    std::printf("record=%zu encoded=%zu tree=%zu\n", bytes, cost.encoded,
                cost.capacity);
    Q4T_CHECK(bytes < 64000 && cost.capacity > 65536 && cost.encoded < 65536);
    const auto held = budget->Used();
    auto ordinary = CancelHttp(store, jobs, run.Id(), true);
    Q4T_CHECK(ordinary.starts_with("HTTP/1.1 200") && budget->Used() == held);
    const auto denied = CancelHttp(store, jobs, run.Id(), false);
    Q4T_CHECK(denied.starts_with("HTTP/1.1 503") && inquiries == 1 &&
              denied.contains("response_read_memory_exhausted") &&
              denied.contains("X-Should-Retry: false") &&
              !denied.contains("lookup") && !denied.contains(run.Id()) &&
              budget->Used() == held);
    auto other = Access();
    other.scope = "client:other";
    Q4T_CHECK(CancelHttp(store, jobs, run.Id(), false, other)
                  .starts_with("HTTP/1.1 404") && inquiries == 0);
    auto result = CancelHttp(store, jobs, run.Id(), true);
    Q4T_CHECK(inquiries == 1 && budget->Used() == held);
    auto body = [](const std::string& packet) {
      return packet.substr(packet.find("\r\n\r\n") + 4);
    };
    Q4T_CHECK(body(ordinary) == body(result));
    auto terminal = Parse(body(result));
    Q4T_CHECK(terminal.GetString("id") == run.Id());
    Q4T_CHECK(terminal.GetString("status") ==
              (complete ? "completed" : "cancelled"));
  }
  for (bool background : {true, false}) {
    auto small = Parse(background ? R"({"input":"ok","background":true})"
                                  : R"({"input":"ok","store":true})");
    ResponsesExecution run(store);
    Q4T_CHECK(Ok(run.Prepare(small, config, Access(), 42, background)));
    std::string out;
    Q4T_CHECK(Ok(run.Begin(&out)));
    if (background) Q4T_CHECK(Ok(run.StartRunning(&out)));
    Q4T_CHECK(Finish(&run, &out));
    const auto held = budget->Used();
    const auto wire = CancelHttp(store, jobs, run.Id(), false);
    Q4T_CHECK(inquiries == 0 && budget->Used() == held);
    Q4T_CHECK(wire.starts_with(background ? "HTTP/1.1 200" : "HTTP/1.1 400"));
  }
  return true;
}
