#include "q4t/server/chat_storage.h"
#include "q4t/server/http_request.h"

#include <sys/socket.h>
#include <unistd.h>

#include <cstdlib>
#include <filesystem>
#include <stdexcept>

namespace {
using namespace q4t::server;
using q4t::io::Json;
using namespace std::chrono_literals;

void Check(bool ok) {
  if (!ok) throw std::runtime_error("DELETE probe failed");
}

Json Parse(const std::string& text) {
  Json value;
  Check(q4t::io::ParseJson(text, &value, true).ok());
  return value;
}

void Run(const std::string& dir) {
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(dir);
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  StoredChats chats(objects);
  const auto access = []() -> StateAccess {
    return {"client:a", std::chrono::steady_clock::now() + 5s, {}};
  };
  const std::string id = "chatcmpl_test";
  auto erase = [&](int count) {
    int fd[2];
    Check(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    const auto wire =
        "DELETE /v1/chat/completions/" + id + " HTTP/1.1\r\nHost: local\r\n"
        "X-Stainless-Retry-Count: " + std::to_string(count) + "\r\n\r\n";
    Check(send(fd[0], wire.data(), wire.size(), MSG_NOSIGNAL) ==
          static_cast<ssize_t>(wire.size()));
    shutdown(fd[0], SHUT_WR);
    HttpRequestHeaders headers;
    std::string method, path, body;
    Check(ReadHttpRequest(fd[1], &method, &path, &body, 1000, nullptr, nullptr,
                          &headers));
    close(fd[0]);
    close(fd[1]);
    auto result = HandleStoredChatRequest(objects, method, path, body, access(),
                                          nullptr, headers.sdk_retry_count != 0);
    std::printf("%d %u %d %s\n", count, headers.sdk_retry_count,
                result.http_status, result.code.c_str());
    return result;
  };
  const auto completion = Parse(
      R"({"id":"chatcmpl_test","created":)" + std::to_string(std::time(nullptr)) +
      R"(,"object":"chat.completion","model":"q4t","choices":[{"index":0,"finish_reason":"stop","logprobs":null,"message":{"role":"assistant","content":"answer"}}],"usage":{"prompt_tokens":10,"completion_tokens":3,"total_tokens":13}})");
  for (const auto* text : {"original", "replacement"}) {
    auto request = Parse(
        std::string(R"({"store":true,"messages":[{"role":"user","content":")") +
        text + R"("}]})");
    Check(chats.Save(request, completion, access()).ok());
    if (std::string_view(text) == "original") Check(erase(0).ok());
  }
  erase(1);
  auto kept = chats.Messages(id, {}, access());
  std::printf("read %d %s\n", kept.http_status,
              kept.ok() ? kept.value.GetArray("data")->array.at(0)
                              .GetString("content").c_str()
                        : kept.code.c_str());
}
}  // namespace

int main(int argc, char** argv) {
  if (int s = q4t::server::MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  Check(argc == 2);
  Run(argv[1]);
}
