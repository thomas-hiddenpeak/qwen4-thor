// Run each replacement scenario with an isolated worker and store.
#include <sys/prctl.h>
#include "tests/server_responses_jobs_test.cpp"

namespace {
std::atomic<bool> available{true};
bool Room(uint64_t) { return available.load(); }

ObjectReply Large(Fixture& f, ObjectStore& store, ResponsesJobs& jobs,
                  size_t bytes) {
  auto client = f.Identity();
  ClientLease permit;
  if (!permit.Acquire(f.clients, client, ClientLane::kData))
    throw std::runtime_error("missing permit");
  auto run = std::make_unique<ResponsesExecution>(store);
  auto request = Parse(R"({"background":true,"stream":true,
                       "reasoning":{"effort":"none"}})");
  Set(&request, "input", object_detail::String(std::string(bytes, 'x')));
  auto result = run->Prepare(request, Config(), Access(), std::time(nullptr),
                             true);
  if (!result.ok()) return result;
  return jobs.Submit(std::move(run), client, [&](ClientLease& target) {
    return permit.TransferTo(target);
  });
}

bool ExitUnderPressure(Fixture& f, const std::string& file, size_t bytes) {
  const auto budget = OptionalMemoryBudget::Service(Room);
  ObjectStore store(f.options);
  ResponsesJobsOptions limits;
  limits.input_memory = budget;
  std::atomic<int> calls{0};
  ResponsesJobs jobs(store, limits, [&](auto& job) {
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kContent;
    delta.text = "committed text";
    std::string out;
    if (!job.run->Append(delta, "null", &out) || !job.run->Checkpoint().ok())
      throw std::runtime_error("missing checkpoint");
    ResponsesExecution::ObserveUsage(job.run.get(), ActualUsage{73, 4, 2, 1});
    ++calls;
    while (!job.control->Cancelled()) std::this_thread::sleep_for(1ms);
  });
  const auto running = Large(f, store, jobs, bytes);
  Q4T_CHECK(Ok(running) && Wait([&] { return calls == 1; }));
  const auto queued = Large(f, store, jobs, bytes);
  Q4T_CHECK(Ok(queued) && jobs.Health().queued == 1);
  const auto a = running.value.GetString("id");
  const auto b = queued.value.GetString("id");
  const auto baseline = budget->Used() - jobs.Health().input_reserved_bytes;
  available = false;
  Q4T_CHECK(jobs.Cancel(b, Access("beta")).http_status == 404);
  for (const auto& id : {b, a}) {
    const auto result = jobs.Cancel(id, Access());
    Q4T_CHECK(result.http_status == 503 &&
              result.value.GetBool("suppress_automatic_retry"));
  }
  const auto live = jobs.Health();
  Q4T_CHECK(!live.running && !live.queued && !live.input_reserved_bytes &&
            budget->Used() == baseline && !f.clients.Usage(0).data_active &&
            calls == 1);
  std::ofstream(file) << a << " " << b << " " << live.owned;
  // Do not restore headroom, run destructors or let a delayed retry finish.
  _exit(0);
}

bool Replacement(size_t bytes) {
  Fixture f;
  const auto file = f.options.directory + ".ids";
  Q4T_CHECK(prctl(PR_SET_CHILD_SUBREAPER, 1) == 0);
  auto child = fork();
  if (child == 0) {
    try {
      ExitUnderPressure(f, file, bytes);
    } catch (...) {
    }
    _exit(1);
  }
  Q4T_CHECK(child > 0);
  int status = 0;
  Q4T_CHECK(waitpid(child, &status, 0) == child);
  bool done = false;
  Q4T_CHECK(Wait([&] {
    if (!done) {
      int ignored = 0;
      const auto pid = waitpid(-1, &ignored, WNOHANG);
      done = pid < 0 && errno == ECHILD;
    }
    return done;
  }));
  Q4T_CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0);
  std::string running, queued;
  int owned = -1;
  Q4T_CHECK(std::ifstream(file) >> running >> queued >> owned);
  ObjectStore reopened(f.options);
  auto snapshot = [&](const std::string& id) {
    return ResponsesState(reopened).Retrieve(id, Access()).value;
  };
  const auto prior = snapshot(running);
  const auto waiting = snapshot(queued);
  std::atomic<int> replay{0};
  ResponsesJobs recovery(reopened, {}, [&](auto& job) {
    ++replay;
    Complete(job);
  });
  recovery.StartRecovery(f.clients, Config());
  Q4T_CHECK(Wait([&] {
    return recovery.Health().recovery_scanned && !recovery.Health().owned;
  }));
  const auto a = snapshot(running);
  const auto b = snapshot(queued);
  std::printf("input=%zu held=%d before=%s/%s after=%s/%s replay=%d\n", bytes,
              owned, prior.GetString("status").c_str(),
              waiting.GetString("status").c_str(), a.GetString("status").c_str(),
              b.GetString("status").c_str(), replay.load());
  Q4T_CHECK(!owned && !replay && a.GetString("status") == "cancelled" &&
            b.GetString("status") == "cancelled");
  Q4T_CHECK(OutputJson(prior) == OutputJson(a) &&
            OutputJson(waiting) == OutputJson(b));
  Q4T_CHECK(a.Find("usage")->GetInt("total_tokens") == 77 &&
            b.Find("usage")->GetInt("total_tokens", -1) == 0);
  Q4T_CHECK(OutputJson(a).contains("committed text") &&
            b.GetArray("output")->array.empty());
  for (const auto& id : {running, queued}) {
    auto record = ResponsesState(reopened).ReadRecord(id, Access());
    Q4T_CHECK(Ok(record));
    Q4T_CHECK(OutputJson(*record.value.Find("history"))
                  .contains(std::string(bytes, 'x')));
    Q4T_CHECK(!record.value.Has("terminal_reserve") &&
              !record.value.Has("shell_authority"));
    Q4T_CHECK(!OutputJson(*record.value.Find("events"))
                   .contains("response.failed"));
    Q4T_CHECK(ResponsesState(reopened).Retrieve(id, Access("beta")).http_status ==
              404);
  }
  return true;
}
}  // namespace

Q4T_TEST(durable_inline_cancel) { return Replacement(32768); }
Q4T_TEST(durable_external_cancel) { return Replacement(270000); }
