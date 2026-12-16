// Linked with --wrap=recv only for this CPU probe. Delay the parent after the
// last kernel copy. The exec child gets the real XGrammar worker unmodified.
#include <sys/socket.h>

#include <chrono>
#include <cstdio>
#include <thread>

#include "tests/server_structured_decoder_test.cpp"

namespace {
thread_local bool hold_mask;
thread_local bool delayed;
}  // namespace

extern "C" ssize_t __real_recv(int, void*, size_t, int);
extern "C" ssize_t __wrap_recv(int fd, void* data, size_t size, int flags) {
  const auto result = __real_recv(fd, data, size, flags);
  if (hold_mask && size == 9 * sizeof(int32_t) && result == ssize_t(size)) {
    hold_mask = false;
    delayed = true;
    std::this_thread::sleep_for(std::chrono::milliseconds(
        q4t::server::kGrammarStepMilliseconds + 50));
  }
  return result;
}

Q4T_TEST(structured_decoder_final_mask_after_deadline) {
  using namespace q4t::server;
  const auto plan = Plan(R"("enable_thinking":false,"response_format":{"type":"json_object"})");
  std::unique_ptr<StructuredDecoder> decoder;
  GrammarControl control;
  control.counters = std::make_shared<GrammarWorkerCounters>();
  Q4T_CHECK(StructuredDecoder::Create(plan, Vocabulary(), 260, {0}, &decoder, control));
  std::vector<uint16_t> logits(260, Bf16(-20));
  logits['{' + 1] = Bf16(20);
  int32_t token = -1;
  delayed = false;
  hold_mask = true;
  const auto begin = std::chrono::steady_clock::now();
  const auto result = decoder->Select(logits, &token);
  hold_mask = false;
  const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
      std::chrono::steady_clock::now() - begin).count();
  std::printf("delay=%d elapsed_ms=%ld accepted=%d token_returned=%d "
              "timeout=%d reaped=%lu\n", delayed, elapsed, result.ok(),
              token >= 0, decoder->Failure() == GrammarFailure::kTimeout,
              control.counters->reaped.load());
  Q4T_CHECK(delayed && elapsed >= kGrammarStepMilliseconds);
  Q4T_CHECK(!result && token == -1);
  Q4T_CHECK(decoder->Failure() == GrammarFailure::kTimeout);
  Q4T_CHECK(control.counters->active.load() == 0);
  Q4T_CHECK(control.counters->reaped.load() == 1);
  decoder.reset();
  Q4T_CHECK(Exact(plan, "{}"));
  return true;
}

int main(int argc, char** argv) {
  const int status = q4t::server::MaybeRunGrammarWorker(argc, argv);
  if (status >= 0) return status;
  if (argc == 1) return q4t::test::RunAllTests();
  return q4t::test::RunTests(std::vector<std::string>(argv + 1, argv + argc));
}
