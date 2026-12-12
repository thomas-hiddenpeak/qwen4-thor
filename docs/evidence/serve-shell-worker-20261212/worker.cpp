// CPU qualification fixture. Only the fixed commands in commands.mjs run.
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <mutex>
#include "quickjs.h"
#include "object_protocol.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/grammar_process.h"
#include "worker-check-data.h"
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
static JSValue Progress(JSContext* ctx, JSValueConst, int argc,
                        JSValueConst* argv) {
  size_t n = 0;
  const char* p = argc == 1 ? JS_ToCStringLen(ctx, &n, argv[0]) : nullptr;
  uint32_t len = static_cast<uint32_t>(n);
  if (!p || !n || n > 1024 ||
      !detail::WorkerTransfer(&len, sizeof(len), true) ||
      !detail::WorkerTransfer(const_cast<char*>(p), n, true))
    return JS_EXCEPTION;
  JS_FreeCString(ctx, p);
  return JS_UNDEFINED;
}
static int Limit(JSRuntime*, void* arg) {
  return Clock::now() >= *static_cast<Clock::time_point*>(arg);
}
static int Worker(int argc, char** argv) {
  if (!detail::EnterGrammarWorker(argc, argv)) return 3;
  unsigned char mode;
  if (!detail::WorkerTransfer(&mode, 1, false) || mode > 2) return 4;
  if (setenv("TZ", "UTC0", 1) != 0) return 5;
  tzset();
  if (!detail::EnterNativeDocumentSandbox()) return 6;
  auto rt = JS_NewRuntime();
  if (!rt) return 7;
  JS_SetMemoryLimit(rt, 96 * 1024 * 1024);
  JS_SetMaxStackSize(rt, 1024 * 1024);
  auto expire = Clock::now() + 8s;
  JS_SetInterruptHandler(rt, Limit, &expire);
  auto ctx = JS_NewContext(rt);
  if (!ctx) return 8;
  auto global = JS_GetGlobalObject(ctx);
  JS_SetPropertyStr(ctx, global, "observedCommand",
                    JS_NewCFunction(ctx, Progress, "observedCommand", 1));
  JS_SetPropertyStr(ctx, global, "slowCase", JS_NewBool(ctx, mode));
  auto web =
      JS_Eval(ctx, web_data, sizeof(web_data) - 1, "web", JS_EVAL_TYPE_GLOBAL);
  if (JS_IsException(web)) return 9;
  JS_FreeValue(ctx, web);
  auto module = JS_Eval(ctx, shell_data, sizeof(shell_data) - 1, "shell.mjs",
                        JS_EVAL_TYPE_MODULE);
  if (JS_IsException(module)) return 10;
  std::mutex mu;
  std::condition_variable cv;
  std::unique_lock lock(mu);
  JSContext* job;
  int dispatched;
  while (JS_PromiseState(ctx, module) == JS_PROMISE_PENDING) {
    while ((dispatched = JS_ExecutePendingJob(rt, &job)) > 0) {
    }
    if (dispatched < 0) return 11;
    if (JS_PromiseState(ctx, module) != JS_PROMISE_PENDING) break;
    auto next = JS_Eval(ctx, "pollTimers()", 12, "timer", JS_EVAL_TYPE_GLOBAL);
    int32_t ms;
    if (JS_IsException(next) || JS_ToInt32(ctx, &ms, next) || ms < 0 || ms > 8)
      return 12;
    JS_FreeValue(ctx, next);
    if (ms > 0) cv.wait_for(lock, std::chrono::milliseconds(ms));
    if (Clock::now() >= expire) return 13;
  }
  if (JS_PromiseState(ctx, module) != JS_PROMISE_FULFILLED) return 14;
  JS_FreeValue(ctx, module);
  uint32_t end = 0;
  if (!detail::WorkerTransfer(&end, sizeof(end), true)) return 15;
  JS_FreeValue(ctx, global);
  JS_FreeContext(ctx);
  JS_FreeRuntime(rt);
  return 0;
}
static Json Observe(unsigned char mode) {
  GrammarControl control;
  control.domain = IsolatedWorkerDomain::kPrograms;
  control.address_space_bytes = 1024ULL * 1024 * 1024;
  control.compile_deadline = Clock::now() + 5s;
  GrammarWorkerReport report;
  control.worker_finished = [&](const auto& observed) { report = observed; };
  std::unique_ptr<detail::GrammarProcess> worker;
  GrammarFailure failed;
  auto opened = detail::GrammarProcess::Start("--hosted-shell-rehearsal",
                                              control, &worker, &failed);
  if (!opened ||
      !worker->Transfer(&mode, 1, true, control.compile_deadline, {}))
    throw std::runtime_error("worker start");
  auto rows = Array();
  auto deadline = control.compile_deadline;
  auto cancel_at = Clock::time_point::max();
  auto cancelled = [&] { return Clock::now() >= cancel_at; };
  auto begin = Clock::now();
  bool terminal = false;
  for (;;) {
    uint32_t length = 0;
    if (!worker->Transfer(&length, sizeof(length), false, deadline, cancelled))
      break;
    if (!length) {
      std::string rest;
      terminal = worker->CollectOutput(&rest, 1024, deadline, cancelled).ok() &&
                 rest.empty();
      break;
    }
    if (length > 1024) throw std::runtime_error("frame size");
    std::string data(length, '\0');
    if (!worker->Transfer(data.data(), length, false, deadline, cancelled))
      break;
    Json parsed;
    if (!q4t::io::ParseJson(data, &parsed, true))
      throw std::runtime_error("invalid frame");
    rows.array.push_back(std::move(parsed));
    if (mode == 1) deadline = Clock::now() + 120ms;
    if (mode == 2) cancel_at = Clock::now() + 60ms;
  }
  failed = worker->Failure();
  worker.reset();
  return Object(
      {{"commands", std::move(rows)},
       {"terminal", Boolean(terminal)},
       {"failure", String(failed == GrammarFailure::kNone        ? "none"
                          : failed == GrammarFailure::kTimeout   ? "timeout"
                          : failed == GrammarFailure::kCancelled ? "cancelled"
                                                                 : "worker")},
       {"reaped", Boolean(report.reaped)},
       {"exit_status", Number(report.exit_status)},
       {"elapsed_ms",
        Number(std::chrono::duration_cast<std::chrono::milliseconds>(
                   Clock::now() - begin)
                   .count())}});
}
int main(int argc, char** argv) {
  if (argc > 1 && !std::strcmp(argv[1], "--hosted-shell-rehearsal"))
    return Worker(argc, argv);
  auto out = Object();
  Set(&out, "success", Observe(0));
  Set(&out, "timeout", Observe(1));
  Set(&out, "cancellation", Observe(2));
  Set(&out, "after_cancellation", Observe(0));
  std::cout << q4t::server::OutputJson(out) << '\n';
}
