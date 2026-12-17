// Compare one original POST and one explicit SDK retry through the native parser.
#include <sys/socket.h>
#include <unistd.h>
#include <chrono>
#include <cstdio>
#include <filesystem>

#include "q4t/server/files_http.h"
#include "q4t/server/http_connection.h"
#include "q4t/server/http_response.h"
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
  auto post = [&](std::string label, std::string path, std::string body,
                  std::string type, int retry) {
    int fd[2]{};
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, fd)) std::exit(2);
    const auto wire =
        "POST " + path + " HTTP/1.1\r\nHost: local\r\nIdempotency-Key: " +
        label + "\r\nX-Stainless-Retry-Count: " + std::to_string(retry) +
        "\r\nContent-Type: " + type + "\r\nContent-Length: " +
        std::to_string(body.size()) + "\r\n\r\n" + body;
    if (send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) !=
        static_cast<ssize_t>(wire.size())) std::exit(3);
    HttpRequestHeaders headers;
    HttpBodyStream stream;
    std::string method, target, content;
    FileHttpRequest request(store, {"local:anonymous",
        std::chrono::steady_clock::now() + 10s, {}});
    auto admit = [&] {
      auto reply = request.Prepare(method, target, headers.content_type, &stream,
                                   headers.accept
#ifdef Q4T_RECEIPT_OPTIONS
                                   , headers.stored_write_key, headers.sdk_retry_count != 0
#endif
      );
      if (!reply.ok()) std::fprintf(stderr, "%s\n", reply.code.c_str());
      return reply.ok();
    };
    int failure = 400;
    if (!ReadHttpRequest(fd[1], &method, &target, &content, 3000, nullptr,
                         &failure, &headers, admit, {}, nullptr, {}, &stream))
      std::exit(4);
    request.Serve(fd[1]);
    close(fd[1]);
    char bytes[8192];
    std::string response;
    ssize_t count;
    while ((count = read(fd[0], bytes, sizeof(bytes))) > 0) response.append(bytes, count);
    close(fd[0]);
    Json result;
    auto i = response.find("\r\n\r\n");
    if (i == std::string::npos || response.find(" 200 ") == std::string::npos ||
        !q4t::io::ParseJson(response.substr(i + 4), &result, true) ||
        result.GetString("id").empty()) {
      std::fprintf(stderr, "%s\n", response.c_str());
      std::exit(5);
    }
    auto entry = Object({{"operation", String(label)},
                         {"retry", Number(headers.sdk_retry_count)},
                         {"key_parsed", Boolean(!headers.stored_write_key.empty())},
                         {"resource", result}});
    std::puts(OutputJson(entry).c_str());
    return result.GetString("id");
  };
  const std::string mime = "multipart/form-data; boundary=b";
  const std::string file =
      "--b\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nuser_data"
      "\r\n--b\r\nContent-Disposition: form-data; name=\"file\"; filename=\"release.txt\""
      "\r\nContent-Type: text/plain\r\n\r\nrev794\r\n--b--\r\n";
  const std::string create =
      R"({"bytes":6,"filename":"release.txt","mime_type":"text/plain","purpose":"user_data"})";
  const std::string part =
      "--b\r\nContent-Disposition: form-data; name=\"data\"; filename=\"blob\""
      "\r\n\r\nrev794\r\n--b--\r\n";
  for (int i : {0, 1}) post("file", "/v1/files", file, mime, i);
  const auto upload = post("upload", "/v1/uploads", create, "application/json", 0);
  post("upload", "/v1/uploads", create, "application/json", 1);
  for (int i : {0, 1}) post("part", "/v1/uploads/" + upload + "/parts", part, mime, i);
}
