// Drives production container operations on a fresh tenant-scoped Thor store.
#include <chrono>
#include <fstream>
#include <iostream>
#include <memory>
#include <source_location>
#include <stdexcept>

#include "object_protocol.h"
#include "q4t/server/containers.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/skill_worker.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
Json Value(const ObjectReply& r,
           std::source_location at = std::source_location::current()) {
  if (!r.ok())
    throw std::runtime_error(std::to_string(at.line()) + " " + r.code + " " +
                             r.message);
  return r.value;
}
Json StatusRow(const ObjectReply& r) {
  return Object({{"status", Number(r.http_status)},
                 {"code", String(r.code)},
                 {"unknown", Boolean(r.commit_unknown)}});
}
Json Commands(std::initializer_list<const char*> inputs) {
  auto commands = Array();
  for (auto line : inputs) commands.array.push_back(String(line));
  return commands;
}
Json Measure(const char* directory, const std::string& spec, bool missing) {
  ObjectStoreOptions config;
  config.directory = directory;
  auto controller = std::make_unique<ObjectStore>(config);
  auto& objects = *controller;
  StateAccess owner{"client:project-a", Clock::now() + 55s, {}};
  StateAccess other{"client:project-b", owner.deadline, {}};
  auto created =
      Value(HandleContainers(objects, owner, "POST", "/v1/containers", spec));
  const auto id = created.GetString("id");
  auto run = [&](const Json& commands, size_t chars = 65536) {
    return ExecuteContainerShell(objects, owner, id, commands, chars);
  };
  auto result = Object();
  if (missing) {
    Set(&result, "shell", StatusRow(run(Commands({"printf never"}))));
    Set(&result, "healthy_python",
        Value(ExecuteContainerPython(objects, owner, id, "print(6 * 7)"))
                    .GetString("logs") == "42\n"
            ? Boolean(true)
            : Boolean(false));
    return result;
  }
  auto python = [&](std::string_view code) {
    return Value(ExecuteContainerPython(objects, owner, id, code));
  };
  Set(&result, "seed",
      python("from pathlib import Path\n"
             "Path('input').write_text('one\\ntwo\\n')\n"
             "Path('raw').write_bytes(bytes([0, 255, 128, 65]))"));
  auto observed = Array();
  auto first = ExecuteContainerShell(
      objects, owner, id,
      Commands(
          {"cat input | wc -l; printf warning >&2; exit 3",
           "mkdir -p nested; cat raw > nested/copy; printf '上海🚀' > answer",
           "cat /mnt/skills/visit/note.txt",
           "printf changed > /mnt/skills/visit/note.txt",
           "printf before; printf again > /mnt/skills/visit/note.txt; printf "
           "after",
           "cat /mnt/skills/visit/note.txt"}),
      65536, [&](const Json& row) {
        observed.array.push_back(row);
        return true;
      });
  if (!first.ok())
    std::cerr << "Observed before failure: " << OutputJson(observed) << "\n";
  Set(&result, "first", Value(first));
  Set(&result, "observed", std::move(observed));
  Set(&result, "python_read",
      python("from pathlib import Path\n"
             "print(Path('nested/copy').read_bytes().hex())\n"
             "print(Path('answer').read_text())"));
  Set(&result, "update",
      Value(run(Commands({"printf replacement > answer; rm nested/copy"}))));
  Set(&result, "unicode_budget",
      Value(run(Commands({"printf '上🚀'; printf '海📄' >&2", "printf hidden"}),
                3)));
  Set(&result, "empty_budget",
      Value(run(Commands({"printf hidden; exit 9"}), 0)));
  size_t seen = 0;
  auto stop = ExecuteContainerShell(
      objects, owner, id,
      Commands({"printf abandoned > uncommitted; printf started", "sleep 4"}),
      200, [&](const Json&) {
        ++seen;
        return false;
      });
  Set(&result, "cancel", StatusRow(stop));
  Set(&result, "cancel_frames", Number(seen));
  auto limited = owner;
  limited.deadline = Clock::now() + 1700ms;
  auto timeout_seen = Array();
  const auto timed = ExecuteContainerShell(
      objects, limited, id,
      Commands({"printf deadline > uncommitted; printf ready", "sleep 5"}), 200,
      [&](const Json& value) {
        timeout_seen.array.push_back(value);
        return true;
      });
  Set(&result, "expired", StatusRow(timed));
  Set(&result, "expired_frames", std::move(timeout_seen));
  size_t foreign_seen = 0;
  const auto denied = ExecuteContainerShell(
      objects, other, id, Commands({"cat answer"}), 20, [&](const Json&) {
        ++foreign_seen;
        return true;
      });
  Set(&result, "foreign", StatusRow(denied));
  Set(&result, "foreign_frames", Number(foreign_seen));
  Set(&result, "bad_commands", StatusRow(run(Array())));
  Set(&result, "after_interruptions",
      python("from pathlib import Path\n"
             "print(Path('answer').read_text(),Path('uncommitted').exists(),"
             "Path('nested/copy').exists())"));
  const auto files = "/v1/containers/" + id + "/files";
  auto conflict = ExecuteContainerShell(
      objects, owner, id, Commands({"printf discarded > lost; printf edit"}),
      20, [&](const Json&) {
        BinaryAccess access{owner.scope, owner.deadline, {}};
        BinaryStore binary(objects);
        BinaryStage upload;
        Value(binary.Begin(access, 512, 60, &upload));
        Value(binary.Append(access, &upload, "concurrent publication"));
        auto added = Value(HandleContainers(objects, owner, "POST", files, "",
                                            nullptr, &upload, "winner.txt"));
        Set(&result, "winning_file", std::move(added));
        return true;
      });
  Set(&result, "conflict", StatusRow(conflict));
  const auto network = Value(HandleContainers(
      objects, owner, "POST", "/v1/containers",
      R"({"name":"connected","network_policy":{"type":"allowlist","allowed_domains":["example.org"]}})"));
  const auto network_run =
      ExecuteContainerShell(objects, owner, network.GetString("id"),
                            Commands({"printf offline"}), 20);
  Set(&result, "network", StatusRow(network_run));
  controller.reset();
  ObjectStore reopened(config);
  Set(&result, "reopened",
      Value(ExecuteContainerPython(
          reopened, owner, id,
          "from pathlib import Path\nprint(Path('winner.txt').read_text(), "
          "Path('lost').exists(), Path('answer').read_text())")));
  return result;
}
}  // namespace
int main(int argc, char** argv) {
  for (auto worker :
       {MaybeRunObjectWorker, MaybeRunSkillWorker, MaybeRunProgramWorker}) {
    auto rc = worker(argc, argv);
    if (rc >= 0) return rc;
  }
  if (argc != 4) return 2;
  try {
    std::ifstream input(argv[2]);
    std::string config{std::istreambuf_iterator<char>(input), {}};
    std::cout << OutputJson(Measure(argv[1], config,
                                    std::string_view(argv[3]) == "unavailable"))
              << '\n';
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
