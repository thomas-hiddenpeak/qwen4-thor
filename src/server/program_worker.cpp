#include "q4t/server/program_worker.h"

#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "eval_meteor.h"
#include "object_protocol.h"
#include "program_vm.h"
#include "native_python.h"
#include "native_shell.h"
#include "q4t/server/shell_network.h"
#include "q4t/server/completion_response.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/request_json.h"

namespace q4t::server {
namespace {
using namespace object_detail;
using Clock = std::chrono::steady_clock;
constexpr size_t kWorkspaceBytes = 32 * 1024 * 1024;
constexpr size_t kInputBytes = 8 * 1024 * 1024;
constexpr size_t kOutputBytes = 10 * 1024 * 1024;
ObjectReply Failure(GrammarFailure failure) {
  if (failure == GrammarFailure::kCancelled)
    return Error(499, "request_cancelled", "Program execution cancelled");
  if (failure == GrammarFailure::kTimeout)
    return Error(408, "request_deadline_exceeded", "Program execution expired");
  return Error(503,
               failure == GrammarFailure::kResource
                   ? "program_execution_capacity"
                   : "program_execution_unavailable",
               "Program executor unavailable");
}
enum class Program { kJavaScript, kPython, kMeteor, kShell };

bool AcceptShellCommand(const Json& row, size_t* remaining, bool timeout) {
  const auto* out = row.Find("stdout");
  const auto* err = row.Find("stderr");
  const auto* outcome = row.Find("outcome");
  if (!row.IsObject() || row.object.size() != 3 || !out || !out->IsString() ||
      !err || !err->IsString() || !outcome || !outcome->IsObject() ||
      (!timeout && outcome->GetString("type") == "timeout"))
    return false;
  const auto* code = outcome->Find("exit_code");
  const auto exit_code = outcome->GetInt("exit_code", -1);
  const size_t used = Utf8Characters(out->str) + Utf8Characters(err->str);
  const bool timed_out = outcome->GetString("type") == "timeout";
  const bool valid_exit =
      outcome->GetString("type") == "exit" && outcome->object.size() == 2 &&
      code && code->IsNumber() && exit_code >= 0 && exit_code <= 255 &&
      code->number == static_cast<double>(exit_code);
  if ((!valid_exit && !(timed_out && outcome->object.size() == 1)) ||
      used > *remaining)
    return false;
  *remaining -= used;
  return true;
}

ObjectReply Execute(const io::Json& input, const BinaryAccess& access,
                    GrammarControl control, Program kind,
                    const detail::ProgramFrameSink& progress = {},
                    const std::function<bool(size_t, const Json&)>& delta = {},
                    const ShellResourceReader& read_resource = {}) {
  const bool workspace = kind != Program::kJavaScript;
  const bool shell = kind == Program::kShell;
  const bool meteor = kind == Program::kMeteor;
  const char* entry = workspace ? "--hosted-python-worker" : "--program-worker";
  if (shell)
    entry = "--hosted-shell-worker";
  else if (progress)
    entry = "--chatkit-action-worker";
  if (meteor) entry = "--eval-meteor-worker";
  const auto input_limit = workspace ? kWorkspaceBytes : kInputBytes;
  const auto output_limit = workspace ? kWorkspaceBytes : kOutputBytes;
  const auto bytes = OutputJson(input);
  if (bytes.size() > input_limit) return Failure(GrammarFailure::kResource);
  control.domain = IsolatedWorkerDomain::kPrograms;
  control.address_space_bytes =
      std::min<uint64_t>(control.address_space_bytes, 1024ULL * 1024 * 1024);
  control.compile_deadline =
      std::min({control.compile_deadline, access.deadline,
                Clock::now() + std::chrono::seconds(workspace ? 10 : 2)});
  const auto cancelled = control.cancelled;
  control.cancelled = [&] {
    return (cancelled && cancelled()) ||
           (access.cancelled && access.cancelled());
  };
  if (control.cancelled()) return Failure(GrammarFailure::kCancelled);
  GrammarFailure failure;
  std::unique_ptr<detail::GrammarProcess> worker;
  if (!detail::GrammarProcess::Start(entry, control, &worker, &failure))
    return Failure(failure);
  uint64_t size = bytes.size();
  if (!worker->Transfer(&size, sizeof(size), true, control.compile_deadline,
                        control.cancelled) ||
      !worker->Transfer(const_cast<char*>(bytes.data()), size, true,
                        control.compile_deadline, control.cancelled))
    return Failure(worker->Failure());
  Json commands = Array();
  size_t remaining = shell ? input.GetInt("output_characters") : 0;
  const size_t per_command = shell ? input.GetInt("per_command", remaining) : 0;
  size_t command_left = std::min(remaining, per_command);
  std::string stdout_text, stderr_text;
  if (shell || progress) {
    // A zero length ends the provisional frames. CollectOutput still verifies
    // EOF and normal exit before exposing the final program response.
    size_t stream_bytes = 0;
    unsigned resource_reads = 0;
    auto command_started = Clock::now();
    for (unsigned count = 0;; ++count) {
      uint32_t length = 0;
      if (!worker->Transfer(&length, sizeof(length), false,
                            control.compile_deadline, control.cancelled))
        return Failure(worker->Failure());
      if (length == 0) break;
      if (shell) {
        if (length > (1 << 20) || count >= 512 ||
            commands.array.size() >= input.GetArray("commands")->array.size() ||
            stream_bytes + length > (2 << 20))
          return Failure(GrammarFailure::kWorker);
      } else if (length > detail::kMaxActionFrameBytes ||
                 length > detail::kMaxActionStreamBytes - stream_bytes ||
                 count >= detail::kMaxActionProgressFrames)
        return Error(502, "chatkit_action_invalid_result",
                     "The workflow exceeded its streaming limit");
      stream_bytes += length;
      std::string encoded(length, '\0');
      if (!worker->Transfer(encoded.data(), length, false,
                            control.compile_deadline, control.cancelled))
        return Failure(worker->Failure());
      Json frame;
      auto limits = kApplicationJsonLimits;
      if (shell) limits.max_string_bytes = 4 * 65536;
      if (!io::ParseJson(encoded, &frame, true, limits)) {
        if (shell) return Failure(GrammarFailure::kWorker);
        return Error(502, "chatkit_action_invalid_result",
                     "The workflow returned an invalid streaming frame");
      }
      if (shell && frame.GetString("type") == "resource_read") {
        if (!read_resource || ++resource_reads > kShellResourceReads)
          return Error(403, "shell_resource_denied",
                       "Shell read is not permitted");
        auto deadline = control.compile_deadline;
        if (input.Has("timeout_ms"))
          deadline = std::min(
              deadline, command_started + std::chrono::milliseconds(
                                              input.GetInt("timeout_ms")));
        auto read = read_resource(frame, deadline);
        if (!read.ok()) return read;
        if (!read.value.IsString() ||
            read.value.str.size() > kShellResourceBytes)
          return Failure(GrammarFailure::kWorker);
        uint32_t size = read.value.str.size();
        if (!worker->Transfer(&size, sizeof(size), true, deadline,
                              control.cancelled) ||
            (size && !worker->Transfer(read.value.str.data(), size, true,
                                       deadline, control.cancelled)))
          return Failure(worker->Failure());
        continue;
      }
      if (shell) {
        if (frame.Has("index")) {
          const auto* id = frame.Find("index");
          const auto* out = frame.Find("stdout");
          const auto* err = frame.Find("stderr");
          if (!delta || !id->IsNumber() ||
              id->number != commands.array.size() || frame.object.size() != 3 ||
              !out || !out->IsString() || !err || !err->IsString() ||
              (out->str.empty() && err->str.empty()))
            return Failure(GrammarFailure::kWorker);
          const size_t used =
              Utf8Characters(out->str) + Utf8Characters(err->str);
          if (used > command_left) return Failure(GrammarFailure::kWorker);
          command_left -= used;
          stdout_text += out->str;
          stderr_text += err->str;
          auto part = Object();
          if (!out->str.empty()) Set(&part, "stdout", *out);
          if (!err->str.empty()) Set(&part, "stderr", *err);
          if (!delta(commands.array.size(), part))
            return Failure(GrammarFailure::kCancelled);
        } else {
          if (!AcceptShellCommand(frame, &remaining, input.Has("timeout_ms")) ||
              (delta && (stdout_text != frame.GetString("stdout") ||
                         stderr_text != frame.GetString("stderr"))) ||
              Utf8Characters(frame.GetString("stdout")) +
                      Utf8Characters(frame.GetString("stderr")) >
                  per_command)
            return Failure(GrammarFailure::kWorker);
          commands.array.push_back(frame);
          command_started = Clock::now();
          stdout_text.clear();
          stderr_text.clear();
          command_left = std::min(remaining, per_command);
        }
      } else {
        const bool component = frame.IsArray() && frame.array.size() == 2 &&
                               frame.array[0].IsString() &&
                               !frame.array[0].str.empty() &&
                               frame.array[1].IsObject();
        if (!frame.IsObject() && !component &&
            (!frame.IsString() ||
             frame.str.size() > detail::kMaxActionProgressBytes))
          return Error(502, "chatkit_action_invalid_result",
                       "The workflow returned an invalid streaming frame");
      }
      if (progress && (!shell || !frame.Has("index")) && !progress(frame))
        return Failure(GrammarFailure::kCancelled);
      uint8_t accepted = 1;
      if (!worker->Transfer(&accepted, sizeof(accepted), true,
                            control.compile_deadline, control.cancelled))
        return Failure(worker->Failure());
    }
  }
  std::string output;
  if (!worker->CollectOutput(&output, output_limit, control.compile_deadline,
                             control.cancelled))
    return Failure(worker->Failure());
  Json value;
  auto limits = kSchemaJsonLimits;
  limits.max_string_bytes = input_limit;
  limits.max_values = 512 * 1024;
  if (!io::ParseJson(output, &value, true, limits) || !value.IsObject())
    return Failure(GrammarFailure::kWorker);
  if (meteor) {
    const auto* over = value.Find("over_budget");
    const auto* score = value.Find("score");
    const auto* work = value.Find("work");
    if (!over || !over->IsBool() || !score || !work || !work->IsNumber() ||
        value.object.size() != 3 ||
        work->number != static_cast<double>(value.GetInt("work", -1)) ||
        work->number < 0 ||
        work->number > input.GetNumber("meteor_work_budget") ||
        (value.GetBool("over_budget")
             ? !score->IsNull()
             : !score->IsNumber() ||
                   !(score->number >= 0 && score->number <= 1)))
      return Failure(GrammarFailure::kWorker);
  } else if (shell) {
    if (!value.GetArray("files") || value.object.size() != 1 ||
        commands.array.size() != input.GetArray("commands")->array.size())
      return Failure(GrammarFailure::kWorker);
    Set(&value, "output", std::move(commands));
  } else if (workspace && input.Has("grader")) {
    const auto* score = value.Find("score");
    const auto* error = value.Find("error");
    if (!error || !error->IsBool() || !score || value.object.size() != 2 ||
        (value.GetBool("error") ? !score->IsNull() : !score->IsNumber()))
      return Failure(GrammarFailure::kWorker);
  } else if (workspace) {
    if (!value.GetArray("files") || !value.Find("logs") ||
        !value.Find("logs")->IsString() || !value.Find("error") ||
        !value.Find("error")->IsBool() || value.object.size() != 3)
      return Failure(GrammarFailure::kWorker);
  } else if (!value.GetArray("calls") || !value.GetArray("output") ||
             (value.GetString("status") != "completed" &&
              value.GetString("status") != "suspended" &&
              value.GetString("status") != "incomplete")) {
    return Failure(GrammarFailure::kWorker);
  }
  ObjectReply reply;
  reply.value = std::move(value);
  return reply;
}

}  // namespace

ObjectReply ExecuteProgramWorker(const io::Json& input,
                                 const BinaryAccess& access,
                                 GrammarControl control) {
  return Execute(input, access, std::move(control), Program::kJavaScript);
}

ObjectReply ExecuteActionWorker(const io::Json& input,
                                const BinaryAccess& access,
                                const detail::ProgramFrameSink& progress) {
  return Execute(input, access, {}, Program::kJavaScript, progress);
}

ObjectReply ExecutePythonWorker(const io::Json& input,
                                const BinaryAccess& access,
                                GrammarControl control) {
  return Execute(input, access, std::move(control), Program::kPython);
}

ObjectReply ExecuteShellWorker(
    const io::Json& input, const BinaryAccess& access,
    const detail::ProgramFrameSink& progress,
    const std::function<bool(size_t, const Json&)>& delta,
    const ShellResourceReader& read_resource) {
  const auto* cmds = input.GetArray("commands");
  const auto budget = input.GetInt("output_characters", -1);
  if (!cmds || cmds->array.empty() || cmds->array.size() > 64 ||
      !input.GetArray("files") || budget < 0 || budget > 65536 ||
      !std::ranges::all_of(cmds->array, [](const auto& cmd) {
        return cmd.IsString() && cmd.str.size() <= (64 << 10);
      }))
    return Error(400, "shell_action_invalid", "Invalid bounded shell action");
  auto request = input;
  Set(&request, "stream", Boolean(static_cast<bool>(delta)));
  return Execute(request, access, {}, Program::kShell, progress, delta,
                 read_resource);
}

ObjectReply ExecuteMeteorWorker(const io::Json& input,
                                const BinaryAccess& access) {
  return Execute(input, access, {}, Program::kMeteor);
}

int MaybeRunProgramWorker(int argc, char** argv) {
  if (argc < 2) return -1;
  const bool is_meteor = std::strcmp(argv[1], "--eval-meteor-worker") == 0;
  const bool python = std::strcmp(argv[1], "--hosted-python-worker") == 0;
  const bool shell = std::strcmp(argv[1], "--hosted-shell-worker") == 0;
  const bool action = std::strcmp(argv[1], "--chatkit-action-worker") == 0;
  if (!shell && !python && !is_meteor && !action &&
      std::strcmp(argv[1], "--program-worker"))
    return -1;
  if (!detail::EnterGrammarWorker(argc, argv)) return 2;
  try {
    uint64_t size = 0;
    if (!detail::WorkerTransfer(&size, sizeof(size), false) || !size ||
        size > (python || shell || is_meteor ? kWorkspaceBytes : kInputBytes))
      return 3;
    std::string bytes(size, '\0');
    if (!detail::WorkerTransfer(bytes.data(), bytes.size(), false)) return 3;
    if (shell) {
      std::string result;
      if (!detail::RunIsolatedShell(bytes, &result)) return 4;
      uint32_t end = 0;
      return detail::WorkerTransfer(&end, sizeof(end), true) &&
                     detail::WorkerTransfer(result.data(), result.size(), true)
                 ? 0
                 : 3;
    }
    if (is_meteor) {
      if (!detail::EnterNativeDocumentSandbox()) return 4;
      Json row;
      io::JsonParseLimits limits{4, 7, kWorkspaceBytes, true};
      if (!io::ParseJson(bytes, &row, true, limits)) return 3;
      const auto* text = row.Find("input");
      const auto* reference = row.Find("reference");
      const auto budget = row.GetInt("meteor_work_budget", -1);
      if (row.object.size() != 3 || !text || !text->IsString() ||
          !reference || !reference->IsString() || budget < 0)
        return 3;
      const auto grade = meteor::Grade(text->str, reference->str, budget);
      Json score;
      if (!grade.over_budget) {
        score.type = Json::Type::kNumber;
        score.number = grade.score;
      }
      auto result = OutputJson(Object({
          {"over_budget", Boolean(grade.over_budget)},
          {"score", score},
          {"work", Number(grade.work)}}));
      return detail::WorkerTransfer(result.data(), result.size(), true) ? 0 : 3;
    }
    if (python) {
      std::string result;
      if (!detail::RunIsolatedPython(bytes, &result)) return 4;
      return detail::WorkerTransfer(result.data(), result.size(), true) ? 0 : 3;
    }
    Json input;
    auto limits = kSchemaJsonLimits;
    limits.max_string_bytes = kInputBytes;
    limits.max_values = 512 * 1024;
    if (!io::ParseJson(bytes, &input, true, limits)) return 3;
    // Fix timezone before disabling filesystem access. No inherited host
    // environment, server descriptor or GPU allocation reaches the VM.
    if (setenv("TZ", "UTC0", 1) != 0) return 4;
    tzset();
    if (!detail::EnterNativeDocumentSandbox()) return 4;
    detail::ProgramFrameSink progress;
    if (action) {
      progress = [](const Json& frame) {
        auto encoded = OutputJson(frame);
        uint32_t size = static_cast<uint32_t>(encoded.size());
        uint8_t accepted = 0;
        return detail::WorkerTransfer(&size, sizeof(size), true) &&
               detail::WorkerTransfer(encoded.data(), size, true) &&
               detail::WorkerTransfer(&accepted, sizeof(accepted), false) &&
               accepted == 1;
      };
    }
    const auto output = OutputJson(detail::EvaluateProgram(input, progress));
    if (action) {
      uint32_t end = 0;
      if (!detail::WorkerTransfer(&end, sizeof(end), true)) return 3;
    }
    if (output.size() > kOutputBytes) return 3;
    return detail::WorkerTransfer(const_cast<char*>(output.data()),
                                  output.size(), true)
               ? 0
               : 3;
  } catch (...) {
    return 4;
  }
}
}  // namespace q4t::server
