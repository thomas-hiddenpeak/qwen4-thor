// Contrast the HTTP route's real admission and list projection without a socket.
#include <atomic>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <thread>
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/files_http.h"
#include "src/server/object_protocol.h"
#include "q4t/server/application_query.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
std::atomic<uint64_t> limit, checks;
bool Observe(uint64_t bytes) {
  ++checks;
  return bytes <= limit;
}
auto Access(std::string scope = "client:files") {
  return BinaryAccess{scope, std::chrono::steady_clock::now()+20s, {}};
}
ObjectRequest File(int i) {
  ObjectRequest r;
  r.kind = ObjectKind::kFile;
  r.operation = ObjectOperation::kPut;
  r.scope = Access().scope;
  r.id = "file_" + std::to_string(i);
  r.created_at = 1797400000 + i;
  r.ttl_seconds = 0;
  auto file = Object({{"id", String(r.id)}, {"object", String("file")},
                      {"created_at", Number(r.created_at)}, {"bytes", Number(0)},
                      {"filename", String(std::string(64, 'x'))},
                      {"purpose", String(i == 5 ? "evals" : "user_data")},
                      {"status", String("processed")}});
  r.data = Object({{"format", String("q4t.file.v1")},
                   {"blob", BinaryManifestJson({})}, {"file", file}});
  return r;
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 1;
  ObjectStoreOptions options;
  options.directory = std::filesystem::absolute(argv[1]);
  if (std::filesystem::exists(options.directory)) return 2;
  ObjectStore objects(options);
  for (int offset : {0, 90, 180}) {
    std::vector<ObjectRequest> requests;
    for (int i = 1; i <= 90; ++i) requests.push_back(File(offset+i));
    if (!objects.ExecuteBatch(requests, Access().deadline).ok()) return 3;
  }
  auto shared = OptionalMemoryBudget::Service(Observe);
  auto idle = [&] {
    for (int n = 0; n < 200; ++n) {
      const auto h = objects.Health();
      if (h.state == "ready" && !h.pending && h.workers_started == 1 &&
          !h.workers_reaped && !h.controller_failures && !shared->Used())
        return true;
      std::this_thread::sleep_for(5ms);
    }
    return false;
  };
  for (std::string mode : {"pressure", "local", "normal"}) {
    limit = mode == "pressure" ? 0 : OptionalMemoryBudget::kMargin + (64U << 20);
    HttpBodyBudget budget(mode == "local" ? 128U<<10 : 192U<<20,
                          *shared, HttpBodyBudget::Policy::kApplication);
    for (const auto& [label, query] :
         std::initializer_list<std::pair<std::string,std::string>>{
           {"full",""}, {"first","limit=1&order=asc"},
           {"later","after=file_260&limit=3&order=asc"},
           {"filtered","purpose=evals"}, {"all_hidden","purpose=missing"},
           {"many","limit=160"}, {"peer",""}, {"wrong_owner","after=file_1"},
           {"invalid","limit=0"}, {"small_again","limit=2"}}) {
      if (!idle() || budget.Used()) return 4;
      checks = 0;
      ObjectReply result;
      uint64_t initial = 0, held = 0, charged = 0;
      {
        HttpBodyLease lease(budget);
        auto access = Access((label=="peer" || label=="wrong_owner") ? "client:peer" : "client:files");
        HttpBodyStream stream;
        std::string path = "/v1/files" + (query.empty() ? "" : "?" + query);
#ifdef Q4T_FILE_PAGE_LEASE
        FileHttpRequest request(objects, access, &lease);
#else
        FileHttpRequest request(objects, access);
#endif
        result = request.Prepare("GET", path, "", &stream);
        if (!result.ok()) return 5;
        initial = stream.reservation_bytes;
        if (!lease.GrowTo(initial)) {
          result = Error(503, "body_capacity_exhausted", "initial");
        } else {
          auto decoded = ParseApplicationQuery(query);
          if (!decoded.ok()) return 6;
#ifdef Q4T_FILE_PAGE_LEASE
          result = Files(objects).List(access, decoded.value, &lease);
#else
          result = Files(objects).List(access, decoded.value);
#endif
        }
        held = budget.Used();
        charged = shared->Used();
      }
      if (!idle() || budget.Used()) return 7;
      const auto* rows = result.value.GetArray("data");
      auto record = Object({{"case", String(label)}, {"mode", String(mode)},
                            {"status", Number(result.http_status)},
                            {"code", String(result.code)},
                            {"initial", Number(initial)}, {"held", Number(held)},
                            {"shared", Number(charged)}, {"checks", Number(checks.load())},
                            {"rows", Number(rows ? rows->array.size() : 0)},
                            {"more", Boolean(result.value.GetBool("has_more"))},
                            {"first", String(result.value.GetString("first_id"))},
                            {"last", String(result.value.GetString("last_id"))},
                            {"released", Boolean(!shared->Used() && !budget.Used())}});
      std::puts(OutputJson(record).c_str());
    }
  }
}
