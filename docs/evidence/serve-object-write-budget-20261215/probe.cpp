// Process-local observer. Run with "lost" to suppress a durable receipt.
#include <atomic>
#include <string_view>

#include "q4t/server/auxiliary_resources.h"
#include "server_application_payload_test.cpp"

namespace {
std::atomic<uint64_t> limit, checks, observed;
bool Observe(uint64_t bytes) {
  ++checks;
  observed = bytes;
  return bytes <= limit;
}
constexpr uint64_t kMargin = OptionalMemoryBudget::kMargin;
constexpr uint64_t kMiB = 1 << 20;
bool Empty(ObjectStore& objects, const OptionalMemoryBudget& budget) {
  for (int i = 0; i < 200; ++i) {
    if (!objects.Health().pending && !budget.Used()) return true;
    std::this_thread::sleep_for(5ms);
  }
  return false;
}
int Lost() {
  Injection worker("--q4t-object-worker-lost-ack");
  Fixture fixture;
  fixture.options.io_timeout_ms = 3000;
  ObjectStore objects(fixture.options);
  if (Count(objects) != 0) return 20;
  const auto memory = OptionalMemoryBudget::Service(Observe);
  limit = kMargin + 8 * kMiB;
  const auto id = NewObjectId(ObjectKind::kChat);
  const auto path = fs::path(fixture.options.directory) /
                    (Digest(Access().scope) + ".chat." + id + ".json");
  auto request = Request(id, ObjectOperation::kPut);
  request.data = Data(std::string(192 * 1024, 'Q'));
  uint64_t held = 0;
  const auto reply = objects.Execute(request, Access().deadline, [&] {
    if (!fs::exists(path)) return false;
    held = memory->Used();
    return true;
  });
  if (reply.http_status != 499 || !reply.commit_unknown ||
      reply.ClientCode() != "object_commit_unknown" || !Empty(objects, *memory))
    return 21;
  const auto record = Durable(fixture, request.kind, id);
  if (record.GetInt("revision") != 1 ||
      OutputJson(*record.Find("data")) != OutputJson(request.data))
    return 22;
  std::printf("cancelled %d %s %llu %llu 1\n", reply.http_status,
              std::string(reply.ClientCode()).c_str(),
              static_cast<unsigned long long>(held),
              static_cast<unsigned long long>(memory->Used()));
  return 0;
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc == 2 && std::string_view(argv[1]) == "lost") return Lost();
  Fixture fixture;
  fixture.options.io_timeout_ms = 10000;
  ObjectStore objects(fixture.options);
  const auto edit = NewObjectId(ObjectKind::kChat);
  if (!Ok(Save(objects, edit, Data("original")))) return 1;
  const auto memory = OptionalMemoryBudget::Service(Observe);
  const auto plain = Data(std::string(192 * 1024, 'Q'));
  const auto outside = Data(std::string(384 * 1024, 'Z'));
  auto numbers = Array();
  numbers.array.resize(96 * 1024, Number(0));
  const auto dense = Object({{"numbers", std::move(numbers)}});
  for (const std::string name :
       {"frame", "tiny", "parse", "copy", "plain", "dense", "overlap", "batch",
        "external", "update", "ok_batch", "ok_external", "ok_dense"}) {
    const bool batch = name == "batch" || name == "ok_batch";
    const bool external = name == "external" || name == "ok_external";
    const bool numeric = name == "dense" || name == "ok_dense";
    const auto id = name == "update" ? edit : NewObjectId(ObjectKind::kChat);
    auto first = Request(id, ObjectOperation::kPut);
    first.expected_revision = name == "update" ? 1 : 0;
    first.data = external         ? outside
                 : numeric        ? dense
                 : batch          ? Data(std::string(42 * 1024, 'P'))
                 : name == "tiny" ? Data("tiny")
                                  : plain;
    auto second =
        Request(NewObjectId(ObjectKind::kChat), ObjectOperation::kPut);
    second.data = Data(std::string(42 * 1024, 'R'));
    const std::array pair{first, second};
    const auto before = Count(objects);
    checks = observed = 0;
    const bool medium = name == "plain" || name == "dense" || name == "overlap";
    limit = kMargin + (medium                    ? 4 * kMiB
                       : name.starts_with("ok_") ? 192 * kMiB
                       : name == "parse"         ? 512 * 1024
                       : name == "copy"          ? 1300 * 1024
                                                 : 0);
    ObjectReply reply;
    {
      OptionalMemoryLease other(memory);
      if (name == "overlap" && !other.Acquire(4 * kMiB - 512 * 1024)) return 2;
      reply = batch ? objects.ExecuteBatch(pair, Access().deadline)
                    : objects.Execute(first, Access().deadline);
    }
    if (reply.commit_unknown || !Empty(objects, *memory)) return 3;
    const uint64_t requests = checks, bytes = observed;
    limit = kMargin + 256 * kMiB;
    const auto count = Count(objects);
    if (!reply.ok() && (!reply.value.IsNull() || count != before)) return 4;
    for (size_t i = 0; i < (batch ? 2U : 1U); ++i) {
      auto read = objects.Execute(Request(pair[i].id, ObjectOperation::kGet),
                                  Access().deadline);
      if (reply.ok()) {
        const auto& receipt =
            batch ? reply.value.GetArray("data")->array.at(i) : reply.value;
        if (!Ok(read) || OutputJson(receipt) != OutputJson(read.value) ||
            receipt.GetInt("revision") != pair[i].expected_revision + 1 ||
            OutputJson(*receipt.Find("data")) != OutputJson(pair[i].data))
          return 5;
      } else if (name == "update") {
        if (!Ok(read) || read.value.GetInt("revision") != 1 ||
            OutputJson(*read.value.Find("data")) !=
                OutputJson(Data("original")))
          return 6;
      } else if (read.http_status != 404) {
        return 7;
      }
    }
    const auto state = objects.Health();
    if (state.state != "ready" || state.workers_started != 1 ||
        state.workers_reaped || !Empty(objects, *memory))
      return 8;
    std::printf(
        "{\"case\":\"%s\",\"http\":%d,\"code\":\"%s\",\"unknown\":false,"
        "\"checks\":%llu,\"observed\":%llu,\"remaining\":0,"
        "\"workers\":1,\"delta\":%lld}\n",
        name.c_str(), reply.http_status, reply.code.c_str(),
        static_cast<unsigned long long>(requests),
        static_cast<unsigned long long>(bytes),
        static_cast<long long>(count - before));
  }
}
