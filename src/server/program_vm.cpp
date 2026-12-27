#include "program_vm.h"

#include <quickjs.h>

#include <chrono>
#include <cmath>
#include <cstring>
#include <string>
#include <unordered_set>
#include <vector>

#include "object_protocol.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_input.h"

namespace q4t::server::detail {
namespace {
using namespace object_detail;
using Clock = std::chrono::steady_clock;
constexpr size_t kMaxCode = 65536;
constexpr size_t kMaxCalls = 64;
constexpr size_t kMaxOutput = 1024 * 1024;
constexpr size_t kMaxJobs = 4096;

struct PromiseSlot {
  JSValue resolve = JS_UNDEFINED;
  JSValue reject = JS_UNDEFINED;
};
struct Execution {
  const Json* input = nullptr;
  JSContext* context = nullptr;
  Clock::time_point deadline = Clock::now() + std::chrono::seconds(1);
  JSValue tail = JS_UNDEFINED;
  JSValue then = JS_UNDEFINED;
  uint32_t seed = 0;
  int64_t epoch = 0;
  Json calls = Array();
  Json output = Array();
  std::vector<PromiseSlot> promises;
  std::vector<JSValue> rejections;
  size_t bytes = 0;
  size_t jobs = 0;
  size_t result_events = 0;
  bool replay_mismatch = false;
  size_t progress_count = 0;
  const ProgramFrameSink* progress = nullptr;
  std::string fault;
};

void Rejection(JSContext* context, JSValueConst promise, JSValueConst,
               JS_BOOL handled, void* opaque) {
  auto& run = *static_cast<Execution*>(opaque);
  for (auto it = run.rejections.begin(); it != run.rejections.end(); ++it) {
    if (JS_VALUE_GET_PTR(*it) == JS_VALUE_GET_PTR(promise)) {
      if (handled) {
        JS_FreeValue(context, *it);
        run.rejections.erase(it);
      }
      return;
    }
  }
  if (handled) return;
  if (run.rejections.size() >= 64) {
    run.fault = "program_work_limit";
    return;
  }
  try {
    run.rejections.push_back(JS_DupValue(context, promise));
  } catch (...) {
    run.fault = "program_memory_limit";
  }
}

int Interrupt(JSRuntime*, void* opaque) {
  auto& run = *static_cast<Execution*>(opaque);
  if (Clock::now() < run.deadline) return 0;
  run.fault = "program_time_limit";
  return 1;
}

JSValue Fail(JSContext* context, const char* code) {
  auto& run = *static_cast<Execution*>(JS_GetContextOpaque(context));
  // Resource/replay failures cannot be caught to bypass the native contract.
  run.fault = code;
  return JS_ThrowInternalError(context, "%s", code);
}

bool CopyString(JSContext* context, JSValueConst value, std::string* out,
                size_t maximum) {
  size_t size = 0;
  const char* bytes = JS_ToCStringLen(context, &size, value);
  if (!bytes) return false;
  const bool valid = size <= maximum;
  if (valid) out->assign(bytes, size);
  JS_FreeCString(context, bytes);
  return valid;
}

JSValue Tool(JSContext* context, JSValueConst, int argc, JSValueConst* argv,
             int index, JSValue*) {
  try {
    auto& run = *static_cast<Execution*>(JS_GetContextOpaque(context));
    if (!run.fault.empty()) return Fail(context, "program_execution_aborted");
    if (run.calls.array.size() >= kMaxCalls)
      return Fail(context, "program_call_limit");
    const auto& tool = run.input->GetArray("tools")->array.at(index);
    const bool custom = tool.GetString("type") == "custom";
    if (argc != 1 || (custom && !JS_IsString(argv[0])))
      return JS_ThrowTypeError(context, "tool requires one argument");
    JSValue encoded =
        custom ? JS_DupValue(context, argv[0])
               : JS_JSONStringify(context, argv[0], JS_UNDEFINED, JS_UNDEFINED);
    if (JS_IsException(encoded)) return encoded;
    std::string arguments;
    const bool valid =
        JS_IsString(encoded) &&
        CopyString(context, encoded, &arguments, kMaxProgramArgumentBytes);
    JS_FreeValue(context, encoded);
    if (!valid) return Fail(context, "program_argument_limit");
    if (tool.GetString("type") == "shell") {
      io::Json action;
      // Compare valid calls in the same form as their durable resource.
      // CallsContract reports malformed arguments before a child is published.
      if (ParseResponsesShellAction(arguments, &action))
        arguments = OutputJson(action);
      if (arguments.size() > kMaxProgramArgumentBytes)
        return Fail(context, "program_argument_limit");
    }
    const auto ordinal = run.calls.array.size();
    const auto& history = run.input->GetArray("calls")->array;
    if (ordinal < history.size() &&
        (history[ordinal].GetString("key") != tool.GetString("key") ||
         history[ordinal].GetString("arguments") != arguments ||
         (history[ordinal].Has("after_results") &&
          history[ordinal].GetInt("after_results", -1) !=
              static_cast<int64_t>(run.result_events)))) {
      run.replay_mismatch = true;
      return Fail(context, "program_replay_mismatch");
    }
    JSValue resolving[2];
    auto promise = JS_NewPromiseCapability(context, resolving);
    if (JS_IsException(promise)) return promise;
    run.promises.push_back({resolving[0], resolving[1]});
    run.calls.array.push_back(
        Object({{"key", *tool.Find("key")},
                {"arguments", String(arguments)},
                {"after_results", Number(run.result_events)}}));
    return promise;
  } catch (...) {
    return Fail(context, "program_memory_limit");
  }
}

constexpr const char* kEmitters[] = {"text", "image", "file"};

JSValue Emit(JSContext* context, JSValueConst, int argc, JSValueConst* argv,
             int kind, JSValue*) {
  try {
    auto& run = *static_cast<Execution*>(JS_GetContextOpaque(context));
    if (argc != 1 || (kind && !JS_IsString(argv[0])))
      return JS_ThrowTypeError(context, "output requires one value");
    JSValue encoded =
        JS_IsString(argv[0]) || JS_IsUndefined(argv[0])
            ? JS_ToString(context, argv[0])
            : JS_JSONStringify(context, argv[0], JS_UNDEFINED, JS_UNDEFINED);
    if (JS_IsException(encoded)) return encoded;
    std::string value;
    const bool valid =
        CopyString(context, encoded, &value, kMaxOutput - run.bytes);
    JS_FreeValue(context, encoded);
    if (!valid || run.output.array.size() >= 256)
      return Fail(context, "program_output_limit");
    run.bytes += value.size();
    run.output.array.push_back(
        Object({{"type", String(kEmitters[kind])}, {"value", String(value)}}));
    return JS_UNDEFINED;
  } catch (...) {
    return Fail(context, "program_memory_limit");
  }
}

enum class ActionFrame { kProgress, kWidget, kComponent };

// Only streamed ChatKit handlers receive these functions. Replies and durable
// changes still go through the ordinary, checked program result.
JSValue Progress(JSContext* context, JSValueConst, int argc, JSValueConst* argv,
                 int kind, JSValue*) {
  try {
    auto& run = *static_cast<Execution*>(JS_GetContextOpaque(context));
    const auto frame_kind = static_cast<ActionFrame>(kind);
    const bool component = frame_kind == ActionFrame::kComponent;
    if (!run.fault.empty() || argc != (component ? 2 : 1) ||
        run.progress_count >= kMaxActionProgressFrames)
      return Fail(context, "program_progress_failed");
    ++run.progress_count;
    Json frame;
    std::string bytes;
    if (frame_kind != ActionFrame::kProgress) {
      const auto node = argv[component ? 1 : 0];
      std::string target;
      if (component &&
          (!JS_IsString(argv[0]) ||
           !CopyString(context, argv[0], &target, kMaxActionFrameBytes) ||
           target.empty()))
        return Fail(context, "program_widget_invalid");
      if (!JS_IsObject(node)) return Fail(context, "program_widget_invalid");
      JSValue encoded =
          JS_JSONStringify(context, node, JS_UNDEFINED, JS_UNDEFINED);
      const bool valid =
          JS_IsString(encoded) &&
          CopyString(context, encoded, &bytes, kMaxActionFrameBytes);
      JS_FreeValue(context, encoded);
      if (!valid ||
          !io::ParseJson(bytes, &frame, true, kApplicationJsonLimits) ||
          !frame.IsObject())
        return Fail(context, "program_widget_invalid");
      if (component)
        frame = Array({String(std::move(target)), std::move(frame)});
    } else {
      if (!JS_IsString(argv[0]) ||
          !CopyString(context, argv[0], &bytes, kMaxActionProgressBytes))
        return Fail(context, "program_progress_failed");
      frame = String(std::move(bytes));
    }
    if (!run.fault.empty() || !(*run.progress)(frame))
      return Fail(context, "program_progress_failed");
    return JS_UNDEFINED;
  } catch (...) {
    return Fail(context, "program_memory_limit");
  }
}

bool Pump(Execution& run) {
  for (;;) {
    if (!run.fault.empty()) return false;
    if (!JS_IsJobPending(JS_GetRuntime(run.context))) return true;
    if (run.jobs >= kMaxJobs || Clock::now() >= run.deadline) {
      run.fault = "program_work_limit";
      return false;
    }
    JSContext* context = nullptr;
    const int result =
        JS_ExecutePendingJob(JS_GetRuntime(run.context), &context);
    if (result < 0) {
      run.fault = "program_exception";
      return false;
    }
    if (!result) return true;
    ++run.jobs;
  }
}

bool Valid(const Json& input) {
  const auto* code = input.Find("code");
  const auto* tools = input.GetArray("tools");
  const auto* calls = input.GetArray("calls");
  const auto* results = input.GetArray("results");
  if (!input.IsObject() || !code || !code->IsString() ||
      code->str.size() > kMaxCode ||
      code->str.find('\0') != std::string::npos || !tools ||
      tools->array.size() > 128 || !calls || calls->array.size() > kMaxCalls ||
      !results || results->array.size() > calls->array.size())
    return false;
  if (const auto* parallel = input.Find("parallel");
      parallel && !parallel->IsBool())
    return false;
  for (const char* key : {"seed", "epoch_ms"}) {
    const auto* value = input.Find(key);
    if (!value || !value->IsNumber() || !std::isfinite(value->number) ||
        value->number < 0 || std::floor(value->number) != value->number ||
        value->number >
            (std::strcmp(key, "seed") ? 9007199254740991.0 : 4294967295.0))
      return false;
  }
  std::unordered_set<std::string> identities;
  std::unordered_set<std::string> keys;
  for (const auto& tool : tools->array) {
    for (const char* field : {"key", "name", "namespace"}) {
      const auto* value = tool.Find(field);
      if (value &&
          (!value->IsString() || (std::strcmp(field, "key") == 0 &&
                                  value->str.find('\0') != std::string::npos)))
        return false;
    }
    if (!tool.IsObject() || tool.GetString("key").empty() ||
        tool.GetString("key").size() > 256 || tool.GetString("name").empty() ||
        tool.GetString("name").size() > 256 ||
        tool.GetString("namespace").size() > 512 ||
        (tool.GetString("type") != "function" &&
         tool.GetString("type") != "custom" &&
         tool.GetString("type") != "mcp" &&
         tool.GetString("type") != "apply_patch" &&
         tool.GetString("type") != "shell" &&
         tool.GetString("type") != "code_interpreter") ||
        !keys.insert(tool.GetString("key")).second ||
        !identities
             .insert(OutputJson(Array({String(tool.GetString("namespace")),
                                       String(tool.GetString("name"))})))
             .second)
      return false;
  }
  for (const auto& call : calls->array)
    if (!call.IsObject() || !keys.contains(call.GetString("key")) ||
        !call.Find("arguments") || !call.Find("arguments")->IsString() ||
        call.GetString("arguments").size() > kMaxProgramArgumentBytes ||
        (call.Has("after_results") &&
         (!call.Find("after_results")->IsNumber() ||
          call.GetNumber("after_results") < 0 ||
          call.GetNumber("after_results") > results->array.size() ||
          std::floor(call.GetNumber("after_results")) !=
              call.GetNumber("after_results"))))
      return false;
  std::unordered_set<int64_t> completed;
  for (const auto& result : results->array) {
    const auto* index = result.Find("index");
    if (!result.IsObject() || !index || !index->IsNumber() ||
        index->number < 0 || index->number >= calls->array.size() ||
        std::floor(index->number) != index->number || !result.Has("value") ||
        !completed.insert(result.GetInt("index")).second)
      return false;
  }
  return true;
}

// Keep the intrinsic functions and the queue in the isolated worker. Guest
// code can replace global properties but cannot supply a host callback.
struct Value {
  JSContext* ctx;
  JSValue value;
  ~Value() { JS_FreeValue(ctx, value); }
  bool Ok() const { return !JS_IsException(value); }
};

JSValue Ignore(JSContext*, JSValueConst, int, JSValueConst*) {
  return JS_UNDEFINED;
}

JSValue Deferred(JSContext* ctx, JSValueConst, int, JSValueConst*, int index,
                 JSValue* data) {
  return Tool(ctx, JS_UNDEFINED, JS_ToBool(ctx, data[0]), data + 1, index,
              nullptr);
}

JSValue Serial(JSContext* ctx, JSValueConst, int count, JSValueConst* args,
               int index, JSValue*) {
  auto& run = *static_cast<Execution*>(JS_GetContextOpaque(ctx));
  // Tool rejects any arity other than one. Defer that error as well, and
  // capture the original object (it may be mutated before its turn).
  JSValue data[] = {JS_NewBool(ctx, count == 1),
                    count == 1 ? args[0] : JS_UNDEFINED};
  Value start{ctx, JS_NewCFunctionData(ctx, Deferred, 0, index, 2, data)};
  if (!start.Ok()) return JS_EXCEPTION;
  Value next{ctx, JS_Call(ctx, run.then, run.tail, 1, &start.value)};
  if (!next.Ok()) return JS_EXCEPTION;
  Value ignore{ctx, JS_NewCFunction(ctx, Ignore, "", 0)};
  if (!ignore.Ok()) return JS_EXCEPTION;
  JSValue both[] = {ignore.value, ignore.value};
  auto tail = JS_Call(ctx, run.then, next.value, 2, both);
  if (JS_IsException(tail)) return JS_EXCEPTION;
  JS_FreeValue(ctx, run.tail);
  run.tail = tail;
  return JS_DupValue(ctx, next.value);
}

bool InitQueue(Execution& run, JSValueConst global) {
  auto* ctx = run.context;
  Value promise{ctx, JS_GetPropertyStr(ctx, global, "Promise")};
  if (!promise.Ok()) return false;
  Value resolve{ctx, JS_GetPropertyStr(ctx, promise.value, "resolve")};
  if (!resolve.Ok()) return false;
  run.tail = JS_Call(ctx, resolve.value, promise.value, 0, nullptr);
  if (JS_IsException(run.tail)) return false;
  run.then = JS_GetPropertyStr(ctx, run.tail, "then");
  return JS_IsFunction(ctx, run.then);
}

JSValue Random(JSContext* ctx, JSValueConst, int, JSValueConst*) {
  auto& seed = static_cast<Execution*>(JS_GetContextOpaque(ctx))->seed;
  seed = seed * 1664525u + 1013904223u;
  return JS_NewFloat64(ctx, static_cast<double>(seed) / 4294967296.0);
}

JSValue Now(JSContext* ctx, JSValueConst, int, JSValueConst*) {
  return JS_NewInt64(ctx,
                     static_cast<Execution*>(JS_GetContextOpaque(ctx))->epoch);
}

JSValue DateCall(JSContext* ctx, JSValueConst, int argc, JSValueConst* args) {
  if (argc != 3) return JS_ThrowTypeError(ctx, "invalid date call");
  JSValue time = Now(ctx, JS_UNDEFINED, 0, nullptr);
  Value date{ctx, JS_CallConstructor(ctx, args[0], 1, &time)};
  if (!date.Ok()) return JS_EXCEPTION;
  Value string{ctx, JS_GetPropertyStr(ctx, date.value, "toString")};
  if (!string.Ok()) return JS_EXCEPTION;
  return JS_Call(ctx, string.value, date.value, 0, nullptr);
}

JSValue DateConstruct(JSContext* ctx, JSValueConst, int argc,
                      JSValueConst* args, int, JSValue* reflect) {
  if (argc != 3) return JS_ThrowTypeError(ctx, "invalid date constructor");
  Value length{ctx, JS_GetPropertyStr(ctx, args[1], "length")};
  if (!length.Ok()) return JS_EXCEPTION;
  if (JS_ToBool(ctx, length.value))
    return JS_Call(ctx, reflect[0], JS_UNDEFINED, 3, args);
  JSValue time = Now(ctx, JS_UNDEFINED, 0, nullptr);
  return JS_CallConstructor2(ctx, args[0], args[2], 1, &time);
}

bool InstallEnvironment(Execution& run, JSValueConst global,
                        JSValueConst tools) {
  auto* ctx = run.context;
  run.seed = static_cast<uint32_t>(run.input->GetInt("seed"));
  run.epoch = run.input->GetInt("epoch_ms");
  auto fixed = [&](JSValueConst owner, const char* name, JSValue value) {
    return !JS_IsException(value) &&
           JS_DefinePropertyValueStr(ctx, owner, name, value, JS_PROP_THROW) >
               0;
  };
  Value math{ctx, JS_GetPropertyStr(ctx, global, "Math")};
  Value date{ctx, JS_GetPropertyStr(ctx, global, "Date")};
  Value proxy{ctx, JS_GetPropertyStr(ctx, global, "Proxy")};
  Value reflect{ctx, JS_GetPropertyStr(ctx, global, "Reflect")};
  Value handler{ctx, JS_NewObjectProto(ctx, JS_NULL)};
  if (!math.Ok() || !date.Ok() || !proxy.Ok() || !reflect.Ok() || !handler.Ok())
    return false;
  // Keep the names inferred by the previous program environment. Programs
  // can use these values in tool arguments checked during continuation.
  Value construct{ctx, JS_GetPropertyStr(ctx, reflect.value, "construct")};
  Value proto{ctx, JS_GetPropertyStr(ctx, date.value, "prototype")};
  if (!construct.Ok() || !proto.Ok() ||
      !fixed(math.value, "random", JS_NewCFunction(ctx, Random, "random", 0)) ||
      !fixed(date.value, "now", JS_NewCFunction(ctx, Now, "value", 0)) ||
      !fixed(handler.value, "apply", JS_NewCFunction(ctx, DateCall, "", 0)) ||
      !fixed(
          handler.value, "construct",
          JS_NewCFunctionData(ctx, DateConstruct, 3, 0, 1, &construct.value)))
    return false;
  JSValue args[] = {date.value, handler.value};
  Value clock{ctx, JS_CallConstructor(ctx, proxy.value, 2, args)};
  if (!clock.Ok() ||
      !fixed(proto.value, "constructor", JS_DupValue(ctx, clock.value)) ||
      !fixed(global, "Date", JS_DupValue(ctx, clock.value)))
    return false;

  Value object{ctx, JS_GetPropertyStr(ctx, global, "Object")};
  if (!object.Ok()) return false;
  Value freeze{ctx, JS_GetPropertyStr(ctx, object.value, "freeze")};
  Value values{ctx, JS_GetPropertyStr(ctx, object.value, "values")};
  if (!freeze.Ok() || !values.Ok()) return false;
  Value members{ctx, JS_Call(ctx, values.value, object.value, 1, &tools)};
  if (!members.Ok()) return false;
  Value length{ctx, JS_GetPropertyStr(ctx, members.value, "length")};
  uint32_t count = 0;
  if (!length.Ok() || JS_ToUint32(ctx, &count, length.value)) return false;
  for (uint32_t i = 0; i < count; ++i) {
    Value member{ctx, JS_GetPropertyUint32(ctx, members.value, i)};
    if (!member.Ok()) return false;
    Value frozen{ctx,
                 JS_Call(ctx, freeze.value, object.value, 1, &member.value)};
    if (!frozen.Ok()) return false;
  }
  Value frozen{ctx, JS_Call(ctx, freeze.value, object.value, 1, &tools)};
  return frozen.Ok();
}

bool Install(Execution& run) {
  auto* context = run.context;
  auto global = JS_GetGlobalObject(context);
  auto tools = JS_NewObjectProto(context, JS_NULL);
  bool okay = !JS_IsException(tools);
  const bool serial = !run.input->GetBool("parallel", true);
  if (serial) okay = okay && InitQueue(run, global);
  const auto& entries = run.input->GetArray("tools")->array;
  std::vector<size_t> order;
  for (int pass = 0; pass < 2; ++pass)
    for (size_t i = 0; i < entries.size(); ++i)
      if (entries[i].GetString("namespace").empty() == (pass == 0))
        order.push_back(i);
  for (const size_t i : order) {
    if (!okay) break;
    const auto& tool = entries[i];
    const auto name_space = tool.GetString("namespace");
    auto owner = JS_DupValue(context, tools);
    if (!name_space.empty()) {
      JS_FreeValue(context, owner);
      const auto atom =
          JS_NewAtomLen(context, name_space.data(), name_space.size());
      owner = JS_GetProperty(context, tools, atom);
      if (JS_IsUndefined(owner)) {
        owner = JS_NewObjectProto(context, JS_NULL);
        okay = atom != JS_ATOM_NULL &&
               JS_DefinePropertyValue(context, tools, atom,
                                      JS_DupValue(context, owner),
                                      JS_PROP_ENUMERABLE) >= 0;
      } else if (!JS_IsObject(owner)) {
        okay = false;
      }
      JS_FreeAtom(context, atom);
    }
    if (okay) {
      auto function = JS_NewCFunctionData(context, serial ? Serial : Tool,
                                          serial ? 0 : 1, i, 0, nullptr);
      const auto name = tool.GetString("name");
      const auto atom = JS_NewAtomLen(context, name.data(), name.size());
      okay = !JS_IsException(function) && atom != JS_ATOM_NULL;
      if (okay)
        okay = JS_DefinePropertyValue(context, owner, atom, function,
                                      JS_PROP_ENUMERABLE) >= 0;
      else
        JS_FreeValue(context, function);
      JS_FreeAtom(context, atom);
    }
    JS_FreeValue(context, owner);
  }
  if (okay) okay = InstallEnvironment(run, global, tools);
  // Install the authorized handler inputs as data, separately from the
  // deployed source. Payload text is never parsed as program source.
  if (okay) {
    if (const auto* input = run.input->Find("action_context")) {
      const auto wire = OutputJson(*input);
      JSValue data =
          JS_ParseJSON(context, wire.data(), wire.size(), "action-context");
      okay = !JS_IsException(data) &&
             JS_DefinePropertyValueStr(context, global, "actionContext", data,
                                       JS_PROP_ENUMERABLE) >= 0;
    }
  }
  if (okay)
    okay = JS_DefinePropertyValueStr(context, global, "tools", tools,
                                     JS_PROP_ENUMERABLE) >= 0;
  else
    JS_FreeValue(context, tools);
  // The authenticated program revision determines the global bindings.
  // ChatKit actions and pre-file programs retain their original environment.
  const int emitters = run.input->GetBool("inline_files") ? 3 : 2;
  for (int i = 0; okay && i < emitters; ++i) {
    auto function = JS_NewCFunctionData(context, Emit, 1, i, 0, nullptr);
    okay = JS_DefinePropertyValueStr(context, global, kEmitters[i], function,
                                     JS_PROP_ENUMERABLE) >= 0;
  }
  if (run.progress) {
    static constexpr const char* names[] = {"progress", "streamWidget",
                                            "streamWidgetComponent"};
    for (int kind = 0; okay && kind < 3; ++kind) {
      const int arity =
          kind == static_cast<int>(ActionFrame::kComponent) ? 2 : 1;
      auto function =
          JS_NewCFunctionData(context, Progress, arity, kind, 0, nullptr);
      okay = JS_DefinePropertyValueStr(context, global, names[kind], function,
                                       JS_PROP_ENUMERABLE) >= 0;
    }
  }
  JS_FreeValue(context, global);
  return okay;
}
}  // namespace

io::Json EvaluateProgram(const io::Json& input,
                         const ProgramFrameSink& progress) {
  auto response = Object({{"status", String("incomplete")},
                          {"error", String("program_invalid_state")},
                          {"calls", Array()},
                          {"output", Array()}});
  if (!Valid(input)) return response;
  auto* runtime = JS_NewRuntime();
  if (!runtime) return response;
  JS_SetMemoryLimit(runtime, 32 * 1024 * 1024);
  JS_SetMaxStackSize(runtime, 512 * 1024);
  JS_SetCanBlock(runtime, false);
  auto* context = JS_NewContext(runtime);
  if (!context) {
    JS_FreeRuntime(runtime);
    return response;
  }
  Execution run;
  run.input = &input;
  if (progress) run.progress = &progress;
  run.context = context;
  JS_SetContextOpaque(context, &run);
  JS_SetInterruptHandler(runtime, Interrupt, &run);
  JS_SetHostPromiseRejectionTracker(runtime, Rejection, &run);
  JSValue root = JS_UNDEFINED;
  if (!Install(run)) run.fault = "program_environment_failure";
  if (run.fault.empty()) {
    const auto code = input.GetString("code");
    root = JS_Eval(context, code.data(), code.size(), "program.mjs",
                   JS_EVAL_TYPE_MODULE);
    if (JS_IsException(root)) run.fault = "program_exception";
    if (run.fault.empty()) Pump(run);
  }
  // Apply client result events in their recorded order, draining microtasks
  // between them. Replay must preserve Promise.race and dependent call order.
  for (const auto& result : input.GetArray("results")->array) {
    if (!run.fault.empty()) break;
    const auto index = static_cast<size_t>(result.GetInt("index"));
    if (index >= run.promises.size()) {
      run.fault = "program_replay_mismatch";
      break;
    }
    const auto bytes = OutputJson(*result.Find("value"));
    ++run.result_events;
    auto value =
        JS_ParseJSON(context, bytes.data(), bytes.size(), "tool-result");
    auto resolved = JS_IsException(value)
                        ? JS_EXCEPTION
                        : JS_Call(context, run.promises[index].resolve,
                                  JS_UNDEFINED, 1, &value);
    JS_FreeValue(context, value);
    if (JS_IsException(resolved)) run.fault = "program_exception";
    JS_FreeValue(context, resolved);
    if (run.fault.empty()) Pump(run);
  }
  if (run.fault.empty() &&
      run.calls.array.size() < input.GetArray("calls")->array.size())
    run.fault = "program_replay_mismatch";
  // Catch handlers may call another native function and replace the JS
  // exception. A detected divergence still invalidates the entire replay.
  if (run.replay_mismatch) run.fault = "program_replay_mismatch";
  auto state = JS_PromiseState(context, root);
  if (run.fault.empty() && state == JS_PROMISE_REJECTED)
    run.fault = "program_exception";
  if (run.fault.empty() && !run.rejections.empty())
    run.fault = "program_unhandled_rejection";
  const bool pending =
      run.calls.array.size() > input.GetArray("results")->array.size();
  if (run.fault.empty() && state != JS_PROMISE_FULFILLED && !pending)
    run.fault = "program_unresolved_promise";
  if (run.fault.empty()) {
    Set(&response, "status", String(pending ? "suspended" : "completed"));
    Set(&response, "error", String(""));
    Set(&response, "calls", std::move(run.calls));
    Set(&response, "output", std::move(run.output));
  } else {
    Set(&response, "error", String(run.fault));
  }
  for (const auto& promise : run.promises) {
    JS_FreeValue(context, promise.resolve);
    JS_FreeValue(context, promise.reject);
  }
  JS_SetHostPromiseRejectionTracker(runtime, nullptr, nullptr);
  for (const auto rejection : run.rejections) JS_FreeValue(context, rejection);
  JS_FreeValue(context, run.tail);
  JS_FreeValue(context, run.then);
  JS_FreeValue(context, root);
  JS_FreeContext(context);
  JS_FreeRuntime(runtime);
  return response;
}
}  // namespace q4t::server::detail
