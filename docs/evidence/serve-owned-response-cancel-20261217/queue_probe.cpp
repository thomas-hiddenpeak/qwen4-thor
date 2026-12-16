// Separate process to avoid leaving a bound observer in the standard suite.
#include "probe.cpp"

Q4T_TEST(queue_cancel_under_pressure) {
  const auto budget = OptionalMemoryBudget::Service(Room);
  Fixture f;
  ObjectStore store(f.options);
  ResponsesJobsOptions limits;
  limits.input_memory = budget;
  std::atomic<int> calls{0};
  ResponsesJobs jobs(store, limits, [&](auto& job) {
    ++calls;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  ScopeExit reset([] { available = true; });
  auto blocker = f.Submit(jobs, store, "beta");
  Q4T_CHECK(Ok(blocker) && Wait([&] { return calls == 1; }));
  const auto baseline = budget->Used();
  auto queued = Large(f, store, jobs);
  Q4T_CHECK(Ok(queued) && jobs.Health().queued == 1);
  const auto id = queued.value.GetString("id");
  Q4T_CHECK(budget->Used() > baseline);
  available = false;
  Q4T_CHECK(jobs.Cancel(id, Access("beta")).http_status == 404);
  auto cancel = jobs.Cancel(id, Access());
  Q4T_CHECK(cancel.code == "response_cancel_pending" &&
            cancel.value.GetBool("suppress_automatic_retry"));
  auto health = jobs.Health();
  Q4T_CHECK(!health.queued && health.running == 1 && health.uncertain == 1 &&
            budget->Used() == baseline && !f.clients.Usage(0).data_active &&
            f.clients.Usage(1).data_active == 1 && calls == 1);
  available = true;
  Q4T_CHECK(Ok(jobs.Cancel(blocker.value.GetString("id"), Access("beta"))));
  Q4T_CHECK(Wait([&] { return !jobs.Health().owned; }));
  auto result = ResponsesState(store).Retrieve(id, Access());
  Q4T_CHECK(Ok(result) && result.value.GetString("status") == "cancelled" &&
            !jobs.Health().input_reserved_bytes && calls == 1);
  const auto* usage = result.value.Find("usage");
  Q4T_CHECK(usage && usage->GetInt("total_tokens", -1) == 0);
  return true;
}
