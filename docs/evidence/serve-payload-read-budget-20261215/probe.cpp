// Exercise a process-wide observer only in this dedicated test executable.
#include "q4t/server/auxiliary_resources.h"
#include "server_application_payload_test.cpp"

namespace {
uint64_t limit, observed;
bool Observe(uint64_t bytes) {
  observed = bytes;
  return bytes <= limit;
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ApplicationPayloads payloads(objects, Access());
  const std::string text(384 * 1024, 'Z');
  const auto body = Object({{"a", String(text)}, {"b", String(text)}});
  Json encoded;
  if (!Ok(payloads.Encode(body, &encoded))) return 1;
  std::vector<ApplicationStringRef> refs;
  if (!ParseApplicationPayloadReferences(encoded, &refs) || refs.size() != 2 ||
      refs[0].snapshot.id != refs[1].snapshot.id)
    return 2;
  const auto id = NewObjectId(ObjectKind::kChat);
  if (!Ok(Save(objects, id, encoded))) return 3;
  payloads.Published(false);
  const auto before = objects.Health().workers_started;
  const auto budget = OptionalMemoryBudget::Service(Observe);
  constexpr uint64_t margin = OptionalMemoryBudget::kMargin;
  for (const std::string name : {"low", "get", "list", "admit", "overlap",
                                 "cancel", "bad", "retry"}) {
    limit = margin + (name == "low" || name == "get" || name == "list"
                          ? 2 * text.size()
                          : 4 * text.size());
    uint64_t held = 0;
    observed = 0;
    auto access = Access();
    access.cancelled = [&] {
      held = std::max(held, budget->Used());
      return name == "cancel" && held > 0;
    };
    ObjectReply reply;
    Json value;
    {
      OptionalMemoryLease other(budget);
      if (name == "overlap" && !other.Acquire(text.size())) return 4;
      if (name == "get" || name == "list") {
        const auto request = name == "get"
                                 ? Request(id, ObjectOperation::kGet)
                                 : Request({}, ObjectOperation::kList);
        reply = objects.Execute(request, access.deadline);
        value = std::move(reply.value);
      } else {
        auto copy = encoded;
        if (name == "bad") Set(&Ref(copy), "path", Array({String("absent")}));
        reply = RestoreApplicationPayload(objects, access, copy, {}, &value);
      }
    }
    if (budget->Used() || objects.Health().workers_started != before) return 5;
    if (reply.ok() && name != "get" && name != "list" &&
        (value.GetString("a") != text || value.GetString("b") != text))
      return 6;
    std::printf(
        "{\"case\":\"%s\",\"http\":%d,\"code\":\"%s\",\"empty\":%s,"
        "\"observed\":%llu,\"held\":%llu,\"remaining\":%llu,"
        "\"workers\":%llu,\"wire_bytes\":%zu,\"expanded_strings\":%zu}\n",
        name.c_str(), reply.http_status, reply.code.c_str(),
        value.IsNull() ? "true" : "false",
        static_cast<unsigned long long>(observed),
        static_cast<unsigned long long>(held),
        static_cast<unsigned long long>(budget->Used()),
        static_cast<unsigned long long>(before), OutputJson(encoded).size(),
        2 * text.size());
  }
}
