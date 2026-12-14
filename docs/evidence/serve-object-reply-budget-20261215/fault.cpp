// A private worker can lose a frame or return an error with the same name
// as the local refusal. Neither is a reason to reuse a failed transport.
#include <atomic>

#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/grammar_process.h"
#include "server_application_payload_test.cpp"

namespace {
std::atomic<uint64_t> limit, checks;
bool Observe(uint64_t bytes) {
  ++checks;
  return bytes <= limit;
}
int Worker(int argc, char** argv, std::string_view mode) {
  if (!detail::EnterGrammarWorker(argc, argv)) return 2;
  for (uint64_t i = 1; i <= 4; ++i) {
    Frame request;
    if (!detail::WorkerTransfer(&request, sizeof(request), false) ||
        request.sequence != i || request.bytes > 4096)
      return 3;
    std::string body(request.bytes, '\0');
    if (!detail::WorkerTransfer(body.data(), body.size(), false)) return 4;
    ObjectReply reply;
    if (i == 3) {
      if (mode == "remote")
        reply = Error(503, "object_reply_memory_exhausted", "Worker error");
      else
        reply.value = String(std::string(192 * 1024, 'W'));
    }
    auto text = OutputJson(WireReply(reply));
    Frame header{kVersion, i, text.size()};
    if (i == 3 && mode == "short") text.resize(17000);
    if (!detail::WorkerTransfer(&header, sizeof(header), true) ||
        !detail::WorkerTransfer(text.data(), text.size(), true))
      return 5;
    if (i == 3 && mode != "copy") return 6;
  }
  return 0;
}
}  // namespace

int main(int argc, char** argv) {
  constexpr std::string_view prefix = "--reply-test-";
  if (argc > 1 && std::string_view(argv[1]).starts_with(prefix))
    return Worker(argc, argv, std::string_view(argv[1]).substr(prefix.size()));
  if (argc != 2) return 1;
  const std::string mode = argv[1];
  const bool copy = mode == "copy";
  Fixture fixture;
  Injection worker(std::string(prefix) + mode);
  ObjectStore objects(fixture.options);
  const auto ping = Request({}, ObjectOperation::kHealth);
  if (!Ok(objects.Execute(ping, Access().deadline))) return 7;
  limit = OptionalMemoryBudget::kMargin + (copy ? 1200 * 1024 : 0);
  const auto memory = OptionalMemoryBudget::Service(Observe);
  const auto request =
      Request(NewObjectId(ObjectKind::kChat), ObjectOperation::kGet);
  const auto reply = objects.Execute(request, Access().deadline);
  const auto health = objects.Health();
  if (reply.http_status != 503 || reply.commit_unknown || memory->Used() ||
      reply.code != (mode == "short" ? "object_transport_error"
                                     : "object_reply_memory_exhausted"))
    return 8;
  if (health.state != (copy ? "ready" : "unavailable") ||
      health.workers_started != 1 || health.workers_reaped != !copy ||
      checks != (copy ? 3U : mode == "remote" ? 0U : 1U))
    return 9;
  if (copy && !Ok(objects.Execute(ping, Access().deadline))) return 10;
  std::printf("%s %s %s %llu %llu\n", mode.c_str(), reply.code.c_str(),
              health.state.c_str(),
              static_cast<unsigned long long>(health.workers_reaped),
              static_cast<unsigned long long>(checks.load()));
}
