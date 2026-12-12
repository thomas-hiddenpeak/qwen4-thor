#include "native_shell.h"

#include <fcntl.h>
#include <quickjs.h>
#include <sys/stat.h>
#include <unistd.h>

#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <mutex>

#include "object_protocol.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/grammar_process.h"
#include "q4t/server/http_response.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/workspace_shell.h"

namespace q4t::server::detail {
namespace {
using Clock = std::chrono::steady_clock;
constexpr size_t kResultBytes = 32 << 20;

bool ReadRuntime(std::string* bytes) {
  std::error_code ec;
  const auto executable = std::filesystem::read_symlink("/proc/self/exe", ec);
  if (ec || !executable.is_absolute()) return false;
  const auto path = executable.parent_path() / "hosted-shell" / "shell.js";
  const int fd =
      open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
  if (fd < 0) return false;
  ScopeExit close_fd([&] { close(fd); });
  struct stat info {};
  if (fstat(fd, &info) || !S_ISREG(info.st_mode) || info.st_size <= 0 ||
      info.st_size > (4 << 20))
    return false;
  bytes->resize(static_cast<size_t>(info.st_size));
  size_t offset = 0;
  while (offset < bytes->size()) {
    auto n = read(fd, bytes->data() + offset, bytes->size() - offset);
    if (n <= 0) return false;
    offset += static_cast<size_t>(n);
  }
  return object_detail::Digest(*bytes) == kShellRuntimeDigest;
}

JSValue Encode(JSContext* ctx, JSValueConst, int argc, JSValueConst* argv) {
  size_t size = 0;
  const char* data = argc == 1 ? JS_ToCStringLen(ctx, &size, argv[0]) : nullptr;
  if (!data) return JS_EXCEPTION;
  auto buffer =
      JS_NewArrayBufferCopy(ctx, reinterpret_cast<const uint8_t*>(data), size);
  JS_FreeCString(ctx, data);
  return buffer;
}
JSValue Decode(JSContext* ctx, JSValueConst, int argc, JSValueConst* argv) {
  size_t size = 0;
  if (argc != 2) return JS_ThrowTypeError(ctx, "Expected a byte buffer");
  const auto* data = JS_GetArrayBuffer(ctx, &size, argv[0]);
  if (!data) return JS_EXCEPTION;
  try {
    const std::string_view raw(reinterpret_cast<const char*>(data), size);
    const auto text = NormalizeUtf8(raw);
    if (JS_ToBool(ctx, argv[1]) && text != raw)
      return JS_ThrowTypeError(ctx, "Invalid UTF-8");
    return JS_NewStringLen(ctx, text.data(), text.size());
  } catch (...) {
    return JS_ThrowOutOfMemory(ctx);
  }
}
JSValue Now(JSContext* ctx, JSValueConst, int, JSValueConst*) {
  return JS_NewFloat64(ctx, std::chrono::duration<double, std::milli>(
                                Clock::now().time_since_epoch())
                                .count());
}
JSValue Command(JSContext* ctx, JSValueConst, int argc, JSValueConst* argv) {
  size_t size = 0;
  const char* bytes =
      argc == 1 ? JS_ToCStringLen(ctx, &size, argv[0]) : nullptr;
  if (!bytes) return JS_EXCEPTION;
  ScopeExit release([&] { JS_FreeCString(ctx, bytes); });
  if (!size || size > (1 << 20))
    return JS_ThrowRangeError(ctx, "Shell output capacity");
  uint32_t length = static_cast<uint32_t>(size);
  uint8_t accepted = 0;
  if (!WorkerTransfer(&length, sizeof(length), true) ||
      !WorkerTransfer(const_cast<char*>(bytes), size, true) ||
      !WorkerTransfer(&accepted, sizeof(accepted), false) || accepted != 1)
    return JS_ThrowInternalError(ctx, "Shell output closed");
  return JS_UNDEFINED;
}
JSValue ReadResource(JSContext* ctx, JSValueConst, int argc,
                     JSValueConst* argv) {
  size_t size = 0;
  const char* bytes =
      argc == 1 ? JS_ToCStringLen(ctx, &size, argv[0]) : nullptr;
  if (!bytes) return JS_EXCEPTION;
  ScopeExit release([&] { JS_FreeCString(ctx, bytes); });
  if (!size || size > (12 << 10))
    return JS_ThrowRangeError(ctx, "Shell resource request limit");
  uint32_t length = size;
  if (!WorkerTransfer(&length, sizeof(length), true) ||
      !WorkerTransfer(const_cast<char*>(bytes), size, true) ||
      !WorkerTransfer(&length, sizeof(length), false) || length > (64 << 10))
    return JS_ThrowInternalError(ctx, "Shell read unavailable");
  std::string body(length, '\0');
  if (length && !WorkerTransfer(body.data(), length, false))
    return JS_ThrowInternalError(ctx, "Shell read closed");
  return JS_NewStringLen(ctx, body.data(), body.size());
}
int Interrupt(JSRuntime*, void* opaque) {
  return Clock::now() >= *static_cast<const Clock::time_point*>(opaque);
}
bool Eval(JSContext* ctx, std::string_view data, const char* name) {
  auto script =
      JS_Eval(ctx, data.data(), data.size(), name, JS_EVAL_TYPE_GLOBAL);
  const bool ok = !JS_IsException(script);
  JS_FreeValue(ctx, script);
  return ok;
}
bool Run(JSContext* ctx, JSValue root, Clock::time_point deadline) {
  auto* runtime = JS_GetRuntime(ctx);
  std::mutex mu;
  std::condition_variable timer;
  std::unique_lock lock(mu);
  while (JS_PromiseState(ctx, root) == JS_PROMISE_PENDING &&
         Clock::now() < deadline) {
    JSContext* job_ctx;
    int job = JS_ExecutePendingJob(runtime, &job_ctx);
    if (job < 0) return false;
    if (job > 0) continue;
    constexpr std::string_view poll = "q4tNextTimer()";
    auto tick = JS_Eval(ctx, poll.data(), poll.size(), "shell timers",
                        JS_EVAL_TYPE_GLOBAL);
    int32_t ms = -1;
    const bool ok = !JS_IsException(tick) && JS_ToInt32(ctx, &ms, tick) == 0;
    JS_FreeValue(ctx, tick);
    if (!ok || ms < 0 || ms > 8) return false;
    if (ms) timer.wait_for(lock, std::chrono::milliseconds(ms));
  }
  return JS_PromiseState(ctx, root) == JS_PROMISE_FULFILLED;
}
}  // namespace

bool HostedShellAvailable() {
  std::string bytes;
  return ReadRuntime(&bytes);
}

bool RunIsolatedShell(std::string_view request, std::string* result) {
  std::string library;
  if (!ReadRuntime(&library) || setenv("TZ", "UTC0", 1) != 0) return false;
  tzset();
  if (!EnterNativeDocumentSandbox()) return false;
  auto* rt = JS_NewRuntime();
  if (!rt) return false;
  ScopeExit free_rt([&] { JS_FreeRuntime(rt); });
  JS_SetMemoryLimit(rt, 224 << 20);
  JS_SetMaxStackSize(rt, 1 << 20);
  JS_SetCanBlock(rt, false);
  auto deadline = Clock::now() + std::chrono::seconds(10);
  JS_SetInterruptHandler(rt, Interrupt, &deadline);
  auto* ctx = JS_NewContext(rt);
  if (!ctx) return false;
  ScopeExit free_ctx([&] { JS_FreeContext(ctx); });
  auto global = JS_GetGlobalObject(ctx);
  ScopeExit free_global([&] { JS_FreeValue(ctx, global); });
  auto bind = [&](const char* name, JSCFunction* function, int arity) {
    return JS_SetPropertyStr(ctx, global, name,
                             JS_NewCFunction(ctx, function, name, arity)) >= 0;
  };
  if (!bind("q4tEncode", Encode, 1) || !bind("q4tDecode", Decode, 2) ||
      !bind("q4tNow", Now, 0) || !bind("q4tCommand", Command, 1) ||
      !bind("q4tReadResource", ReadResource, 1) ||
      !Eval(ctx, kShellBridge, "q4t workspace") ||
      !Eval(ctx, library, "hosted-shell/shell.js"))
    return false;
  auto payload = JS_ParseJSON(ctx, request.data(), request.size(), "snapshot");
  if (JS_IsException(payload)) return false;
  ScopeExit free_payload([&] { JS_FreeValue(ctx, payload); });
  auto execute = JS_GetPropertyStr(ctx, global, "evaluateShell");
  ScopeExit free_execute([&] { JS_FreeValue(ctx, execute); });
  auto promise = JS_Call(ctx, execute, JS_UNDEFINED, 1, &payload);
  ScopeExit free_root([&] { JS_FreeValue(ctx, promise); });
  if (JS_IsException(promise) || !Run(ctx, promise, deadline)) return false;
  auto value = JS_PromiseResult(ctx, promise);
  ScopeExit free_value([&] { JS_FreeValue(ctx, value); });
  auto json = JS_JSONStringify(ctx, value, JS_UNDEFINED, JS_UNDEFINED);
  ScopeExit free_json([&] { JS_FreeValue(ctx, json); });
  if (!JS_IsString(json)) return false;
  size_t size = 0;
  const char* bytes = JS_ToCStringLen(ctx, &size, json);
  if (!bytes) return false;
  ScopeExit free_bytes([&] { JS_FreeCString(ctx, bytes); });
  if (!size || size > kResultBytes) return false;
  result->assign(bytes, size);
  return true;
}
}  // namespace q4t::server::detail
