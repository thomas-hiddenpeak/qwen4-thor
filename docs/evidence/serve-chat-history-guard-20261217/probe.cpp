#include "q4t/server/chat_storage.h"

#include <cstdio>
#include <filesystem>
#include <stdexcept>

namespace {
using namespace q4t::server;
using q4t::io::Json;
using namespace std::chrono_literals;

void Check(bool ok) {
  if (!ok) throw std::runtime_error("Stored Chat probe failed");
}

Json Parse(const std::string& text) {
  Json value;
  Check(q4t::io::ParseJson(text, &value, true).ok());
  return value;
}

void Run(const std::string& dir, bool guarded) {
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(dir);
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  StoredChats chats(objects);
  const auto access = []() -> StateAccess {
    return {"client:a", std::chrono::steady_clock::now() + 5s, {}};
  };
  const std::string id = "chatcmpl_test";
  const std::string item = "/v1/chat/completions/" + id;
  const auto now = std::to_string(std::time(nullptr));
  auto create = [&](const std::string& label) {
    const auto prompt = Parse(
        R"({"store":true,"messages":[{"role":"user","content":"input-)" +
        label + R"("}]})");
    const auto completion = Parse(
        R"({"id":"chatcmpl_test","created":)" + now +
        R"(,"object":"chat.completion","model":"q4t","choices":[{"index":0,"finish_reason":"stop","logprobs":null,"message":{"role":"assistant","content":"answer-)" +
        label + R"("}}],"usage":{"prompt_tokens":10,"completion_tokens":3,"total_tokens":13}})");
    Check(chats.Save(prompt, completion, access()).ok());
  };
  auto send = [&](std::string method, std::string url, std::string* tag) {
    const std::string data =
        method == "POST" ? R"({"metadata":{"edit":"from-a"}})" : "";
    return HandleStoredChatRequest(objects, method, url, data, access(),
                                   nullptr, false, {}, tag);
  };
  create("A");
  std::string detail_tag, page_tag;
  auto answer = send("GET", item, &detail_tag);
  Check(answer.ok() && send("GET", item + "/messages", &page_tag).ok());
  Check(page_tag.size() == 32);
  const std::string condition =
      guarded ? "?q4t_history_id=" + page_tag : "";
  auto current = send("GET", item + condition, nullptr);
  Check(chats.Erase(id, access()).ok());
  create("B");
  auto next = send("GET", item + "/messages" + condition, nullptr);
  auto lookup = send("GET", item + condition, nullptr);
  auto update = send("POST", item + condition, nullptr);
  auto observed = chats.Retrieve(id, access());
  Check(observed.ok());
  auto erase = send("DELETE", item + condition, nullptr);
  auto final = chats.Retrieve(id, access());
  const auto output = answer.value.GetArray("choices")->array.at(0)
                          .Find("message")->GetString("content");
  std::printf("%d %d %d %s %d %s %d %d %s %d %d\n", guarded,
              detail_tag == page_tag, current.http_status, output.c_str(),
              next.http_status,
              next.ok() ? next.value.GetArray("data")->array.at(0)
                              .GetString("content").c_str() : next.code.c_str(),
              lookup.http_status, update.http_status,
              observed.value.Find("metadata")->GetString("edit", "untouched").c_str(),
              erase.http_status, final.http_status);
}
}  // namespace

int main(int argc, char** argv) {
  if (int s = q4t::server::MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  Check(argc == 2);
  Run(std::string(argv[1]) + "-plain", false);
  Run(std::string(argv[1]) + "-bound", true);
}
