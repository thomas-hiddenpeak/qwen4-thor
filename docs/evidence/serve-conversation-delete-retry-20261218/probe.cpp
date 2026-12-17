#include "q4t/server/conversation_api.h"
#include "q4t/server/http_request.h"

#include <sys/socket.h>
#include <unistd.h>

#include <cstdio>
#include <filesystem>
#include <stdexcept>

namespace {
using namespace q4t::server;
using namespace std::chrono_literals;

void Check(bool ok) {
  if (!ok) throw std::runtime_error("conversation probe failed");
}

void Run(const std::string& dir) {
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(dir);
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  auto send_request = [&](const std::string& method, const std::string& path,
                          const std::string& body = "", bool retry = false) {
    return HandleConversationRequest(
        objects, method, path, body,
        {"client:a", std::chrono::steady_clock::now() + 5s, {}}, nullptr,
        nullptr, retry);
  };
  auto erase = [&](const std::string& target, int count) {
    int fd[2];
    Check(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    const auto wire = "DELETE " + target + " HTTP/1.1\r\nHost: local\r\n"
                      "X-Stainless-Retry-Count: " + std::to_string(count) +
                      "\r\n\r\n";
    Check(send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) ==
          static_cast<ssize_t>(wire.size()));
    shutdown(fd[0], SHUT_WR);
    HttpRequestHeaders headers;
    std::string method, path, body;
    Check(ReadHttpRequest(fd[1], &method, &path, &body, 1000, nullptr, nullptr,
                          &headers));
    close(fd[0]);
    close(fd[1]);
    auto result = send_request(method, path, body, headers.sdk_retry_count != 0);
    std::printf("DELETE %d %u %d %s\n", count, headers.sdk_retry_count,
                result.http_status, result.code.c_str());
    return result;
  };
  const std::string root = "/v1/conversations";
  auto conv = send_request("POST", root, "{}");
  Check(conv.ok());
  const std::string path = root + "/" + conv.value.GetString("id");
  auto items = path + "/items";
  auto append = send_request(
      "POST", items, R"({"items":[{"role":"user","content":"remember 42"}]})");
  Check(append.ok());
  const auto id = append.value.GetString("first_id");
  Check(!id.empty());
  auto item = items + "/" + id;
  Check(erase(item, 0).ok());
  Check(send_request("GET", item).http_status == 404);
  auto rejoin = send_request(
      "POST", items, R"({"items":[{"type":"item_reference","id":")" + id +
                         R"("}]})");
  Check(rejoin.ok() && rejoin.value.GetString("first_id") == id);
  Check(send_request("GET", item).ok());
  erase(item, 1);
  std::printf("item %d\n", send_request("GET", item).http_status);
  Check(send_request("POST", path, R"({"metadata":{"stage":"new"}})").ok());
  erase(path, 1);
  std::printf("conversation %d\n", send_request("GET", path).http_status);
}
}  // namespace

int main(int argc, char** argv) {
  if (int s = q4t::server::MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  Check(argc == 2);
  Run(argv[1]);
}
