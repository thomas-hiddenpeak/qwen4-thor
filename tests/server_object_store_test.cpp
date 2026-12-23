#include "q4t/server/object_store.h"

#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include <atomic>
#include <array>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <future>
#include <thread>

#include "q4t/server/grammar_process.h"
#include "q4t/server/output_schema.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using q4t::io::Json;
namespace fs = std::filesystem;
Json Parse(const std::string& text) {
  Json result;
  if (!q4t::io::ParseJson(text, &result, true))
    throw std::runtime_error("invalid fixture JSON");
  return result;
}
struct Fixture {
  fs::path directory;
  ObjectStoreOptions options;
  Fixture() {
    const auto* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    auto root = fs::absolute(output ? output : ".q4t-work/object-store-host");
    fs::create_directories(root);
    auto name = (root / "objects-XXXXXX").string();
    if (!mkdtemp(name.data())) throw std::runtime_error("fixture directory");
    directory = name;
    options.directory = (directory / "store").string();
    options.restart_backoff_ms = 0;
  }
  std::string Record() const {
    for (const auto& entry : fs::directory_iterator(options.directory))
      if (entry.path().extension() == ".json") return entry.path().string();
    throw std::runtime_error("no stored record");
  }
};
ObjectRequest Request(ObjectOperation op = ObjectOperation::kPut,
                      std::string id = "resp_1",
                      std::string scope = "client:a") {
  ObjectRequest request;
  request.operation = op;
  request.id = std::move(id);
  request.scope = std::move(scope);
  request.data = Parse(R"({"answer":"资料✅","exact":9007199254740993})");
  return request;
}
ObjectReply Run(ObjectStore& store, const ObjectRequest& request) {
  return store.Execute(request, Clock::now() + 5s);
}
bool Ok(const ObjectReply& reply) {
  if (!reply.ok())
    std::fprintf(stderr, "%s: %s\n", reply.code.c_str(), reply.message.c_str());
  return reply.ok();
}
bool GrammarContinues() {
  std::unique_ptr<q4t::server::detail::GrammarProcess> process;
  if (!q4t::server::detail::GrammarProcess::Start("--grammar-fixture-short", {},
                                                  &process))
    return false;
  char byte;
  return process->Transfer(&byte, 1, false, Clock::now() + 2s) && byte == 'x';
}
struct Injection {
  explicit Injection(std::string entry = {}) {
    ObjectWorkerEntryForTesting(std::move(entry));
  }
  ~Injection() {
    ObjectWorkerEntryForTesting({});
    DeferObjectSpawnForTesting(false);
  }
};
}  // namespace

Q4T_TEST(object_store_durable_crud_and_exact_data) {
  Fixture f;
  {
    ObjectStore store(f.options);
    auto write = Run(store, Request());
    Q4T_CHECK(Ok(write) && write.value.GetInt("revision") == 1);
    auto read = Run(store, Request(ObjectOperation::kGet));
    Q4T_CHECK(Ok(read) && read.value.Find("data") &&
              OutputJson(*read.value.Find("data")).find("9007199254740993") !=
                  std::string::npos);
    Q4T_CHECK(!read.value.Has("owner") && !read.value.Has("format"));
    Q4T_CHECK(store.Health().workers_started == 1 &&
              store.Health().state == "ready");
  }
  ObjectStore restarted(f.options);
  auto read = Run(restarted, Request(ObjectOperation::kGet));
  Q4T_CHECK(Ok(read) && read.value.GetInt("revision") == 1);
  auto erase = Request(ObjectOperation::kErase);
  erase.expected_revision = 1;
  Q4T_CHECK(Ok(Run(restarted, erase)));
  Q4T_CHECK(Run(restarted, Request(ObjectOperation::kGet)).http_status == 404);
  return true;
}

Q4T_TEST(object_store_revision_conflicts_prevent_lost_updates) {
  Fixture f;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(Run(store, Request()).http_status == 409);
  auto update = Request();
  update.expected_revision = 1;
  update.data = Parse(R"({"v":2})");
  auto one = std::async(std::launch::async, [&] { return Run(store, update); });
  auto two = std::async(std::launch::async, [&] { return Run(store, update); });
  const auto a = one.get(), b = two.get();
  Q4T_CHECK((a.ok() && b.http_status == 409) ||
            (b.ok() && a.http_status == 409));
  auto read = Run(store, Request(ObjectOperation::kGet));
  Q4T_CHECK(Ok(read) && read.value.GetInt("revision") == 2);
  auto erase = Request(ObjectOperation::kErase);
  erase.expected_revision = 1;
  Q4T_CHECK(Run(store, erase).http_status == 409);
  return true;
}

Q4T_TEST(object_store_namespace_and_kind_isolation) {
  Fixture f;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet, "resp_1", "client:b"))
                .http_status == 404);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kErase, "resp_1", "anonymous"))
                .http_status == 404);
  auto chat = Request(ObjectOperation::kGet);
  chat.kind = ObjectKind::kChat;
  Q4T_CHECK(Run(store, chat).http_status == 404);
  auto list = Request(ObjectOperation::kList, "", "client:b");
  auto empty = Run(store, list);
  Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty());
  list.after = "resp_1";
  Q4T_CHECK(Run(store, list).code == "invalid_object_cursor");
  Q4T_CHECK(
      Ok(Run(store, Request(ObjectOperation::kPut, "resp_1", "client:b"))));
  return true;
}

Q4T_TEST(object_store_list_order_and_bidirectional_cursors) {
  Fixture f;
  ObjectStore store(f.options);
  for (int i = 1; i <= 4; ++i)
    Q4T_CHECK(Ok(Run(
        store, Request(ObjectOperation::kPut, "resp_" + std::to_string(i)))));
  auto query = Request(ObjectOperation::kList);
  query.limit = 2;
  auto first = Run(store, query);
  Q4T_CHECK(Ok(first) && first.value.GetString("first_id") == "resp_4" &&
            first.value.GetString("last_id") == "resp_3" &&
            first.value.GetBool("has_more"));
  query.after = "resp_3";
  auto second = Run(store, query);
  Q4T_CHECK(Ok(second) && second.value.GetString("first_id") == "resp_2" &&
            second.value.GetString("last_id") == "resp_1" &&
            !second.value.GetBool("has_more"));
  query.after.clear();
  query.before = "resp_2";
  auto before = Run(store, query);
  Q4T_CHECK(Ok(before) && before.value.GetString("first_id") == "resp_4");
  query.before.clear();
  query.descending = false;
  Q4T_CHECK(Run(store, query).value.GetString("first_id") == "resp_1");
  return true;
}

Q4T_TEST(object_store_quotas_and_delete_reclaim) {
  Fixture f;
  f.options.max_client_objects = 1;
  f.options.max_total_objects = 2;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(Run(store, Request(ObjectOperation::kPut, "resp_2")).code ==
            "object_quota_exceeded");
  Q4T_CHECK(
      Ok(Run(store, Request(ObjectOperation::kPut, "resp_2", "client:b"))));
  Q4T_CHECK(
      Run(store, Request(ObjectOperation::kPut, "resp_3", "client:c")).code ==
      "object_quota_exceeded");
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kErase))));
  Q4T_CHECK(
      Ok(Run(store, Request(ObjectOperation::kPut, "resp_3", "client:c"))));
  auto health = Run(store, Request(ObjectOperation::kHealth));
  Q4T_CHECK(Ok(health) && health.value.GetInt("objects", -1) == 0 &&
            health.value.GetInt("bytes", -1) == 0);
  return true;
}

Q4T_TEST(object_store_byte_limit_does_not_replace_old_revision) {
  Fixture f;
  f.options.max_object_bytes = 1024;
  f.options.max_client_bytes = 1200;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  auto large = Request();
  large.expected_revision = 1;
  large.data = Parse("\"" + std::string(2000, 'x') + "\"");
  Q4T_CHECK(Run(store, large).http_status == 413);
  Q4T_CHECK(
      Run(store, Request(ObjectOperation::kGet)).value.GetInt("revision") == 1);
  auto medium = Request(ObjectOperation::kPut, "resp_2");
  medium.data = Parse("\"" + std::string(600, 'x') + "\"");
  Q4T_CHECK(Ok(Run(store, medium)));
  const auto usage = Run(store, Request(ObjectOperation::kHealth));
  Q4T_CHECK(Ok(usage) && usage.value.GetInt("bytes") <= 1200 &&
            usage.value.GetInt("objects") == 2);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kPut, "resp_3")).code ==
            "object_quota_exceeded");
  return true;
}

Q4T_TEST(object_store_expiration_reclaims_persistent_quota) {
  Fixture f;
  f.options.max_client_objects = 1;
  ObjectStore store(f.options);
  auto expiring = Request();
  expiring.data = Parse(R"({"response":{"status":"completed","output":[]}})");
  expiring.ttl_seconds = 1;
  const auto written = Run(store, expiring);
  Q4T_CHECK(Ok(written));
  const auto expires = written.value.GetInt("expires_at");
  while (std::chrono::duration_cast<std::chrono::seconds>(
             std::chrono::system_clock::now().time_since_epoch())
             .count() < expires)
    std::this_thread::sleep_for(5ms);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet)).http_status == 404);
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kPut, "resp_2"))));
  return true;
}

Q4T_TEST(object_store_private_paths_and_opaque_ids) {
  Fixture f;
  ObjectStore store(f.options);
  Q4T_CHECK(
      Run(store, Request(ObjectOperation::kPut, "../escape")).http_status ==
      400);
  Q4T_CHECK(!fs::exists(f.options.directory));
  Q4T_CHECK(Ok(Run(store, Request())));
  struct stat info {};
  Q4T_CHECK(!stat(f.options.directory.c_str(), &info) &&
            (info.st_mode & 0777) == 0700);
  Q4T_CHECK(!stat(f.Record().c_str(), &info) && (info.st_mode & 0777) == 0600);
  const auto first = NewObjectId(ObjectKind::kResponse),
             second = NewObjectId(ObjectKind::kResponse);
  Q4T_CHECK(first.starts_with("resp_") && first.size() == 37 &&
            first != second);
  return true;
}

Q4T_TEST(object_store_refuses_symlink_and_shared_directory) {
  Fixture f;
  const auto target = f.directory / "target";
  fs::create_directory(target);
  chmod(target.c_str(), 0700);
  fs::create_directory_symlink(target, f.options.directory);
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Run(store, Request()).http_status == 503);
    Q4T_CHECK(fs::is_empty(target) && GrammarContinues());
  }
  fs::remove(f.options.directory);
  fs::create_directory(f.options.directory);
  chmod(f.options.directory.c_str(), 0755);
  ObjectStore store(f.options);
  Q4T_CHECK(Run(store, Request()).http_status == 503);
  Q4T_CHECK(fs::is_empty(f.options.directory));
  return true;
}

Q4T_TEST(object_store_corruption_is_not_missing_or_success) {
  Fixture f;
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Ok(Run(store, Request())));
    std::ofstream(f.Record()) << "{broken";
    auto bad = Run(store, Request(ObjectOperation::kGet));
    Q4T_CHECK(bad.http_status == 503 && bad.code == "object_io_error");
    Q4T_CHECK(GrammarContinues());
  }
  ObjectStore restarted(f.options);
  Q4T_CHECK(Run(restarted, Request(ObjectOperation::kGet)).http_status == 503);
  return true;
}

Q4T_TEST(object_store_bulk_erase_verifies_current_bytes_before_commit) {
  Fixture f;
  ObjectStore store(f.options);
  const auto keep = Request(ObjectOperation::kPut, "resp_healthy");
  Q4T_CHECK(Ok(Run(store, Request())));
  const auto path = f.Record();
  Q4T_CHECK(Ok(Run(store, keep)));
  std::ifstream file(path);
  std::string original((std::istreambuf_iterator<char>(file)), {});
  auto altered = original;
  const auto offset = altered.find("9007199254740993");
  Q4T_CHECK(offset != std::string::npos);
  altered[offset] = '8';
  std::ofstream(path) << altered;
  std::array erases{Request(ObjectOperation::kErase, keep.id),
                    Request(ObjectOperation::kErase)};
  const auto denied = store.ExecuteBatch(erases, Clock::now() + 5s);
  Q4T_CHECK(denied.code == "object_io_error" && !denied.commit_unknown &&
            fs::exists(path) &&
            !fs::exists(fs::path(f.options.directory) / ".q4t-transaction"));
  std::ofstream(path) << original;
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kGet, keep.id))));
  Q4T_CHECK(Ok(store.ExecuteBatch(erases, Clock::now() + 5s)));
  Q4T_CHECK(!fs::exists(path) &&
            Run(store, Request(ObjectOperation::kGet, keep.id)).http_status == 404);
  return true;
}

Q4T_TEST(object_store_bulk_erase_accepts_valid_older_envelope) {
  Fixture f;
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Ok(Run(store, Request())));
  }
  const auto path = f.Record();
  std::ofstream(path, std::ios::app) << '\n';
  ObjectStore reopened(f.options);
  Q4T_CHECK(Ok(Run(reopened, Request(ObjectOperation::kGet))));
  std::array erases{Request(ObjectOperation::kErase)};
  Q4T_CHECK(Ok(reopened.ExecuteBatch(erases, Clock::now() + 5s)) &&
            !fs::exists(path));
  return true;
}

Q4T_TEST(object_store_fifo_tampering_is_bounded) {
  Fixture f;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  const auto file = f.Record();
  fs::remove(file);
  Q4T_CHECK(!mkfifo(file.c_str(), 0600));
  const auto start = Clock::now();
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet)).http_status == 503);
  Q4T_CHECK(Clock::now() - start < 500ms && GrammarContinues());
  return true;
}

Q4T_TEST(object_store_directory_lock_is_not_stolen) {
  Fixture f;
  fs::create_directory(f.options.directory);
  chmod(f.options.directory.c_str(), 0700);
  const auto path = fs::path(f.options.directory) / ".q4t-lock";
  const int lock = open(path.c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
  Q4T_CHECK(lock >= 0 && !flock(lock, LOCK_EX | LOCK_NB));
  ObjectStore store(f.options);
  const auto reply = Run(store, Request());
  close(lock);
  Q4T_CHECK(reply.code == "object_store_owned" && !reply.commit_unknown);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(store.Health().workers_started == 2);
  return true;
}

Q4T_TEST(object_store_io_failure_recovers_without_replaying_write) {
  Fixture f;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(!chmod(f.options.directory.c_str(), 0500));
  const auto failed = Run(store, Request(ObjectOperation::kPut, "resp_2"));
  Q4T_CHECK(!chmod(f.options.directory.c_str(), 0700));
  Q4T_CHECK(failed.http_status == 503 && !failed.commit_unknown);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet, "resp_2")).http_status ==
            404);
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kGet))) &&
            GrammarContinues());
  Q4T_CHECK(store.Health().workers_started == 2);
  return true;
}

Q4T_TEST(object_store_recovers_incomplete_initial_format) {
  constexpr std::string_view format = "q4t-native-object-store-v1\n";
  for (const auto size : {0u, 7u}) {
    Fixture f;
    fs::create_directory(f.options.directory);
    chmod(f.options.directory.c_str(), 0700);
    const auto marker = fs::path(f.options.directory) / ".q4t-format";
    std::ofstream(marker) << format.substr(0, size);
    chmod(marker.c_str(), 0600);
    const auto temp = marker.parent_path() /
                      ".q4t-tmp-00000000000000000000000000000000";
    std::ofstream(temp) << format.substr(0, 5);
    chmod(temp.c_str(), 0600);
    {
      ObjectStore store(f.options);
      Q4T_CHECK(Ok(Run(store, Request())) && !fs::exists(temp));
    }
    ObjectStore reopened(f.options);
    const auto item = Run(reopened, Request(ObjectOperation::kGet));
    Q4T_CHECK(Ok(item) && item.value.GetInt("revision") == 1);
  }
  return true;
}

Q4T_TEST(object_store_incomplete_format_preserves_existing_data) {
  Fixture f;
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Ok(Run(store, Request())));
  }
  const auto marker = fs::path(f.options.directory) / ".q4t-format";
  const auto record = f.Record();
  std::ofstream(marker) << "q4t-nat";
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Run(store, Request(ObjectOperation::kGet)).code ==
              "object_io_error");
  }
  Q4T_CHECK(fs::file_size(marker) == 7 && fs::exists(record));
  std::ofstream(marker) << "q4t-native-object-store-v1\n";
  ObjectStore reopened(f.options);
  const auto item = Run(reopened, Request(ObjectOperation::kGet));
  const auto* data = item.value.Find("data");
  Q4T_CHECK(Ok(item) && item.value.GetInt("revision") == 1 &&
            data && data->GetString("answer") == "资料✅");
  return true;
}

Q4T_TEST(object_store_rejects_unknown_initial_format) {
  Fixture f;
  fs::create_directory(f.options.directory);
  chmod(f.options.directory.c_str(), 0700);
  const auto marker = fs::path(f.options.directory) / ".q4t-format";
  std::ofstream(marker) << "q4t-native-object-store-v2\n";
  chmod(marker.c_str(), 0600);
  ObjectStore store(f.options);
  Q4T_CHECK(Run(store, Request()).code == "object_io_error");
  std::string first_line;
  std::getline(std::ifstream(marker), first_line);
  Q4T_CHECK(first_line == "q4t-native-object-store-v2");
  return true;
}

Q4T_TEST(object_store_format_repair_preserves_unrecognized_staging) {
  for (const auto* name : {".q4t-transaction",
                           ".q4t-tmp-00000000000000000000000000000000"}) {
    Fixture f;
    fs::create_directory(f.options.directory);
    chmod(f.options.directory.c_str(), 0700);
    const auto marker = fs::path(f.options.directory) / ".q4t-format";
    const auto other = marker.parent_path() / name;
    std::ofstream(marker) << "q4t-";
    std::ofstream(other) << "pending contents";
    chmod(marker.c_str(), 0600);
    chmod(other.c_str(), 0600);
    ObjectStore store(f.options);
    Q4T_CHECK(Run(store, Request()).code == "object_io_error");
    std::string contents;
    std::getline(std::ifstream(other), contents);
    Q4T_CHECK(fs::file_size(marker) == 4 && contents == "pending contents");
  }
  return true;
}

Q4T_TEST(object_store_timeout_queue_cancellation_and_recovery_budget) {
  Injection inject("--grammar-fixture-silent");
  Fixture f;
  f.options.io_timeout_ms = 1000;
  f.options.max_queue = 1;
  f.options.restart_limit = 1;
  ObjectStore store(f.options);
  std::atomic<bool> cancel{false};
  auto operation = std::async(std::launch::async, [&] {
    return store.Execute(Request(), Clock::now() + 1s,
                         [&] { return cancel.load(); });
  });
  const auto end = Clock::now() + 500ms;
  while (!store.Health().workers_started && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  Q4T_CHECK(store.Health().workers_started == 1);
  Q4T_CHECK(Run(store, Request()).code == "object_queue_full");
  cancel.store(true);
  auto cancelled = operation.get();
  Q4T_CHECK(cancelled.http_status == 499);
  while (store.Health().pending && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  const auto blocked = Run(store, Request());
  Q4T_CHECK(blocked.code == "object_recovery_backoff");
  Q4T_CHECK(store.Health().workers_started == 1 && GrammarContinues());
  return true;
}

Q4T_TEST(object_store_stuck_spawn_retains_one_controller) {
  Injection inject;
  Fixture f;
  f.options.io_timeout_ms = 50;
  DeferObjectSpawnForTesting(true);
  auto store = std::make_unique<ObjectStore>(f.options);
  const auto start = Clock::now();
  Q4T_CHECK(Run(*store, Request()).http_status == 504);
  Q4T_CHECK(Clock::now() - start < 250ms);
  store.reset();
  Q4T_CHECK(Clock::now() - start < 400ms);
  {
    ObjectStore replacement(f.options);
    Q4T_CHECK(replacement.Health().state == "controller_owned");
    Q4T_CHECK(Run(replacement, Request()).http_status == 503);
    Q4T_CHECK(GrammarContinues());
  }
  DeferObjectSpawnForTesting(false);
  // The former controller completes its bounded cleanup; no replacement
  // thread may be started while its ownership is retained.
  std::this_thread::sleep_for(150ms);
  f.options.io_timeout_ms = 2000;
  ObjectStore healthy(f.options);
  Q4T_CHECK(Ok(Run(healthy, Request())));
  return true;
}

Q4T_TEST(object_store_lost_receipt_preserves_commit_uncertainty) {
  Injection inject("--q4t-object-worker-lost-ack");
  Fixture f;
  f.options.io_timeout_ms = 200;
  ObjectStore store(f.options);
  const auto failed = Run(store, Request());
  Q4T_CHECK(!failed.ok() && failed.commit_unknown);
  const auto end = Clock::now() + 500ms;
  while (store.Health().pending && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  const auto confirmed = Run(store, Request(ObjectOperation::kGet));
  Q4T_CHECK(Ok(confirmed) && confirmed.value.GetInt("revision") == 1);
  Q4T_CHECK(store.Health().workers_started == 2);
  Q4T_CHECK(Run(store, Request()).http_status == 409);
  Q4T_CHECK(GrammarContinues());
  return true;
}

Q4T_TEST(object_store_global_bytes_account_across_clients_after_restart) {
  Fixture f;
  f.options.max_object_bytes = 1024;
  f.options.max_client_bytes = 1024;
  f.options.max_total_bytes = 2048;
  auto medium = Request(ObjectOperation::kPut, "resp_2", "client:b");
  medium.data = Parse("\"" + std::string(600, 'x') + "\"");
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Ok(Run(store, Request())));
    Q4T_CHECK(Ok(Run(store, medium)));
  }
  ObjectStore restarted(f.options);
  medium.scope = "client:c";
  Q4T_CHECK(Run(restarted, medium).code == "object_quota_exceeded");
  Q4T_CHECK(Ok(Run(restarted, Request(ObjectOperation::kErase))));
  Q4T_CHECK(Ok(Run(restarted, medium)));
  return true;
}

Q4T_TEST(object_store_reduced_limit_preserves_read_delete_access) {
  Fixture f;
  auto large = Request();
  large.data = Parse("\"" + std::string(2000, 'x') + "\"");
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Ok(Run(store, large)));
  }
  f.options.max_object_bytes = 1024;
  f.options.max_client_bytes = 1024;
  f.options.max_total_bytes = 1024;
  ObjectStore restarted(f.options);
  Q4T_CHECK(Ok(Run(restarted, Request(ObjectOperation::kGet))));
  Q4T_CHECK(Run(restarted, Request(ObjectOperation::kPut, "resp_2")).code ==
            "object_quota_exceeded");
  Q4T_CHECK(Ok(Run(restarted, Request(ObjectOperation::kErase))));
  Q4T_CHECK(Ok(Run(restarted, Request(ObjectOperation::kPut, "resp_2"))));
  return true;
}

Q4T_TEST(object_store_transaction_commits_related_objects_together) {
  Fixture f;
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Ok(Run(store, Request())));
    auto response = Request(ObjectOperation::kPut, "resp_2");
    auto conversation = Request(ObjectOperation::kPut, "conv_1");
    conversation.kind = ObjectKind::kConversation;
    conversation.ttl_seconds = 0;
    auto erase = Request(ObjectOperation::kErase);
    std::array mutations{response, conversation, erase};
    const auto result = store.ExecuteBatch(mutations, Clock::now() + 5s);
    Q4T_CHECK(Ok(result) && result.value.GetArray("data")->array.size() == 3 &&
              !result.value.GetString("commit_id").empty());
    Q4T_CHECK(!fs::exists(fs::path(f.options.directory) / ".q4t-transaction"));
  }
  ObjectStore restarted(f.options);
  Q4T_CHECK(Run(restarted, Request(ObjectOperation::kGet)).http_status == 404);
  Q4T_CHECK(Ok(Run(restarted, Request(ObjectOperation::kGet, "resp_2"))));
  auto conversation = Request(ObjectOperation::kGet, "conv_1");
  conversation.kind = ObjectKind::kConversation;
  auto stored = Run(restarted, conversation);
  Q4T_CHECK(Ok(stored) && stored.value.GetInt("expires_at", -1) == 0);
  return true;
}

Q4T_TEST(object_store_transaction_conflict_or_quota_changes_nothing) {
  Fixture f;
  f.options.max_client_objects = 2;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  auto new_record = Request(ObjectOperation::kPut, "resp_2");
  auto conflict = Request();
  conflict.expected_revision = 3;
  std::array mutations{new_record, conflict};
  Q4T_CHECK(store.ExecuteBatch(mutations, Clock::now() + 5s).http_status ==
            409);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet, "resp_2")).http_status ==
            404);
  mutations[1] = Request(ObjectOperation::kPut, "resp_3");
  Q4T_CHECK(store.ExecuteBatch(mutations, Clock::now() + 5s).code ==
            "object_quota_exceeded");
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet, "resp_2")).http_status ==
            404);
  Q4T_CHECK(
      Run(store, Request(ObjectOperation::kGet)).value.GetInt("revision") == 1);
  return true;
}

Q4T_TEST(object_store_transaction_rejects_duplicate_and_mixed_ownership) {
  Fixture f;
  ObjectStore store(f.options);
  std::array mutations{Request(), Request()};
  Q4T_CHECK(store.ExecuteBatch(mutations, Clock::now() + 5s).http_status ==
            400);
  mutations[1] = Request(ObjectOperation::kPut, "resp_2", "client:b");
  Q4T_CHECK(store.ExecuteBatch(mutations, Clock::now() + 5s).http_status ==
            400);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet)).http_status == 404);
  return true;
}

Q4T_TEST(object_store_transaction_handles_large_response_item_sets) {
  Fixture f;
  f.options.max_client_objects = 2000;
  f.options.io_timeout_ms = 10000;
  std::vector<ObjectRequest> mutations;
  for (int i = 0; i < 1025; ++i)
    mutations.push_back(Request(ObjectOperation::kPut, "item_" + std::to_string(i)));
  {
    ObjectStore store(f.options);
    const auto result = store.ExecuteBatch(mutations, Clock::now() + 15s);
    Q4T_CHECK(Ok(result) && result.value.GetArray("data")->array.size() == 1025);
  }
  ObjectStore restarted(f.options);
  auto list = Request(ObjectOperation::kList);
  list.limit = 100;
  size_t count = 0;
  while (count < 1100) {
    const auto page = Run(restarted, list);
    Q4T_CHECK(Ok(page));
    const auto* data = page.value.GetArray("data");
    Q4T_CHECK(data);
    count += data->array.size();
    if (!page.value.GetBool("has_more")) break;
    Q4T_CHECK(!data->array.empty());
    list.after = data->array.back().GetString("id");
  }
  Q4T_CHECK(count == 1025);
  Q4T_CHECK(Ok(Run(restarted, Request(ObjectOperation::kGet, "item_1024"))));
  return true;
}

namespace {
bool InterruptedTransaction(std::string entry, size_t applied) {
  Injection inject(std::move(entry));
  Fixture f;
  ObjectStore store(f.options);
  std::array mutations{Request(), Request(ObjectOperation::kPut, "resp_2")};
  // Tighten only the deliberately interrupted mutation. Journal recovery
  // below needs the normal production I/O budget, not the injected timeout.
  const auto result = store.ExecuteBatch(mutations, Clock::now() + 250ms);
  Q4T_CHECK(!result.ok() && result.commit_unknown);
  const auto end = Clock::now() + 2s;
  while (store.Health().pending && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  size_t count = 0;
  for (const auto& file : fs::directory_iterator(f.options.directory))
    if (file.path().extension() == ".json") ++count;
  Q4T_CHECK(count == applied);
  Q4T_CHECK(fs::exists(fs::path(f.options.directory) / ".q4t-transaction"));
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kGet))));
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kGet, "resp_2"))));
  Q4T_CHECK(!fs::exists(fs::path(f.options.directory) / ".q4t-transaction"));
  Q4T_CHECK(store.Health().workers_started == 2 && GrammarContinues());
  Q4T_CHECK(
      Run(store, Request(ObjectOperation::kGet)).value.GetInt("revision") == 1);
  return true;
}
}  // namespace

Q4T_TEST(object_store_transaction_recovers_durable_decision_before_apply) {
  return InterruptedTransaction("--q4t-object-worker-commit-pause", 0);
}
Q4T_TEST(object_store_transaction_recovers_partial_file_installation) {
  return InterruptedTransaction("--q4t-object-worker-apply-pause", 1);
}

Q4T_TEST(object_store_invalid_journal_is_preserved_and_isolated) {
  Fixture f;
  {
    ObjectStore store(f.options);
    Q4T_CHECK(Ok(Run(store, Request())));
  }
  const auto journal = fs::path(f.options.directory) / ".q4t-transaction";
  std::ofstream(journal) << R"({"transaction":{},"sha256":"wrong"})";
  chmod(journal.c_str(), 0600);
  ObjectStore restarted(f.options);
  Q4T_CHECK(Run(restarted, Request(ObjectOperation::kGet)).http_status == 503);
  Q4T_CHECK(fs::exists(journal) && GrammarContinues());
  return true;
}

Q4T_TEST(object_store_nonexpiring_single_object_survives_restart) {
  Fixture f;
  auto permanent = Request();
  permanent.ttl_seconds = 0;
  {
    ObjectStore store(f.options);
    auto result = Run(store, permanent);
    Q4T_CHECK(Ok(result) && result.value.GetInt("expires_at", -1) == 0);
  }
  ObjectStore restarted(f.options);
  auto result = Run(restarted, Request(ObjectOperation::kGet));
  Q4T_CHECK(Ok(result) && result.value.GetInt("expires_at", -1) == 0);
  return true;
}

Q4T_TEST(object_store_error_reporting_allocation_failure_is_isolated) {
  Fixture f;
  f.options.restart_backoff_ms = 200;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  FailObjectControllerForTesting();
  const auto reply = Run(store, Request(ObjectOperation::kPut, "resp_2"));
  Q4T_CHECK(reply.http_status == 503 && reply.code == "object_unavailable" &&
            reply.commit_unknown);
  Q4T_CHECK(store.Health().state == "controller_backoff" &&
            store.Health().pending == 0);
  Q4T_CHECK(Run(store, Request()).code == "object_controller_backoff");
  Q4T_CHECK(GrammarContinues());
  const auto end = Clock::now() + 2s;
  while (!store.Health().controller_recoveries && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet, "resp_2")).http_status ==
            404);
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kGet))));
  const auto health = store.Health();
  Q4T_CHECK(health.state == "ready" && health.controller_starts == 1 &&
            health.controller_failures == 1 &&
            health.controller_recoveries == 1 && health.workers_started == 2 &&
            health.workers_reaped == 1);
  return true;
}

Q4T_TEST(object_controller_repeated_faults_backoff_and_keep_one_owner) {
  Fixture f;
  f.options.restart_limit = 2;
  f.options.restart_window_ms = 500;
  f.options.restart_backoff_ms = 20;
  ObjectStore store(f.options);
  FailObjectControllerForTesting();
  Q4T_CHECK(Run(store, Request()).code == "object_unavailable");
  auto end = Clock::now() + 2s;
  while (!store.Health().controller_recoveries && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  FailObjectControllerForTesting();
  Q4T_CHECK(Run(store, Request()).code == "object_unavailable");
  for (int i = 0; i < 10; ++i)
    Q4T_CHECK(Run(store, Request()).code == "object_controller_backoff");
  Q4T_CHECK(store.Health().controller_failures == 2 &&
            store.Health().controller_recoveries == 1 &&
            store.Health().controller_starts == 1 &&
            store.Health().workers_started == 0);
  {
    ObjectStore duplicate(f.options);
    Q4T_CHECK(duplicate.Health().state == "controller_owned");
  }
  Q4T_CHECK(GrammarContinues());
  end = Clock::now() + 2s;
  while (store.Health().controller_recoveries != 2 && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet)).http_status == 404);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(store.Health().controller_starts == 1 &&
            store.Health().workers_started == 1);
  return true;
}

Q4T_TEST(object_controller_failed_thread_start_recovers_on_demand) {
  Fixture f;
  f.options.restart_backoff_ms = 50;
  FailObjectThreadStartForTesting();
  ObjectStore store(f.options);
  Q4T_CHECK(store.Health().state == "controller_backoff" &&
            store.Health().controller_starts == 0);
  Q4T_CHECK(Run(store, Request()).code == "object_controller_backoff");
  std::this_thread::sleep_for(60ms);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(store.Health().controller_starts == 1 &&
            store.Health().controller_failures == 1 &&
            store.Health().controller_recoveries == 1);
  return true;
}

Q4T_TEST(object_controller_stop_during_backoff_releases_only_own_slot) {
  Fixture f;
  f.options.restart_backoff_ms = 5000;
  {
    ObjectStore store(f.options);
    FailObjectControllerForTesting();
    Q4T_CHECK(Run(store, Request()).code == "object_unavailable");
    {
      ObjectStore duplicate(f.options);
      Q4T_CHECK(duplicate.Health().state == "controller_owned");
    }
    ObjectStore still_duplicate(f.options);
    Q4T_CHECK(still_duplicate.Health().state == "controller_owned");
  }
  ObjectStore healthy(f.options);
  Q4T_CHECK(Ok(Run(healthy, Request())));
  return true;
}

Q4T_TEST(object_controller_stop_cannot_miss_idle_wait_transition) {
  struct Gates {
    std::promise<void> idle, stopping, notified, release;
    std::shared_future<void> released = release.get_future().share();
    std::atomic<bool> idle_seen{false}, stop_seen{false}, notify_seen{false};
    std::atomic<bool> gate_timed_out{false};
  };
  auto gates = std::make_shared<Gates>();
  auto idle = gates->idle.get_future();
  auto stopping = gates->stopping.get_future();
  auto notified = gates->notified.get_future();
  ObjectControllerWaitHookForTesting([gates](std::string_view stage) {
    if (stage == "idle_wait" && !gates->idle_seen.exchange(true)) {
      // Pause after the predicate observed false, before the atomic unlock
      // and wait. An unprotected stop notification is lost in this interval.
      gates->idle.set_value();
      gates->gate_timed_out =
          gates->released.wait_for(3s) != std::future_status::ready;
    } else if (stage == "stop_begin" && !gates->stop_seen.exchange(true)) {
      gates->stopping.set_value();
    } else if (stage == "stop_notified" &&
               !gates->notify_seen.exchange(true)) {
      gates->notified.set_value();
    }
  });
  Fixture fixture;
  auto store = std::make_unique<ObjectStore>(fixture.options);
  const bool idle_entered = idle.wait_for(2s) == std::future_status::ready;
  auto stopped = std::async(std::launch::async, [&] { store.reset(); });
  const bool stop_entered = stopping.wait_for(2s) == std::future_status::ready;
  const bool notified_while_predicate_locked =
      notified.wait_for(100ms) == std::future_status::ready;
  gates->release.set_value();
  const bool stopped_on_time =
      stopped.wait_for(2s) == std::future_status::ready;
  stopped.get();
  ObjectControllerWaitHookForTesting({});
  ObjectStore replacement(fixture.options);
  const bool released_owner = replacement.Health().controller_starts == 1;
  std::printf("  idle=%d stop=%d early_notify=%d owner_released=%d\n",
              idle_entered, stop_entered, notified_while_predicate_locked,
              released_owner);
  Q4T_CHECK(idle_entered && stop_entered && stopped_on_time &&
            !gates->gate_timed_out && !notified_while_predicate_locked &&
            released_owner);
  Q4T_CHECK(Ok(Run(replacement, Request())));
  return true;
}

Q4T_TEST(object_controller_recovery_cannot_reset_worker_spawn_budget) {
  Fixture f;
  f.options.restart_limit = 2;
  f.options.restart_window_ms = 1000;
  ObjectStore store(f.options);
  Q4T_CHECK(Ok(Run(store, Request())));
  Q4T_CHECK(!chmod(f.options.directory.c_str(), 0500));
  const auto failed = Run(store, Request(ObjectOperation::kPut, "resp_2"));
  Q4T_CHECK(!chmod(f.options.directory.c_str(), 0700));
  Q4T_CHECK(failed.http_status == 503);
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kGet))));
  Q4T_CHECK(store.Health().workers_started == 2);
  FailObjectControllerForTesting();
  Q4T_CHECK(Run(store, Request()).code == "object_unavailable");
  auto end = Clock::now() + 500ms;
  while (!store.Health().controller_recoveries && Clock::now() < end)
    std::this_thread::sleep_for(1ms);
  Q4T_CHECK(Run(store, Request(ObjectOperation::kGet)).code ==
            "object_recovery_backoff");
  Q4T_CHECK(store.Health().workers_started == 2 && GrammarContinues());
  std::this_thread::sleep_for(1000ms);
  Q4T_CHECK(Ok(Run(store, Request(ObjectOperation::kGet))));
  Q4T_CHECK(store.Health().workers_started == 3 &&
            store.Health().controller_starts == 1);
  return true;
}
