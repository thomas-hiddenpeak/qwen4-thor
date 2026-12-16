// Link this driver separately for each set of headers and libraries.
// Use only a private, empty directory and the same state across processes.
#include <fstream>
#include "q4t/server/tool_result_schema.h"

#include "tests/server_responses_program_test.cpp"

namespace {
constexpr auto kCode =
    "const r = await tools.read({n:7}); text(typeof file + ':' + r.value);";

bool Save(const std::string& path, const Json& history) {
  std::ofstream out(path);
  out << OutputJson(history);
  out.close();
  return out.good();
}
}  // namespace

int main(int argc, char** argv) {
  using namespace q4t::server;
  if (int s = MaybeRunProgramWorker(argc, argv); s >= 0) return s;
  if (int s = MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  if (int s = MaybeRunToolResultWorker(argc, argv); s >= 0) return s;
  if (argc != 4) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  StateCipher cipher(objects);
  const std::string path = argv[2], mode = argv[3];
  Json out;
  if (mode == "start") {
    auto history = Array({Create(cipher, kCode)});
    if (!Ok(Run(cipher, history, &out)) || out.array.size() != 1) return 1;
    auto& call = out.array.front();
    if (call.GetString("type") != "function_call" ||
        call.GetString("name") != "read" ||
        Parse(call.GetString("arguments")).GetInt("n") != 7 ||
        call.GetString("call_id").empty() || !call.Find("caller") ||
        call.Find("caller")->GetString("caller_id") !=
            history.array.front().GetString("call_id"))
      return 1;
    history.array.push_back(call);
    if (!Save(path, history)) return 2;
    std::puts("pending read n=7 calls=1");
    return 0;
  }
  std::ifstream in(path);
  if (!in) return 2;
  auto history = Parse(std::string(std::istreambuf_iterator<char>(in), {}));
  if (history.array.size() != (mode == "replay" ? 4 : 2)) return 2;
  auto reply = Run(cipher, history, &out);
  if (!out.array.empty()) return 1;
  if (mode == "reject") {
    if (reply.http_status != 400 || reply.code != "invalid_program_state")
      return 1;
    std::puts("400 invalid_program_state emitted=0");
    return 0;
  }
  if (!Ok(reply)) return 1;
  if (mode == "replay") {
    std::puts("complete emitted=0");
    return 0;
  }
  if (mode != "v1" && mode != "v2") return 2;
  auto& call = history.array[1];
  auto failed = history;
  failed.array.push_back(Result(call, String(R"({"value":"42"})")));
  reply = Run(cipher, failed, &out);
  if (reply.http_status != 400 || reply.code != "invalid_tool_output" ||
      !out.array.empty())
    return 1;
  history.array.push_back(Result(call, String(R"({"value":42})")));
  if (!Ok(Run(cipher, history, &out)) || out.array.size() != 1) return 1;
  auto& result = out.array.front();
  if (result.GetString("type") != "program_output" ||
      result.GetString("status") != "completed" ||
      result.GetString("call_id") != history.array[0].GetString("call_id") ||
      result.GetString("result") !=
          (mode == "v1" ? "undefined:42" : "function:42"))
    return 1;
  history.array.push_back(result);
  if (!Save(path + ".done", history)) return 2;
  std::printf("pending emitted=0 invalid=400 final=%s calls=0\n",
              result.GetString("result").c_str());
  return 0;
}
