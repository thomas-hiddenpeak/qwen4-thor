// Exercise the production workspace transaction on a private Thor object store.
#include <chrono>
#include <ctime>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>

#include "../../../src/server/object_protocol.h"
#include "../../../src/server/program_shell.h"
#include "q4t/server/containers.h"
#include "q4t/server/object_store.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/tool_result_schema.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;

void Require(bool condition, const std::string& reason) {
  if (!condition) throw std::runtime_error(reason);
}

Json Value(ObjectReply reply) {
  Require(reply.ok(), reply.code + " " + reply.message);
  return std::move(reply.value);
}

int Probe(const std::string& mode, const std::string& dir,
          const std::string& source, int64_t expires) {
  std::ifstream in(source);
  Json intent;
  const std::string bytes{std::istreambuf_iterator<char>(in), {}};
  Require(q4t::io::ParseJson(bytes, &intent, true).ok(), "Invalid intent");
  ObjectStoreOptions options;
  options.directory = dir;
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  const StateAccess access{
      "client:owner-loss",
      std::chrono::steady_clock::now() + std::chrono::seconds(20),
      {}};
  const auto id = intent.GetString("id");
  const auto container = intent.GetString("container_id");
  const auto files = "/v1/containers/" + container + "/files";
  if (mode == "writer")
    Value(OpenProgramShellContainer(objects, access,
                                    Object({{"type", String("auto")}}),
                                    container, expires));
  ProgramWorkspaceClaim claim;
  auto acquired =
      ClaimProgramWorkspace(objects, access, intent, expires, &claim);
  if (mode == "busy") {
    Require(acquired.http_status == 409 &&
                acquired.code == "program_python_in_progress",
            "Expected the existing claim to fence concurrent execution");
    const auto record = Value(ReadProgramPython(objects, access, id));
    const auto& data = *record.Find("data");
    const auto listed =
        Value(HandleContainers(objects, access, "GET", files, ""));
    const auto independent = Value(
        ExecuteContainerPython(objects, access, container, "print(6 * 7)"));
    auto foreign = access;
    foreign.scope = "client:second";
    const auto other = ReadProgramPython(objects, foreign, id);
    Require(listed.GetArray("data")->array.empty() &&
                independent.GetString("logs") == "42\n" &&
                data.GetString("state") == "running" &&
                other.http_status == 404,
            "Uncommitted state changed");
    std::cout << OutputJson(
                     Object({{"status", Number(acquired.http_status)},
                             {"code", String(acquired.code)},
                             {"files", Number(0)},
                             {"independent_logs", *independent.Find("logs")},
                             {"foreign_status", Number(other.http_status)},
                             {"claim_until", *data.Find("claim_until")}}))
              << '\n';
    return 0;
  }
  Value(std::move(acquired));
  Require(!claim.replay.IsObject(), "Unexpected committed result");
  if (mode == "writer") {
    std::cout << OutputJson(Object(
                     {{"child", String(id)},
                      {"container", String(container)},
                      {"revision", Number(claim.write.expected_revision)},
                      {"claim_until", *claim.write.data.Find("claim_until")}}))
              << std::endl;
  }
  auto result = Value(ExecuteContainerPython(
      objects, access, container, intent.GetString("code"), &claim.write));
  Require(mode == "retry",
          "First worker completed before the controlled owner exit");
  ProgramWorkspaceClaim replay;
  Value(ClaimProgramWorkspace(objects, access, intent, expires, &replay));
  const auto listed =
      Value(HandleContainers(objects, access, "GET", files, ""));
  Require(replay.replay.GetString("logs") == "X\n" &&
              result.GetString("logs") == "X\n" &&
              listed.GetArray("data")->array.size() == 1,
          "Retry or replay changed the file");
  const auto& file = listed.GetArray("data")->array.front();
  const auto content = Value(ExecuteContainerPython(
      objects, access, container,
      "print(repr(open('/mnt/data/runs.txt', 'rb').read()))"));
  Require(content.GetString("logs") == "b'X'\n", "Unexpected committed bytes");
  std::cout << OutputJson(
                   Object({{"child", String(id)},
                           {"container", String(container)},
                           {"revision", Number(claim.write.expected_revision)},
                           {"read_bytes_repr", *content.Find("logs")},
                           {"logs", *result.Find("logs")},
                           {"replayed_logs", *replay.replay.Find("logs")},
                           {"path", *file.Find("path")}}))
            << '\n';
  return 0;
}
}  // namespace

int main(int argc, char** argv) {
  for (auto entry :
       {q4t::server::MaybeRunObjectWorker, q4t::server::MaybeRunProgramWorker,
        q4t::server::MaybeRunToolResultWorker}) {
    const int result = entry(argc, argv);
    if (result >= 0) return result;
  }
  try {
    if (argc != 5)
      throw std::runtime_error(
          "Expected mode, private state, intent and expiry");
    return Probe(argv[1], argv[2], argv[3], std::stoll(argv[4]));
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
