#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <memory>
#include <thread>

#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/responses_jobs.h"
#include "../src/server/object_protocol.h"

using namespace q4t::server;
using namespace std::chrono_literals;
namespace {
uint64_t room;
uint64_t peak;
bool Observe(uint64_t bytes) {
  peak = std::max(peak, bytes);
  return bytes <= room + OptionalMemoryBudget::kMargin;
}
template <class Options>
void Attach(Options& options, const std::shared_ptr<OptionalMemoryBudget>& budget) {
  if constexpr (requires { options.input_memory = budget; })
    options.input_memory = budget;
}
void Require(bool ok) {
  if (!ok) std::abort();
}
}  // namespace
int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  for (int mib : {0, 16}) {
    room = static_cast<uint64_t>(mib) << 20;
    peak = 0;
    auto dir = std::string(std::getenv("Q4T_TEST_OUTPUT_DIR")) + "/probe-XXXXXX";
    Require(mkdtemp(dir.data()) != nullptr);
    ObjectStoreOptions storage;
    storage.directory = dir + "/objects";
    ObjectStore objects(storage);
    ClientAdmission clients;
    const std::string token(64, 'a');
    GatewayClientPolicy policy;
    std::string settings = R"({"version":1,"gateway_token":")" + token +
        R"(","clients":[{"id":"alpha","max_inflight":3,"max_control_inflight":2,)"
        R"("max_body_bytes":8388608,"max_prompt_tokens":8192,"max_output_tokens":64}]})";
    Require(ParseGatewayClientPolicy(settings, &policy).ok());
    Require(clients.Configure(std::move(policy)).ok());
    auto identity = clients.Authenticate("alpha", token);
    auto budget = std::make_shared<OptionalMemoryBudget>(Observe);
    ResponsesJobsOptions options;
    Attach(options, budget);
    std::atomic<int> started{0};
    ResponsesJobs jobs(objects, options, [&](auto& task) {
      ++started;
      while (!task.control->Cancelled()) std::this_thread::sleep_for(1ms);
    });
    ChatPlanConfig config;
    config.model = "cpu";
    using Clock = std::chrono::steady_clock;
    StateAccess access{"client:alpha", Clock::now() + 10s, {}};
    auto task = std::make_unique<ResponsesExecution>(objects);
    q4t::io::Json request;
    Require(q4t::io::ParseJson(
        R"({"input":")" + std::string(131072, 'z') +
        R"(","background":true,"reasoning":{"effort":"none"}})", &request, true).ok());
    Require(task->Prepare(request, config, access, std::time(nullptr), true).ok());
    const auto id = task->Id();
    const size_t local = task->RetainedInputBytes();
    int transfers = 0;
    ObjectReply reply;
    {
      ClientLease source;
      Require(source.Acquire(clients, identity, ClientLane::kData));
      reply = jobs.Submit(std::move(task), identity, [&](ClientLease& target) {
        ++transfers;
        return source.TransferTo(target);
      });
    }
    while (reply.ok() && started == 0 && Clock::now() < access.deadline)
      std::this_thread::sleep_for(1ms);
    const auto held = budget->Used();
    const auto owned = jobs.Health().owned;
    jobs.RequestStop();
    jobs.Join();
    auto saved = ResponsesState(objects).Retrieve(id, access);
    const auto status = saved.ok() ? saved.value.GetString("status") : saved.code;
    std::printf(R"({"room_mib":%d,"local":%zu,"peak":%lu,"held":%lu,)"
                R"("http":%d,"code":"%s","owned":%zu,"transfers":%d,)"
                R"("started":%d,"saved":%d,"status":"%s","after":%lu})" "\n",
                mib, local, peak, held, reply.http_status, reply.code.c_str(),
                owned, transfers, started.load(), saved.http_status, status.c_str(),
                budget->Used());
  }
}
