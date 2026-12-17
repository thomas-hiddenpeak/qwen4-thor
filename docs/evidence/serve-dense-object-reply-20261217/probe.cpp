// A private process owns the budget so other tests can use unbound workers.
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <thread>

#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/conversation_api.h"
#include "src/server/object_protocol.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
constexpr uint64_t kMiB = 1U << 20;
constexpr uint64_t kMargin = OptionalMemoryBudget::kMargin;
std::atomic<uint64_t> limit, checks, observed;
bool Observe(uint64_t bytes) {
  ++checks;
  observed = bytes;
  return bytes <= limit;
}
auto Deadline() { return std::chrono::steady_clock::now() + 10s; }
ObjectRequest Request(std::string id, Json data = {}) {
  ObjectRequest r;
  r.scope = "client:a";
  r.kind = ObjectKind::kChat;
  r.operation = data.IsNull() ? ObjectOperation::kGet : ObjectOperation::kPut;
  r.id = std::move(id);
  r.data = std::move(data);
  return r;
}
Json Dense(size_t count) {
  Json v = Array();
  v.array.resize(count, Number(0));
  return Object({{"numbers", std::move(v)}});
}
std::string Parts(size_t count) {
  Json v = Array();
  v.array.resize(count, Object({{"type", String("input_text")},
                                {"text", String("evidence")}}));
  Json items = Array();
  items.array.push_back(
      Object({{"role", String("user")}, {"content", std::move(v)}}));
  return OutputJson(Object({{"items", std::move(items)}}));
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 1;
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(argv[1]);
  if (std::filesystem::exists(options.directory)) return 2;
  ObjectStore store(options);
  auto execute = [&](const ObjectRequest& r) {
    return store.Execute(r, Deadline());
  };
  auto route = [&](const std::string& method, const std::string& path,
                   const std::string& body = "") {
    return HandleConversationRequest(store, method, path, body,
                                     {"client:a", Deadline(), {}});
  };
  auto dense = Dense(24000);
  auto plain = Object({{"text", String(std::string(48000, '['))}});
  auto create = route("POST", "/v1/conversations", Parts(600));
  if (!create.ok()) {
    std::fprintf(stderr, "%s %s\n", create.code.c_str(),
                 create.message.c_str());
    return 3;
  }
  const auto path = "/v1/conversations/" + create.value.GetString("id");
  const auto page = route("GET", path + "/items");
  if (!page.ok() || !execute(Request("chat_seed", dense)).ok()) return 4;
  const auto budget = OptionalMemoryBudget::Service(Observe);
  auto idle = [&] {
    for (int i = 0; i < 200; ++i) {
      auto h = store.Health();
      if (!h.pending && !budget->Used() && h.state == "ready" &&
          h.workers_started == 1 && !h.workers_reaped && !h.controller_failures)
        return true;
      std::this_thread::sleep_for(5ms);
    }
    return false;
  };
  for (const std::string name :
       {"get", "get_copy", "get_ok", "foreign", "list", "put_plain",
        "get_plain", "put", "put_copy", "put_ok", "update", "batch", "batch_ok",
        "metadata", "items", "items_ok", "large", "tiny"}) {
    if (!idle()) return 5;
    const bool batch = name.starts_with("batch");
    const bool edit = name == "update";
    const bool is_plain = name.ends_with("_plain");
    auto write = Request(edit ? "chat_seed" : "chat_" + name,
                         batch             ? Dense(1300)
                         : is_plain        ? plain
                         : name == "large" ? Dense(40000)
                         : name == "tiny"  ? Dense(3)
                                           : dense);
    write.expected_revision = edit ? 1 : 0;
    auto other = Request(write.id + "_2", Dense(1300));
    auto read = Request(is_plain ? "chat_put_plain" : "chat_seed");
    if (name == "foreign") read.scope = "client:b";
    if (name == "list") {
      read.operation = ObjectOperation::kList;
      read.id.clear();
    }
    limit = kMargin + (name.ends_with("_ok")     ? 64 * kMiB
                       : name.ends_with("_copy") ? 14 * kMiB
                                                 : 0);
    checks = observed = 0;
    ObjectReply result;
    const bool put = edit || name.starts_with("put") || name == "tiny" ||
                     name == "large" || batch;
    if (batch)
      result = store.ExecuteBatch(std::array{write, other}, Deadline());
    else if (put)
      result = execute(write);
    else if (name == "metadata")
      result = route("GET", path);
    else if (name.starts_with("items"))
      result = route("GET", path + "/items");
    else
      result = execute(read);
    if (!idle() || result.commit_unknown ||
        (!result.ok() && !result.value.IsNull()))
      return 6;
    const uint64_t calls = checks, requested = observed;
    limit = kMargin + 128 * kMiB;
    if (put) {
      for (const auto* r : {&write, &other}) {
        if (r == &other && !batch) continue;
        const auto get = execute(Request(r->id));
        if (!result.ok() && !edit) {
          if (get.http_status != 404) return 7;
        } else if (!get.ok() || !get.value.Find("data") ||
                   OutputJson(*get.value.Find("data")) != OutputJson(r->data) ||
                   get.value.GetInt("revision") != 1 + (edit && result.ok())) {
          return 8;
        } else if (result.ok()) {
          const auto& receipt =
              batch
                  ? result.value.GetArray("data")->array.at(r == &write ? 0 : 1)
                  : result.value;
          if (OutputJson(get.value) != OutputJson(receipt)) return 9;
        }
      }
    } else if (name != "foreign" && name != "list") {
      const auto retry = name == "metadata" ? route("GET", path)
                         : name.starts_with("items")
                             ? route("GET", path + "/items")
                             : execute(read);
      if (!retry.ok() ||
          (result.ok() &&
           OutputJson(result.value) != OutputJson(retry.value)) ||
          (name.starts_with("items") &&
           OutputJson(page.value) != OutputJson(retry.value)))
        return 10;
    }
    if (!idle()) return 11;
    std::printf(
        "{\"case\":\"%s\",\"http\":%d,\"code\":\"%s\",\"calls\":%llu,"
        "\"requested\":%llu,\"bytes\":%zu,\"remaining\":0,"
        "\"workers\":1,\"unknown\":false}\n",
        name.c_str(), result.http_status, result.code.c_str(),
        static_cast<unsigned long long>(calls),
        static_cast<unsigned long long>(requested ? requested - kMargin : 0),
        OutputJson(result.value).size());
  }
}
