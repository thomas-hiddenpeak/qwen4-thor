#include "native_shell.h"

#include <sys/resource.h>
#include <unistd.h>

#include <cstdio>
#include <algorithm>
#include <chrono>

#include "q4t/server/file_document_worker.h"
#include "q4t/server/grammar_process.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "responses_json.h"
#include "shell_workspace.h"

namespace q4t::server::detail {
namespace shell {
using namespace responses_detail;
namespace {
// Keep the disposable worker's existing OS ceiling. Additionally bound
// growth from this point, including parser, regex and output allocations.
// This only reads the worker's own mapping count before installing seccomp.
bool LimitGrowth() {
  FILE* stat = std::fopen("/proc/self/statm", "r");
  if (!stat) return false;
  unsigned long pages = 0;
  bool read = std::fscanf(stat, "%lu", &pages) == 1;
  std::fclose(stat);
  auto size = sysconf(_SC_PAGESIZE);
  rlimit limit{};
  constexpr rlim_t extra = 224 << 20;
  if (!read || !pages || size <= 0 || getrlimit(RLIMIT_AS, &limit) ||
      pages > (RLIM_INFINITY - extra) / static_cast<rlim_t>(size))
    return false;
  auto maximum = pages * static_cast<rlim_t>(size) + extra;
  if (limit.rlim_max <= maximum) return true;
  limit.rlim_max = maximum;
  limit.rlim_cur = std::min(limit.rlim_cur, maximum);
  return setrlimit(RLIMIT_AS, &limit) == 0;
}
void Send(const Json& value, size_t max = kOutput) {
  auto text = OutputJson(value);
  Require(!text.empty() && text.size() <= max);
  uint32_t n = text.size();
  Require(WorkerTransfer(&n, sizeof(n), true) &&
          WorkerTransfer(text.data(), n, true));
}
void Publish(const Json& value) {
  Send(value);
  uint8_t accepted = 0;
  Require(WorkerTransfer(&accepted, sizeof(accepted), false) && accepted == 1);
}
void Emit(size_t index, const Output& data) {
  Publish(Object({{"index", Number(index)},
                  {"stdout", String(std::string(data.out))},
                  {"stderr", String(std::string(data.err))}}));
}
}  // namespace

void Output::Merge(const Output& other) {
  Append(out, other.out);
  Append(err, other.err);
  code = other.code;
}
void Action::Check(size_t cost) {
  Require(cost <= 100000 - work);
  work += cost;
  const auto now = Clock::now();
  Require(now < end);
  if (now >= deadline) throw Expired{};
}
Text Action::Resource(View url, View auth) {
  Check();
  Require(resources);
  Send(Object({{"type", String("resource_read")},
               {"url", String(std::string(url))},
               {"authorization", String(std::string(auth))}}),
       12 << 10);
  uint32_t length;
  Require(WorkerTransfer(&length, sizeof(length), false) &&
          length <= (64 << 10));
  Text bytes(length, '\0');
  if (length) Require(WorkerTransfer(bytes.data(), length, false));
  return bytes;
}
// Count Unicode scalars across both streams in the same order as the parent.
// Do not expose substitutions, redirected output or intermediate pipeline data.
namespace {
Output Limit(Action& action, const Output& part) {
  auto take = [&](const Text& text) {
    auto normal = NormalizeUtf8(text);
    size_t n = 0;
    while (n < normal.size() && action.allowance) {
      Require(action.left > 0);
      --action.allowance;
      --action.left;
      ++n;
      while (n < normal.size() && (normal[n] & 0xc0) == 0x80) ++n;
    }
    normal.resize(n);
    return Text(normal);
  };
  // Non-streaming output and remaining stream tails consume stdout first.
  return {take(part.out), take(part.err)};
}
}  // namespace
void Action::Observe(const Output& part) {
  if (!stream || frames >= 384) {
    pending.Merge(part);
    return;
  }
  // Only ASCII prefixes are final before the command completes. After the
  // first non-ASCII byte hold back that channel, preserving its byte order.
  auto prefix = [](const Text& text, Text& delayed) {
    size_t count = 0;
    if (delayed.empty())
      while (count < text.size() &&
             static_cast<unsigned char>(text[count]) < 128)
        ++count;
    Append(delayed, View(text).substr(count));
    return text.substr(0, count);
  };
  auto row = Limit(
      *this, {prefix(part.out, pending.out), prefix(part.err, pending.err)});
  if (row.out.empty() && row.err.empty()) return;
  sent.Merge(row);
  Emit(index, row);
  ++frames;
}
void Action::Finish(int code, bool timeout) {
  auto tail = Limit(*this, pending);
  sent.Merge(tail);
  if (stream && (!tail.out.empty() || !tail.err.empty())) Emit(index, tail);
  Json outcome =
      timeout ? Object({{"type", String("timeout")}})
              : Object({{"type", String("exit")}, {"exit_code", Number(code)}});
  Publish(Object({{"stdout", String(std::string(sent.out))},
                  {"stderr", String(std::string(sent.err))},
                  {"outcome", std::move(outcome)}}));
  pending = {};
  sent = {};
  ++index;
}

std::string Evaluate(const Json& request) {
  auto* files = request.GetArray("files");
  auto* commands = request.GetArray("commands");
  int64_t limit = request.GetInt("output_characters", -1);
  const auto* env = request.Find("resource_env");
  int64_t timeout = request.GetInt("timeout_ms", 0);
  Require(files && commands && !commands->array.empty() &&
          commands->array.size() <= 64 && limit >= 0 && limit <= 65536 &&
          timeout >= 0 && (!env || env->IsObject()));
  auto end = Clock::now() + std::chrono::seconds(10);
  Action action{Workspace(*files),
                end,
                end,
                env != nullptr,
                request.GetBool("stream"),
                static_cast<size_t>(limit),
                0,
                0,
                0,
                0,
                0,
                {},
                {}};
  bool expired = false;
  for (const auto& command : commands->array) {
    Require(command.IsString() && command.str.size() <= 65536 &&
            command.str.find('\0') == Text::npos);
    State state;
    if (env)
      for (const auto& [key, value] : env->object) {
        Require(value.IsString());
        state.vars.emplace(key, value.str);
      }
    state.Initialize();
    auto max = request.GetInt("per_command", action.left);
    Require(max >= 0);
    action.allowance = static_cast<size_t>(max);
    action.deadline =
        timeout > 0 && timeout < 10000
            ? std::min(end, Clock::now() + std::chrono::milliseconds(timeout))
            : end;
    action.commands = action.work = 0;
    bool timed_out = false;
    int code = 0;
    try {
      code = Run(action, state, command.str);
      action.Check(0);
    } catch (const Expired&) {
      expired = timed_out = true;
      action.Observe({"", "bash: execution aborted\n", 1});
    }
    action.Finish(code, timed_out);
  }
  return OutputJson(
      Object({{"files", expired ? Array() : action.fs.Changes()}}));
}
}  // namespace shell

bool HostedShellAvailable() { return true; }

bool RunIsolatedShell(std::string_view request, std::string* result) {
  if (!shell::LimitGrowth() || !EnterNativeDocumentSandbox()) return false;
  try {
    io::Json json;
    io::JsonParseLimits limits{16, 65536, 32 << 20, true};
    if (!io::ParseJson(std::string(request), &json, true, limits)) return false;
    shell::LiveMemory memory;
    *result = shell::Evaluate(json);
    if (memory.used() != 0 || memory.exhausted()) return false;
    return !result->empty() && result->size() <= (32 << 20);
  } catch (...) {
    return false;
  }
}
}  // namespace q4t::server::detail
