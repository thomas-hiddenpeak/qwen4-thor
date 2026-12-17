// Reproduce the previous dispatch, including the real POST header parser.
#include <sys/socket.h>
#include <unistd.h>

#include <chrono>
#include <cstdio>
#include <filesystem>

#include "q4t/server/evals.h"
#include "q4t/server/http_request.h"
#include "src/server/object_protocol.h"

using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2 || std::filesystem::exists(argv[1])) return 1;
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(argv[1]);
  ObjectStore store(options);
  auto owner = [] {
    return StateAccess{"client:a", std::chrono::steady_clock::now() + 10s, {}};
  };
  auto post = [&](std::string label, const std::string& target,
                  const std::string& input, std::string key, int count) {
    int fd[2]{};
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, fd)) std::exit(2);
    const auto wire =
        "POST " + target + " HTTP/1.1\r\nHost: local\r\n" +
        (key.empty() ? "" : "Idempotency-Key: " + key + "\r\n") +
        "X-Stainless-Retry-Count: " + std::to_string(count) +
        "\r\nContent-Type: application/json\r\nContent-Length: " +
        std::to_string(input.size()) + "\r\n\r\n" + input;
    if (send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) !=
        static_cast<ssize_t>(wire.size()))
      std::exit(3);
    shutdown(fd[0], SHUT_WR);
    std::string method, path, body;
    HttpRequestHeaders headers;
    const bool ok = ReadHttpRequest(fd[1], &method, &path, &body, 3000, nullptr,
                                    nullptr, &headers);
    close(fd[1]);
    close(fd[0]);
    if (!ok || path != target || input != body || method != "POST") std::exit(4);
#ifdef Q4T_RECEIPT_OPTIONS
    auto row = HandleEval(store, owner(), method, path, body, nullptr, {},
                          nullptr, {headers.stored_write_key,
                                    headers.sdk_retry_count != 0});
#else
    auto row = HandleEval(store, owner(), method, path, body);
#endif
    auto record = Object({{"case", String(label)},
                          {"key_parsed", Boolean(!headers.stored_write_key.empty())},
                          {"retry", Number(headers.sdk_retry_count)},
                          {"id", String(row.value.GetString("id"))},
                          {"status", Number(row.http_status)},
                          {"code", String(row.code)}});
    std::puts(OutputJson(record).c_str());
    return row.value.GetString("id");
  };
  const std::string defs = "/v1/evals";
  const std::string definition =
      R"({"data_source_config":{"type":"logs"},"testing_criteria":[]})";
  const std::string data =
      R"({"data_source":{"type":"jsonl","source":{"type":"file_content","content":[{"item":{},"sample":{"output_text":"1"}}]}}})";
  auto lookup = [](const auto& request) {
    return R"({"q4t_replay_only":true,)" + request.substr(1);
  };
  const auto id = post("create", defs, definition, "definition", 0);
  if (id.empty()) return 5;
  post("create-retry", defs, definition, "definition", 1);
  post("create-lookup", defs, lookup(definition), "definition", 0);
  post("create-unkeyed", defs, definition, "", 1);
  const auto edit = defs + "/" + id;
  post("original-name", edit, R"({"name":"first"})", "edit", 0);
  post("latest-name", edit, R"({"name":"second"})", "next", 0);
  post("edit-retry", edit, R"({"name":"first"})", "edit", 1);
  const auto runs = edit + "/runs";
  post("run", runs, data, "run", 0);
  post("run-retry", runs, data, "run", 1);
  post("run-lookup", runs, lookup(data), "run", 0);
  post("run-cross-operation", runs, data, "edit", 0);
  post("run-unkeyed", runs, data, "", 1);
  auto read = [&](const auto& path) {
    return HandleEval(store, owner(), "GET", path, "").value;
  };
  auto end = Object({
      {"definitions", Number(read(defs).GetArray("data")->array.size())},
      {"runs", Number(read(runs).GetArray("data")->array.size())},
      {"name", String(read(edit).GetString("name"))}});
  std::puts(OutputJson(end).c_str());
}
