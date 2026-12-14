// Run separately so the service observer cannot affect other test cases.
#include <atomic>
#include "q4t/server/auxiliary_resources.h"
#include "server_application_payload_test.cpp"

namespace {
std::atomic<uint64_t> limit, observed, checks;
bool Observe(uint64_t bytes) {
  ++checks;
  observed = bytes;
  return bytes <= limit;
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  Fixture fixture;
  fixture.options.io_timeout_ms = 10000;
  ObjectStore objects(fixture.options);
  const auto plain = NewObjectId(ObjectKind::kChat);
  const auto dense = NewObjectId(ObjectKind::kChat);
  const auto small = NewObjectId(ObjectKind::kChat);
  const auto created = NewObjectId(ObjectKind::kChat);
  const auto data = Data(std::string(192 * 1024, 'Q'));
  auto numbers = Array();
  numbers.array.resize(96 * 1024, Number(0));
  const auto array = Object({{"numbers", std::move(numbers)}});
  if (!Ok(Save(objects, plain, data)) || !Ok(Save(objects, dense, array)) ||
      !Ok(Save(objects, small, Data("tiny"))))
    return 1;
  const auto before = objects.Health().workers_started;
  const auto budget = OptionalMemoryBudget::Service(Observe);
  constexpr uint64_t margin = OptionalMemoryBudget::kMargin;
  constexpr uint64_t mib = 1ULL << 20;
  for (const std::string name : {"frame", "tiny", "tree", "plain", "dense",
                                 "overlap", "foreign", "list", "write",
                                 "receipt", "retry", "retry_dense", "page"}) {
    const bool roomy = name == "retry" || name == "retry_dense" ||
                       name == "page" || name == "receipt";
    const bool medium = name == "plain" || name == "dense" || name == "overlap";
    limit = margin + (roomy ? 256 * mib : medium ? 4 * mib :
                      name == "tree" ? 256 * 1024 : 0);
    observed = 0;
    checks = 0;
    const bool list = name == "list" || name == "page";
    const bool numeric = name == "dense" || name == "retry_dense";
    const bool tiny = name == "tiny";
    const auto id = list ? "" : numeric ? dense : tiny ? small :
                    name == "receipt" ? created : plain;
    auto request = Request(id, list ? ObjectOperation::kList
                                    : ObjectOperation::kGet);
    if (name == "foreign") request.scope = "client:other";
    ObjectReply reply;
    {
      OptionalMemoryLease other(budget);
      if (name == "overlap" && !other.Acquire(4 * mib - 384 * 1024)) return 2;
      reply = name == "write" ? Save(objects, created, data)
                              : objects.Execute(request, Access().deadline);
    }
    const auto state = objects.Health();
    if (budget->Used() || state.workers_started != before ||
        state.state != "ready" || state.pending || state.workers_reaped ||
        reply.commit_unknown)
      return 3;
    if (reply.ok()) {
      const auto* value = reply.value.Find("data");
      if (!value) return 4;
      if (list) {
        if (!value->IsArray() || value->array.size() != (roomy ? 4U : 3U))
          return 5;
      } else if (reply.value.GetInt("revision") != 1 ||
                 OutputJson(*value) !=
                     OutputJson(numeric ? array : tiny ? Data("tiny") : data)) {
        return 6;
      }
    } else if (!reply.value.IsNull()) {
      return 7;
    }
    std::printf(
        "{\"case\":\"%s\",\"http\":%d,\"code\":\"%s\",\"unknown\":false,"
        "\"observed\":%llu,\"checks\":%llu,\"remaining\":%llu,"
        "\"workers\":%llu,\"ready\":true,\"reply_bytes\":%zu}\n",
        name.c_str(), reply.http_status, reply.code.c_str(),
        static_cast<unsigned long long>(observed.load()),
        static_cast<unsigned long long>(checks.load()),
        static_cast<unsigned long long>(budget->Used()),
        static_cast<unsigned long long>(before), OutputJson(reply.value).size());
  }
}
