// Linked with --wrap=recv only for this CPU probe. Delay the parent after the
// last kernel copy. The exec child gets the real XGrammar worker unmodified.
#include <sys/socket.h>

#include <chrono>
#include <cstdio>
#include <thread>

#include "tests/server_structured_decoder_test.cpp"

namespace {
thread_local bool delay_header;
thread_local bool hide_clock;
thread_local bool delayed;
thread_local int clock_denials;
}  // namespace

extern "C" int __real_clock_getcpuclockid(pid_t, clockid_t*);
extern "C" int __wrap_clock_getcpuclockid(pid_t pid, clockid_t* id) {
  if (hide_clock) {
    ++clock_denials;
    return EPERM;
  }
  return __real_clock_getcpuclockid(pid, id);
}

extern "C" ssize_t __real_recv(int, void*, size_t, int);
extern "C" ssize_t __wrap_recv(int fd, void* data, size_t size, int flags) {
  const auto result = __real_recv(fd, data, size, flags);
  if (delay_header && size == 32 && result == ssize_t(size)) {
    delay_header = false;
    delayed = true;
    const int ms = hide_clock ? 180 : q4t::server::kGrammarStepMilliseconds + 40;
    std::this_thread::sleep_for(std::chrono::milliseconds(ms));
  }
  return result;
}

Q4T_TEST(structured_decoder_missing_child_clock_is_not_a_failure) {
  using namespace q4t::server;
  const auto plan = Plan(
      R"("enable_thinking":false,"response_format":{"type":"json_object"})");
  std::unique_ptr<StructuredDecoder> decoder;
  Q4T_CHECK(StructuredDecoder::Create(plan, Vocabulary(), 260, {0}, &decoder));
  std::vector<uint16_t> logits(260, Bf16(-20));
  int32_t token = -1;
  delayed = false;
  delay_header = hide_clock = true;
  const auto status = decoder->Select(logits, &token, '{' + 1);
  delay_header = hide_clock = false;
  std::printf("child_clock_denials=%d accepted=%d\n", clock_denials, status.ok());
  Q4T_CHECK(clock_denials && delayed && status && token == '{' + 1);
  Q4T_CHECK(decoder->Select(logits, &token, '}' + 1));
  Q4T_CHECK(decoder->Select(logits, &token, 0));
  Q4T_CHECK(!decoder->TimedOutStep() && decoder->Terminated());
  return true;
}

Q4T_TEST(structured_decoder_late_stop_is_not_a_termination) {
  using namespace q4t::server;
  const auto plan = Plan(
      R"("enable_thinking":false,"response_format":{"type":"json_object"})");
  std::unique_ptr<StructuredDecoder> decoder;
  Q4T_CHECK(StructuredDecoder::Create(plan, Vocabulary(), 260, {0}, &decoder));
  std::vector<uint16_t> logits(260, Bf16(-20));
  int32_t token = -1;
  Q4T_CHECK(decoder->Select(logits, &token, '{' + 1));
  Q4T_CHECK(decoder->Select(logits, &token, '}' + 1));
  delayed = false;
  delay_header = true;
  const auto status = decoder->Select(logits, &token, 0);
  delay_header = false;
  Q4T_CHECK(delayed && !status && token == -1 && !decoder->Terminated());
  const auto* t = decoder->TimedOutStep();
  Q4T_CHECK(t && t->step == 3 && std::string_view(t->phase) == "reply");
  Q4T_CHECK(t->max_poll_gap_us >= kGrammarStepMilliseconds * 1000);
  std::printf("phase=%s step=%lu elapsed_us=%ld gap_us=%ld terminated=%d\n",
              t->phase, t->step, t->elapsed_us, t->max_poll_gap_us,
              decoder->Terminated());
  return true;
}

int main(int argc, char** argv) {
  const int status = q4t::server::MaybeRunGrammarWorker(argc, argv);
  if (status >= 0) return status;
  if (argc == 1) return q4t::test::RunAllTests();
  return q4t::test::RunTests(std::vector<std::string>(argv + 1, argv + argc));
}
