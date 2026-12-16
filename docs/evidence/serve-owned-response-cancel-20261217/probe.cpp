// The memory observer is process-wide. Run these cases in their own process.
#include "tests/server_responses_jobs_test.cpp"

namespace {
std::atomic<bool> available{true};
bool Room(uint64_t) { return available.load(); }

ObjectReply Large(Fixture& f, ObjectStore& store, ResponsesJobs& jobs) {
  ClientLease permit;
  auto client = f.Identity();
  if (!permit.Acquire(f.clients, client, ClientLane::kData))
    throw std::runtime_error("missing permit");
  auto run = std::make_unique<ResponsesExecution>(store);
  auto request = Parse(R"({"background":true,"reasoning":{"effort":"none"}})");
  Set(&request, "input", object_detail::String(std::string(32768, 'x')));
  auto result = run->Prepare(request, Config(), Access(), std::time(nullptr),
                             true);
  if (!result.ok()) return result;
  return jobs.Submit(std::move(run), client, [&](ClientLease& target) {
    return permit.TransferTo(target);
  });
}

bool Pressure(bool direct) {
  const auto budget = OptionalMemoryBudget::Service(Room);
  Fixture f;
  ObjectStore store(f.options);
  ResponsesJobsOptions limits;
  limits.input_memory = budget;
  std::atomic<int> calls{0}, stopped{0};
  ResponsesJobs jobs(store, limits, [&](auto& job) {
    ResponsesExecution::ObserveUsage(job.run.get(), ActualUsage{73, 4, 2, 1});
    ++calls;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
    ++stopped;
  });
  ScopeExit reset([] { available = true; });
  const auto running = Large(f, store, jobs);
  Q4T_CHECK(Ok(running) && Wait([&] { return calls == 1; }));
  const auto id = running.value.GetString("id");
  auto record = ResponsesState(store).ReadRecord(id, Access());
  const auto bytes = OutputJson(record.value).size();
  Q4T_CHECK(Ok(record) && bytes > 65536 && jobs.Health().input_bytes);
  const auto baseline = budget->Used() - jobs.Health().input_reserved_bytes;
  available = false;
  auto cancel = [&](const std::string& key, StateAccess access) {
    return Exchange([&](int fd) {
      ServeResponsesState(fd, store, "POST", "/v1/responses/" + key + "/cancel",
                          "", access, &jobs);
    });
  };
  Q4T_CHECK(cancel(id, Access("beta")).starts_with("HTTP/1.1 404"));
  Q4T_CHECK(!stopped && jobs.Health().running == 1);
  Q4T_CHECK(ResponsesState(store).Retrieve(id, Access()).code ==
            "object_reply_memory_exhausted");
  if (!direct) {
    auto wire = cancel(id, Access());
    std::this_thread::sleep_for(75ms);
    std::printf("record=%zu stopped=%d retry_blocked=%d body=%s\n", bytes,
                stopped.load(), wire.contains("X-Should-Retry: false"),
                wire.c_str() + wire.find("\r\n\r\n") + 4);
    Q4T_CHECK(wire.starts_with("HTTP/1.1 503") &&
              wire.contains("response_cancel_pending") &&
              wire.contains("X-Should-Retry: false") && !wire.contains(id));
  } else {
    Q4T_CHECK(jobs.RequestCancel(Access().scope, id));
  }
  Q4T_CHECK(Wait([&] { return jobs.Health().uncertain == 1; }));
  Q4T_CHECK(stopped == 1 && calls == 1 && !jobs.Health().running &&
            !jobs.Health().input_bytes && !jobs.Health().input_reserved_bytes &&
            budget->Used() == baseline && !f.clients.Usage(0).data_active);
  available = true;
  Q4T_CHECK(Wait([&] { return !jobs.Health().owned; }));
  auto current = ResponsesState(store).Retrieve(id, Access());
  Q4T_CHECK(Ok(current));
  std::printf("direct=%d stopped=%d final=%s calls=%d\n", direct,
              stopped.load(), current.value.GetString("status").c_str(),
              calls.load());
  Q4T_CHECK(current.value.GetString("id") == id &&
            current.value.GetString("status") == "cancelled" &&
            current.value.Find("error")->IsNull() && calls == 1);
  const auto* usage = current.value.Find("usage");
  Q4T_CHECK(usage && usage->GetInt("input_tokens") == 73 &&
            usage->GetInt("output_tokens") == 4 &&
            usage->GetInt("total_tokens") == 77);
  return true;
}
}  // namespace

Q4T_TEST(owned_cancel_read_pressure) { return Pressure(false); }
Q4T_TEST(owned_cancel_write_pressure) { return Pressure(true); }
