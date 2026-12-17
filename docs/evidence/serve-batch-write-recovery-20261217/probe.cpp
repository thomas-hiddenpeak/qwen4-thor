// Reproduce the previous dispatch, including the real POST header parser.
#include <sys/socket.h>
#include <unistd.h>

#include <chrono>
#include <cstdio>
#include <filesystem>

#include <atomic>
#include <thread>

#include "q4t/server/batch_api.h"
#include "q4t/server/files.h"
#include "q4t/server/http_connection.h"
#include "q4t/server/http_response.h"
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
  ClientAdmission local;
  const auto client = local.Authenticate("", "");
  auto owner = [] {
    return BinaryAccess{"local:anonymous",
                        std::chrono::steady_clock::now() + 10s, {}};
  };
  FileUpload upload(store, owner(), "multipart/form-data; boundary=b");
  const auto wire =
      "--b\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nbatch"
      "\r\n--b\r\nContent-Disposition: form-data; name=\"file\"; "
      "filename=\"input.jsonl\"\r\n\r\n"
      R"({"custom_id":"read","method":"POST","url":"/v1/responses",)"
      R"("body":{"model":"fixture","input":"Read project record 42","max_output_tokens":16}})"
      "\n\r\n--b--\r\n";
  if (!upload.Feed(wire, owner().deadline).ok()) return 5;
  auto source = upload.Finish();
  if (!source.ok()) return 6;
  const auto file = source.value.GetString("id");
  ChatPlanConfig config;
  config.model = "fixture";
  std::atomic<int> calls{0};
  BatchJobs jobs(store, local, config, {},
                 [&](const auto&, const auto&, const auto&, const auto& who,
                     auto& permit, const auto& control, auto rate) {
    return ExecuteBatchEndpoint(
        control->id(), who, permit, control, [&] {
          ++calls;
          detail::SendSimple(-1, 200, "OK",
              R"({"object":"response","output":[],"usage":{"input_tokens":4,"output_tokens":2,"total_tokens":6}})",
              "application/json");
        }, std::move(rate));
  });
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
    auto row = HandleBatchRequest(store, &jobs, method, path, body, client,
                                  owner()
#ifdef Q4T_RECEIPT_OPTIONS
                                  , headers.sdk_retry_count != 0,
                                  headers.stored_write_key
#endif
    );
    auto record = Object({{"case", String(label)},
                          {"key_parsed", Boolean(!headers.stored_write_key.empty())},
                          {"retry", Number(headers.sdk_retry_count)},
                          {"id", String(row.value.GetString("id"))},
                          {"status", Number(row.http_status)},
                          {"code", String(row.code)}});
    std::puts(OutputJson(record).c_str());
    for (int i = 0; i < 5000 && jobs.Health().owned; ++i)
      std::this_thread::sleep_for(1ms);
    if (jobs.Health().owned) std::exit(7);
  };
  const auto body = OutputJson(Object({{"input_file_id", String(file)},
                                      {"endpoint", String("/v1/responses")},
                                      {"completion_window", String("24h")}}));
  const auto lookup = std::string(body).insert(1, R"("q4t_replay_only":true,)");
  const std::string root = "/v1/batches";
  post("create", root, body, "job", 0);
  post("retry", root, body, "job", 1);
  post("lookup", root, lookup, "job", 0);
  post("no-key", root, body, "", 1);
  post("new-key", root, body, "another", 1);
  post("conflict", root, std::string(body).insert(1, R"("metadata":{},)"),
       "job", 0);
  const auto list = BatchState(store).List(owner(), Object());
  if (!list.ok()) return 8;
  const auto& rows = list.value.GetArray("data")->array;
  for (const auto& item : rows)
    if (item.GetString("status") != "completed" ||
        item.Find("request_counts")->GetInt("completed") != 1)
      return 9;
  std::puts(OutputJson(Object({{"batches", Number(rows.size())},
                               {"calls", Number(calls.load())}})).c_str());
}
