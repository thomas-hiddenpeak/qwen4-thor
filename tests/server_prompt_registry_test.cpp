#include "q4t/server/object_retention.h"
#include "../src/server/assistant_runs_internal.h"
#include "../src/server/responses_json.h"
#include "../src/server/agent_subagent_internal.h"
#include "../src/server/agent_artifact_internal.h"
#include "../src/server/agent_environment_internal.h"
#include "../src/server/agent_environment_journal.h"
#include "../src/server/schema_string.h"
#include "q4t/io/base64.h"
#include "../src/server/mcp_transport_internal.h"
#include "../src/server/vault_credential_internal.h"
#include "q4t/server/agent_environment.h"
#include "q4t/server/agent_environment_preparer.h"
#include "q4t/server/agent_registration.h"
#include "q4t/server/assistant_registry.h"
#include "q4t/server/agent_session.h"
#include "q4t/server/agent_vault.h"
#include "q4t/server/files.h"
#include "q4t/server/prompt_registry.h"
#include "q4t/server/live_responses_settings.h"
#include "q4t/server/live_responses_delegate.h"
#include "q4t/server/state_cipher.h"
#include "q4t/server/vector_stores.h"

#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <ctime>
#include <cstdlib>
#include <set>
#include <filesystem>
#include <fstream>
#include <format>
#include <sstream>
#include <thread>

#include "q4t/server/chat_prompt.h"
#include "q4t/server/client_policy.h"
#include "q4t/server/http_response.h"
#include "q4t/server/conversation_state.h"
#include "q4t/server/containers.h"
#include "q4t/server/http_connection.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_input.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
Json Parse(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("prompt fixture JSON");
  return value;
}
void Set(Json* object, const std::string& key, Json value) {
  for (auto& [name, field] : object->object)
    if (name == key) {
      field = std::move(value);
      return;
    }
  object->object.emplace_back(key, std::move(value));
}
void SetRequest(Json* definition, const std::string& key, Json value) {
  auto request = *definition->Find("request");
  Set(&request, key, std::move(value));
  Set(definition, "request", std::move(request));
}
bool Ok(const ObjectReply& result) {
  if (!result.ok())
    std::fprintf(stderr, "%s %s %s\n", result.code.c_str(),
                 result.message.c_str(),
                 result.value.GetString("param").c_str());
  return result.ok();
}
StateAccess Access(std::string scope = "client:prompt-a") {
  return {std::move(scope), Clock::now() + 5s, {}};
}
ChatPlanConfig Config() {
  ChatPlanConfig c;
  c.model = "cpu";
  return c;
}
struct Fixture {
  ObjectStoreOptions options;
  Fixture() {
    const char* env = std::getenv("Q4T_TEST_OUTPUT_DIR");
    auto root = std::filesystem::absolute(env ? env : ".q4t-work/prompt-cpu");
    std::filesystem::create_directories(root);
    auto path = (root / "prompts-XXXXXX").string();
    if (!mkdtemp(path.data())) throw std::runtime_error("prompt fixture path");
    options.directory = path + "/objects";
    options.restart_backoff_ms = 0;
  }
};
Json Definition(std::string value = "{{value}}") {
  auto definition =
      Parse(R"({"request":{"instructions":"Answer {{name}} exactly.",
    "input":[{"role":"user","content":""}],"reasoning":{"effort":"none"},
    "temperature":0},"variables":{"name":"string","value":"string"}})");
  auto input = *definition.Find("request")->Find("input");
  Json text;
  text.type = Json::Type::kString;
  text.str = std::move(value);
  Set(&input.array[0], "content", text);
  auto request = *definition.Find("request");
  Set(&request, "input", input);
  Set(&definition, "request", request);
  return definition;
}
Json Request(const std::string& id, std::string extra = "") {
  return Parse(
      "{\"prompt\":{\"id\":\"" + id +
      R"(","variables":{"name":"reader","value":"42"}},"input":"current")" +
      extra + "}");
}
void Record(const Json& value, const char* file = "prompt-wire.jsonl") {
  const char* env = std::getenv("Q4T_TEST_OUTPUT_DIR");
  if (!env) return;
  std::filesystem::create_directories(std::filesystem::path(env) / "fixtures");
  std::ofstream stream(std::filesystem::path(env) / "fixtures" / file,
                       std::ios::app);
  stream << OutputJson(value) << '\n';
}
ObjectReply Api(ObjectStore& store, std::string method, std::string path,
                Json body = Json(), StateAccess access = Access()) {
  return HandlePromptRequest(store, method, path,
                             body.IsNull() ? "" : OutputJson(body), Config(),
                             access);
}
ObjectReply UploadReleaseFixture(ObjectStore& db, const BinaryAccess& io) {
  FileUpload upload(db, io, "multipart/form-data; boundary=f");
  auto fed = upload.Feed(
      "--f\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nuser_data\r\n"
      "--f\r\nContent-Disposition: form-data; name=\"file\";"
      " filename=\"release\"\r\n\r\n474\n\r\n--f--\r\n", io.deadline);
  return fed.ok() ? upload.Finish() : fed;
}
}  // namespace

Q4T_TEST(hosted_workspace_prewarms_once_and_installs_private_bytes) {
  Fixture f;
  const std::string root = "/v1/agents/environments";
  const std::string input = R"({"environment":{"type":"openai_hosted","files":[
    {"type":"inline","data":"cTR0","path":"/workspace/project"}]}})";
  std::string id;
  {
    ObjectStore store(f.options);
    auto prewarm = [&](std::string body, StateAccess access = Access()) {
      return HandleHostedEnvironment(store, "POST", root, body, access, "release");
    };
    auto first = prewarm(input);
    Q4T_CHECK(Ok(first) && first.http_status == 201);
    id = first.value.GetString("id");
    Q4T_CHECK(first.value.GetString("status") == "ready");
    auto file = first.value.GetArray("files")->array.at(0);
    Q4T_CHECK(file.GetString("id").starts_with("file_") &&
              file.GetInt("size_bytes") == 3 && !file.Has("data"));
    auto again = prewarm(R"({"environment":{"files":[{"path":"/workspace/project",
      "data":"cTR0","type":"inline"}],"type":"openai_hosted"}})");
    Q4T_CHECK(Ok(again) && OutputJson(again.value) == OutputJson(first.value));
    Q4T_CHECK(prewarm(R"({"environment":{"type":"openai_hosted"}})").http_status == 409);
    auto other = prewarm(input, Access("client:peer"));
    Q4T_CHECK(Ok(other) && other.value.GetString("id") != id);
    Q4T_CHECK(HandleHostedEnvironment(store, "GET", root + "/" + id, "",
                                      Access("client:peer"), "").http_status == 404);
    Q4T_CHECK(HandleHostedEnvironment(store, "GET", root + "/" + id + "/files",
                                      "", Access(), "").http_status == 409);
  }
  ObjectStore reopened(f.options);
  ObjectRequest record;
  record.kind = ObjectKind::kEnvironment;
  record.scope = Access().scope;
  record.id = id;
  auto row = reopened.Execute(record, Access().deadline);
  Q4T_CHECK(Ok(row));
  auto data = *row.value.Find("data");
  Json definition;
  Q4T_CHECK(Ok(environment_detail::OpenDefinition(
      reopened, Access(), id, *data.Find("sealed_definition"), &definition)));
  Q4T_CHECK(definition.GetArray("files")->array.at(0).GetString("data") == "cTR0");
  record.expected_revision = row.value.GetInt("revision");
  record.operation = ObjectOperation::kPut;
  Set(&data, "warm_until", Parse("1"));
  record.data = std::move(data);
  Q4T_CHECK(Ok(reopened.Execute(record, Access().deadline)));
  auto expired = HandleHostedEnvironment(reopened, "POST", root, input, Access(), "release");
  Q4T_CHECK(Ok(expired) && expired.value.GetString("status") == "expired");
  ObjectRequest claim;
  std::shared_ptr<environment_detail::WorkspaceCopies> copies;
  auto env = Parse("{\"type\":\"openai_hosted\",\"environment_id\":\"" + id + "\"}");
  Q4T_CHECK(environment_detail::PrepareAttachment(reopened, Access(), env,
      "agent_session_expired", Parse("[]"), &claim, &copies).http_status == 409);
  return true;
}

Q4T_TEST(hosted_workspace_sdk_retries_only_read_matching_creation_receipts) {
  Fixture f;
  const std::string path = "/v1/agents/environments";
  const std::string body = R"({"environment":{"type":"openai_hosted"}})";
  std::string first_id;
  {
    ObjectStore db(f.options);
    auto created =
        HandleHostedEnvironment(db, "POST", path, body, Access(), "once");
    Q4T_CHECK(Ok(created) && created.http_status == 201);
    first_id = created.value.GetString("id");
  }
  ObjectStore db(f.options);
  for (const auto* key : {"", "missing", "once"}) {
    const auto access =
        std::string_view(key) == "once" ? Access("client:beta") : Access();
    auto denied = HandleHostedEnvironment(db, "POST", path, body, access, key,
                                          true, true);
    Q4T_CHECK(denied.http_status == 409 &&
              denied.code == "stored_write_outcome_unknown");
  }
  auto replay = HandleHostedEnvironment(db, "POST", path, body, Access(),
                                        "once", true, true);
  Q4T_CHECK(Ok(replay) && replay.http_status == 201 &&
            replay.value.GetString("id") == first_id);
  const auto other = R"({"environment":{"type":"openai_hosted","files":[]}})";
  auto conflict = HandleHostedEnvironment(db, "POST", path, other, Access(),
                                          "once", true, true);
  Q4T_CHECK(conflict.http_status == 409 &&
            conflict.code == "idempotency_key_conflict");
  auto list = HandleHostedEnvironment(db, "GET", path, "", Access(), "");
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.size() == 1);
  auto second =
      HandleHostedEnvironment(db, "POST", path, body, Access(), "missing");
  Q4T_CHECK(Ok(second) && second.value.GetString("id") != first_id);
  return true;
}

Q4T_TEST(hosted_workspace_owns_uploaded_bytes_after_source_deletion) {
  Fixture f;
  const std::string root = "/v1/agents/environments";
  std::string environment, uploaded;
  {
    ObjectStore store(f.options);
    const BinaryAccess access{Access().scope, Access().deadline, {}};
    FileUpload upload(store, access, "multipart/form-data; boundary=f");
    Q4T_CHECK(Ok(upload.Feed(
        "--f\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nuser_data\r\n"
        "--f\r\nContent-Disposition: form-data; name=\"file\"; filename=\"record\"\r\n\r\n",
        access.deadline)));
    Q4T_CHECK(Ok(upload.Feed(std::string_view("q\0t", 3), access.deadline)));
    Q4T_CHECK(Ok(upload.Feed("\r\n--f--\r\n", access.deadline)));
    auto file = upload.Finish();
    Q4T_CHECK(Ok(file));
    uploaded = file.value.GetString("id");
    const auto body = "{\"environment\":{\"type\":\"openai_hosted\",\"files\":["
        "{\"type\":\"file_id\",\"path\":\"/workspace/record\",\"file_id\":\"" + uploaded + "\"}]}}";
    Q4T_CHECK(HandleHostedEnvironment(store, "POST", root, body,
                                      Access("client:peer"), "").http_status == 404);
    auto warm = HandleHostedEnvironment(store, "POST", root, body, Access(), "");
    Q4T_CHECK(Ok(warm));
    environment = warm.value.GetString("id");
    Q4T_CHECK(warm.value.GetArray("files")->array.front().GetString("file_id") == uploaded);
    Q4T_CHECK(Ok(Files(store).Erase(access, uploaded)));
  }
  ObjectStore reopened(f.options);
  ObjectRequest read;
  read.kind = ObjectKind::kEnvironment;
  read.id = environment;
  read.scope = Access().scope;
  auto row = reopened.Execute(read, Access().deadline);
  Q4T_CHECK(Ok(row));
  Json snapshot;
  const auto& envelope = *row.value.Find("data")->Find("sealed_definition");
  Q4T_CHECK(Ok(environment_detail::OpenDefinition(
      reopened, Access(), environment, envelope, &snapshot)));
  const auto& file = snapshot.GetArray("files")->array.at(0);
  Q4T_CHECK(file.GetString("type") == "inline" && file.GetString("data") == "cQB0");
  Q4T_CHECK(!environment_detail::OpenDefinition(
      reopened, Access("client:peer"), environment, envelope, &snapshot).ok());
  return true;
}

Q4T_TEST(hosted_workspace_failed_prewarm_preserves_receipt_and_scope) {
  Fixture f;
  const auto access = Access("client:alpha");
  const std::string root = "/v1/agents/environments";
  const auto request = [](const std::string& id) {
    return "{\"environment\":{\"type\":\"openai_hosted\",\"files\":["
           "{\"type\":\"file_id\",\"path\":\"/workspace/release\",\"file_id\":\"" +
           id + "\"}]}}";
  };
  std::string source, failed;
  {
    ObjectStore db(f.options);
    BinaryAccess io{access.scope, access.deadline, {}};
    auto file = UploadReleaseFixture(db, io);
    Q4T_CHECK(Ok(file) && file.value.GetInt("bytes") == 4);
    source = file.value.GetString("id");
    // Simulate an inconsistent stored length in this fixture's owned file.
    // The chunk manifest is still valid and retains its original bytes.
    ObjectRequest change;
    change.scope = access.scope;
    change.kind = ObjectKind::kFile;
    change.id = source;
    auto row = db.Execute(change, access.deadline);
    Q4T_CHECK(Ok(row));
    change.data = *row.value.Find("data");
    auto metadata = *change.data.Find("file");
    Set(&metadata, "bytes", Parse("3"));
    Set(&change.data, "file", std::move(metadata));
    change.expected_revision = row.value.GetInt("revision");
    change.created_at = row.value.GetInt("created_at");
    change.expires_at = row.value.GetInt("expires_at");
    change.operation = ObjectOperation::kPut;
    Q4T_CHECK(Ok(db.Execute(change, access.deadline)));
    BinaryRead read;
    Q4T_CHECK(Files(db).Open(io, source, &read, nullptr).code ==
              "file_state_invalid");
    auto create = [&](const std::string& body, const StateAccess& client) {
      return HandleHostedEnvironment(db, "POST", root, body, client, "prewarm");
    };
    Q4T_CHECK(create(request(source), Access("client:beta")).http_status == 404);
    Q4T_CHECK(create(request("file_missing"), access).http_status == 404);
    auto result = create(request(source), access);
    Q4T_CHECK(Ok(result) && result.http_status == 201 &&
              result.value.GetString("status") == "failed");
    failed = result.value.GetString("id");
    Q4T_CHECK(create(request("file_missing"), access).http_status == 409);
  }
  ObjectStore reopened(f.options);
  auto replay = HandleHostedEnvironment(reopened, "POST", root, request(source),
                                        access, "prewarm");
  auto view = HandleHostedEnvironment(reopened, "GET", root + "/" + failed, "",
                                      access, "");
  Q4T_CHECK(Ok(view) && Ok(replay) && view.value.GetString("id") == failed &&
            OutputJson(view.value) == OutputJson(replay.value));
  auto list = HandleHostedEnvironment(reopened, "GET", root, "", access, "");
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.empty());
  ObjectRequest row;
  row.scope = access.scope;
  row.kind = ObjectKind::kEnvironment;
  row.id = failed;
  auto retained = reopened.Execute(row, access.deadline);
  Q4T_CHECK(Ok(retained));
  auto data = *retained.value.Find("data");
  Q4T_CHECK(environment_detail::ValidFailedPreparation(data));
  const auto graph = InspectObjectRetention("environment", data);
  Q4T_CHECK(!graph.uncertain && graph.references.empty() &&
            retained.value.GetInt("expires_at") >= data.GetInt("failed_at") + 86400);
  Set(&data, "q4t_webhook_deferred", Parse(R"({"operation":"put"})"));
  Q4T_CHECK(!InspectObjectRetention("environment", data).uncertain);
  Set(&data, "input_snapshots", Parse("[]"));
  Q4T_CHECK(InspectObjectRetention("environment", data).uncertain);
  const auto binding = Parse("{\"type\":\"openai_hosted\",\"environment_id\":\"" +
                             failed + "\"}");
  ObjectRequest attachment;
  std::shared_ptr<environment_detail::WorkspaceCopies> copies;
  Q4T_CHECK(environment_detail::PrepareAttachment(
      reopened, access, binding, "agent_session_test", Parse("[]"),
      &attachment, &copies).code == "environment_not_ready");
  const auto handoff = std::filesystem::path(f.options.directory).parent_path();
  std::ofstream out(handoff / "handoff.json");
  out << "{\"tenant\":\"alpha\",\"source\":\"" << source << "\"}\n";
  Q4T_CHECK(out.good());
  return true;
}

Q4T_TEST(hosted_workspace_missing_or_damaged_pinned_chunk_fails_only_prewarm) {
  Fixture f;
  ObjectStore db(f.options);
  const auto access = Access();
  const BinaryAccess io{access.scope, access.deadline, {}};
  auto file = UploadReleaseFixture(db, io);
  Q4T_CHECK(Ok(file));
  const auto source = file.value.GetString("id");
  BinaryRead pin;
  Q4T_CHECK(Ok(Files(db).Open(io, source, &pin)) &&
            pin.manifest.chunks.size() == 1);
  ObjectRequest chunk;
  chunk.scope = access.scope;
  chunk.kind = ObjectKind::kToolRun;
  chunk.id = pin.manifest.chunks.front().id;
  Q4T_CHECK(Ok(BinaryStore(db).Close(io, &pin)));
  const std::string body = "{\"environment\":{\"type\":\"openai_hosted\","
      "\"files\":[{\"type\":\"file_id\",\"path\":\"/workspace/release\","
      "\"file_id\":\"" + source + "\"}]}}";
  for (const bool missing : {false, true}) {
    auto stored = db.Execute(chunk, access.deadline);
    Q4T_CHECK(Ok(stored));
    auto mutation = chunk;
    mutation.operation = missing ? ObjectOperation::kErase : ObjectOperation::kPut;
    mutation.expected_revision = stored.value.GetInt("revision");
    mutation.data = *stored.value.Find("data");
    if (!missing) Set(&mutation.data, "base64", Parse(R"("AAAAAA==")"));
    Q4T_CHECK(Ok(db.Execute(mutation, access.deadline)));
    auto result = HandleHostedEnvironment(db, "POST", "/v1/agents/environments",
                                          body, access, "");
    Q4T_CHECK(Ok(result) && result.value.GetString("status") == "failed");
  }
  const std::string root = "/v1/agents/environments";
  const std::string empty = R"({"environment":{"type":"openai_hosted"}})";
  const StateAccess cancelled{access.scope, access.deadline, [] { return true; }};
  Q4T_CHECK(!HandleHostedEnvironment(db, "POST", root, empty, cancelled, "retry").ok());
  auto retry = HandleHostedEnvironment(db, "POST", root, empty, access, "retry");
  Q4T_CHECK(Ok(retry) && retry.value.GetString("status") == "ready");
  return true;
}

Q4T_TEST(hosted_workspace_large_files_copy_survives_source_deletion_and_collection) {
  Fixture f;
  const std::string root = "/v1/agents/environments";
  std::string bytes((1 << 20) + 17, 'w');
  bytes.front() = '\0';
  bytes.back() = '\xff';
  std::string workspace, source;
  const auto cutoff = std::time(nullptr) - 60;
  StateAccess access{Access().scope, Clock::now() + 45s, {}};
  {
    ObjectStore store(f.options);
    const BinaryAccess io{access.scope, access.deadline, {}};
    FileUpload upload(store, io, "multipart/form-data; boundary=x");
    Q4T_CHECK(Ok(upload.Feed("--x\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nuser_data\r\n"
        "--x\r\nContent-Disposition: form-data; name=\"file\"; filename=\"large.bin\"\r\n\r\n", access.deadline)));
    Q4T_CHECK(Ok(upload.Feed(std::string_view(bytes).substr(0, 712345), access.deadline)));
    Q4T_CHECK(Ok(upload.Feed(std::string_view(bytes).substr(712345), access.deadline)));
    Q4T_CHECK(Ok(upload.Feed("\r\n--x--\r\n", access.deadline)));
    auto file = upload.Finish();
    Q4T_CHECK(Ok(file));
    source = file.value.GetString("id");
    const auto body = "{\"environment\":{\"type\":\"openai_hosted\",\"files\":["
      "{\"type\":\"file_id\",\"path\":\"/workspace/outputs/data\",\"file_id\":\"" + source + "\"}]}}";
    auto created = HandleHostedEnvironment(store, "POST", root, body, access, "");
    Q4T_CHECK(Ok(created));
    workspace = created.value.GetString("id");
    Q4T_CHECK(Ok(Files(store).Erase(io, source)));
    ObjectRequest orphan;
    orphan.operation = ObjectOperation::kPut;
    orphan.kind = ObjectKind::kConversationItem;
    orphan.scope = access.scope;
    orphan.id = "item_copy_unrelated";
    orphan.created_at = cutoff - 1;
    orphan.ttl_seconds = 0;
    orphan.data = Parse(R"({"item":{"type":"message","role":"user","content":"old"}})");
    Q4T_CHECK(Ok(store.Execute(orphan, access.deadline)));
  }
  ObjectStore store(f.options);
  ObjectRequest req;
  req.kind = ObjectKind::kEnvironment;
  req.scope = access.scope;
  req.id = workspace;
  auto row = store.Execute(req, access.deadline);
  Q4T_CHECK(Ok(row));
  const auto& record = *row.value.Find("data");
  const auto& file = record.Find("resource")->GetArray("files")->array.at(0);
  Q4T_CHECK(file.GetInt("size_bytes") == static_cast<int64_t>(bytes.size()));
  const auto* refs = record.GetArray("input_snapshots");
  Q4T_CHECK(refs && refs->array.size() == 1);
  auto gc = store.Retention(cutoff, 128, {}, access.deadline);
  Q4T_CHECK(Ok(gc) && gc.value.GetInt("eligible_objects") == 1 &&
            gc.value.GetArray("candidates")->array.at(0).GetString("id") == "item_copy_unrelated");
  auto applied = store.Retention(cutoff, 128, gc.value.GetString("plan_sha256"), access.deadline);
  Q4T_CHECK(Ok(applied) && applied.value.GetInt("deleted_objects") == 1);
  std::string got;
  auto read = [&](const std::string& id, const Json& metadata) {
    got.clear();
    return environment_detail::ReadWorkspaceCopy(store, access, id, record, metadata,
        [&](std::string_view chunk) { got.append(chunk); return ObjectReply{}; });
  };
  Q4T_CHECK(Ok(read(workspace, file)) && got == bytes);
  Q4T_CHECK(!read("environment_other", file).ok() && got.empty());
  auto changed = file;
  Set(&changed, "id", Parse("\"file_swap\""));
  Q4T_CHECK(!read(workspace, changed).ok() && got.empty());
  InputSnapshotRef ref;
  Q4T_CHECK(ParseInputSnapshotReference(*refs->array[0].Find("snapshot"), &ref));
  InputSnapshot private_copy;
  Q4T_CHECK(Ok(InputSnapshotStore(store).Read(
      {access.scope,access.deadline,{}}, ref, refs->array[0].GetString("binding_sha256"),
      InputSnapshotLimits{}, &private_copy)));
  Q4T_CHECK(private_copy.parts.size() == 2 &&
            private_copy.parts[0].starts_with("q4t1:") &&
            private_copy.parts[0].find(std::string(80,'w')) == std::string::npos);
  return true;
}

Q4T_TEST(agent_session_heartbeat_preserves_the_next_event_boundary) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ResponsesExecution idle(objects);
  const auto request =
      Parse(R"({"agent":{"model":"cpu"},"environment":{"type":"openai_hosted"}})");
  auto opened = PrepareAgentSessionExecution(objects, request, Config(), Access(),
                                             std::time(nullptr), idle);
  Q4T_CHECK(Ok(opened));
  const auto path =
      "/v1/agents/sessions/" + opened.value.GetString("id") + "/events";
  int sockets[2];
  Q4T_CHECK(::socketpair(AF_UNIX, SOCK_STREAM, 0, sockets) == 0);
  ClientAdmission clients;
  auto access = Access();
  access.deadline = Clock::now() + 15s;
  access.cancelled = [&] {
    char pending[4096];
    const auto size =
        ::recv(sockets[1], pending, sizeof(pending), MSG_PEEK | MSG_DONTWAIT);
    return size > 0 &&
           std::string_view(pending, size).contains(": keepalive\r\n");
  };
  {
    detail::HttpResponseContext http(sockets[0]);
    ServeAgentSession(sockets[0], objects, clients, nullptr, "GET", path, "",
                      Config(), access, false);
  }
  ::close(sockets[0]);
  char buffer[1024];
  std::string wire;
  ssize_t count;
  while ((count = ::read(sockets[1], buffer, sizeof(buffer))) > 0)
    wire.append(buffer, static_cast<size_t>(count));
  ::close(sockets[1]);
  Q4T_CHECK(count == 0 && wire.starts_with("HTTP/1.1 200 "));
  Q4T_CHECK(wire.contains(": keepalive\r\n"));
  Q4T_CHECK(!wire.contains(": keepalive\r\n\r\n"));
  return true;
}

Q4T_TEST(hosted_workspace_session_turn_and_file_commit_share_revision) {
  Fixture f;
  ObjectStore store(f.options);
  const std::string root = "/v1/agents/environments";
  ResponsesExecution idle(store);
  auto request = Parse(R"({"agent":{"model":"cpu"},"environment":{"type":"openai_hosted"}})");
  auto empty_stream = request;
  Set(&empty_stream, "stream", Parse("true"));
  auto missing = PrepareAgentSessionExecution(store, empty_stream, Config(), Access(),
                                              std::time(nullptr), idle);
  Q4T_CHECK(missing.http_status == 400 && missing.value.GetString("param") == "input" &&
            !idle.Prepared());
  auto opened = PrepareAgentSessionExecution(store, request, Config(), Access(),
                                             std::time(nullptr), idle);
  Q4T_CHECK(Ok(opened) && !idle.Prepared());
  const auto id = opened.value.GetString("id");
  const auto env = opened.value.Find("environment")->GetString("id");
  const auto files = root + "/" + env + "/files";
  auto change = [&](std::string path, std::string data = "YQ==") {
    auto body = "{\"type\":\"inline\",\"path\":\"/workspace/" + path +
                "\",\"data\":\"" + data + "\"}";
    return HandleHostedEnvironment(store, "POST", files, body, Access(), "");
  };
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
  Q4T_CHECK(view.session.GetString("status") == "idle" && view.turns.array.empty());
  Q4T_CHECK(ReadAgentSessionTurn(store, id, "turn_unknown", Access(), &view).http_status == 404);
  AgentEventCursor cursor;
  Json events;
  bool settled = false;
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor, &events,
                                        &settled)) &&
            settled && events.array.size() == 3 &&
            events.array[1].GetString("type") ==
                "agent.session.environment.connected" &&
            events.array[1].GetString("session_id") == id &&
            events.array[1].Find("environment")->GetString("id") ==
                view.session.Find("environment")->GetString("id") &&
            events.array[1].Find("turn_id")->IsNull() &&
            events.array.front().GetString("type") == "agent.session.created" &&
            events.array.back().GetString("type") == "agent.session.idle");
  const auto delayed = HandleHostedEnvironment(
      store, "POST", files,
      R"({"type":"inline","path":"/workspace/a/z","data":"eg=="})", Access(),
      "", false, true);
  Q4T_CHECK(delayed.http_status == 409 &&
            delayed.code == "stored_write_outcome_unknown");
  Q4T_CHECK(Ok(change("a/z")) && Ok(change("a.x")) && Ok(change("a/b", "")));
  Q4T_CHECK(change("a").http_status == 400);
  auto page = [&](std::string query) {
    return HandleHostedEnvironment(store, "GET", files + query, "", Access(), "");
  };
  auto empty = page("?path=/workspace/absent");
  Q4T_CHECK(Ok(empty) && empty.value.GetString("object") == "page" &&
            empty.value.GetArray("data")->array.empty() &&
            !empty.value.GetBool("has_more") && empty.value.Find("next")->IsNull());
  auto first = page("?order=asc&limit=2");
  Q4T_CHECK(Ok(first) && first.value.GetString("object") == "page" &&
            first.value.GetBool("has_more"));
  auto rows = first.value.GetArray("data");
  Q4T_CHECK(rows->array.at(0).GetString("object") == "agent.environment.file" &&
            rows->array.at(0).GetString("environment_id") == env &&
            rows->array.at(0).GetString("path") == "/workspace/a/b" &&
            rows->array.at(1).GetString("path") == "/workspace/a/z");
  auto token = first.value.GetString("next");
  auto next = page("?order=asc&limit=2&page=" + token);
  Q4T_CHECK(Ok(next) && next.value.GetString("object") == "page" &&
            !next.value.GetBool("has_more") && next.value.Find("next")->IsNull() &&
            next.value.GetArray("data")->array.at(0).GetString("path") == "/workspace/a.x");
  Q4T_CHECK(page("?limit=2&page=" + token).http_status == 400);
  const auto message = Parse(R"({"events":[{"type":"agent.session.input.message",
      "input":[{"role":"user","content":[{"type":"input_text","text":"records"}]}]}]})");
  bool replay = false;
  auto prepare = [&](ResponsesExecution& run) {
    return PrepareAgentSessionEvents(store, id, message, "first-turn", Config(),
                                     Access(), run, &replay);
  };
  auto begin = [&](ResponsesExecution& run) {
    run.BindBackgroundControl(std::make_shared<RequestControl>(
        run.Id(), "", Clock::now() + 5s));
    std::string wire;
    return run.Begin(&wire);
  };
  ResponsesExecution stale(store);
  Q4T_CHECK(Ok(prepare(stale)) && !replay);
  Q4T_CHECK(Ok(change("a/b", "YWJj")));
  Q4T_CHECK(begin(stale).http_status == 409 &&
            ResponsesState(store).Retrieve(stale.Id(), Access()).http_status == 404);
  ResponsesExecution first_turn(store);
  Q4T_CHECK(Ok(prepare(first_turn)) && Ok(begin(first_turn)));
  Q4T_CHECK(change("racing").http_status == 409 && Ok(page("")));
  std::string wire;
  Q4T_CHECK(Ok(first_turn.StartRunning(&wire)) &&
            Ok(first_turn.Finish(false, 0, {2, 0, 0, 0}, std::time(nullptr), &wire)));
  Q4T_CHECK(Ok(change("after", "")));
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
  Q4T_CHECK(view.session.Find("environment")->GetArray("files")->array.size() == 4);
  return true;
}

Q4T_TEST(hosted_artifacts_publish_immutable_outputs_and_paginate_after_reopen) {
  Fixture f;
  const auto create = Parse(R"({"agent":{"model":"cpu"},"environment":{
      "type":"openai_hosted","files":[
        {"type":"inline","path":"/workspace/outputs/result","data":"cQB0"},
        {"type":"inline","path":"/workspace/outputs/empty","data":""},
        {"type":"inline","path":"/workspace/private","data":"cQ=="}]}})");
  const auto event = Parse(R"({"events":[{"type":"agent.session.input.message",
      "input":[{"role":"user","content":[{"type":"input_text","text":"read"}]}]}]})");
  std::string session, environment, old_id, new_id, empty_id;
  auto page = [&](ObjectStore& store, const Json& query) {
    bool sent = false;
    return agent_detail::HandleArtifacts(store, Access(),
        {AgentSessionRouteKind::kArtifacts, session, {}, {}}, "GET", query, -1,
        &sent);
  };
  {
    ObjectStore store(f.options);
    ResponsesExecution idle(store);
    auto created = PrepareAgentSessionExecution(store, create, Config(), Access(),
                                               std::time(nullptr), idle);
    Q4T_CHECK(Ok(created));
    session = created.value.GetString("id");
    environment = created.value.Find("environment")->GetString("id");
    auto run_turn = [&](const std::string& key, bool incomplete) {
      ResponsesExecution run(store);
      bool replay = false;
      auto ready = PrepareAgentSessionEvents(store, session, event, key, Config(),
                                             Access(), run, &replay);
      if (!Ok(ready) || replay) return false;
      run.BindBackgroundControl(std::make_shared<RequestControl>(
          run.Id(), "", Clock::now() + 5s));
      std::string wire;
      return Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)) &&
             Ok(run.Finish(incomplete, 0, {4, 0, 0, 0}, std::time(nullptr), &wire));
    };
    auto before = page(store, Parse("{}"));
    Q4T_CHECK(Ok(before) && before.value.GetArray("data")->array.empty() &&
              before.value.Find("first_id")->IsNull());
    Q4T_CHECK(run_turn("partial", true));
    auto partial = page(store, Parse("{}"));
    Q4T_CHECK(Ok(partial) && partial.value.GetArray("data")->array.empty());
    Q4T_CHECK(run_turn("first-complete", false));
    auto ascending = page(store, Parse(R"({"order":"asc","limit":1})"));
    Q4T_CHECK(Ok(ascending) && ascending.value.GetBool("has_more"));
    const auto& first = ascending.value.GetArray("data")->array.at(0);
    Q4T_CHECK(first.GetString("path") == "/workspace/outputs/result" &&
              first.GetInt("size_bytes") == 3 && first.GetString("environment_id") == environment);
    old_id = first.GetString("id");
    const auto first_turn = first.GetString("turn_id");
    auto next = page(store, Parse("{\"order\":\"asc\",\"after\":\"" + old_id + "\"}"));
    Q4T_CHECK(Ok(next) && !next.value.GetBool("has_more") &&
              next.value.GetArray("data")->array.size() == 1);
    empty_id = next.value.GetString("first_id");
    Q4T_CHECK(next.value.GetArray("data")->array.front().GetInt("size_bytes", -1) == 0);
    const auto files = "/v1/agents/environments/" + environment + "/files";
    Q4T_CHECK(Ok(HandleHostedEnvironment(store, "POST", files,
        R"({"type":"inline","path":"/workspace/outputs/result","data":"YmFy"})",
        Access(), "")));
    Q4T_CHECK(run_turn("second-complete", false));
    auto both = page(store, Parse("{}"));
    Q4T_CHECK(Ok(both) && both.value.GetArray("data")->array.size() == 4);
    for (const auto& item : both.value.GetArray("data")->array)
      if (item.GetString("path") == "/workspace/outputs/result" &&
          item.GetString("turn_id") != first_turn)
        new_id = item.GetString("id");
    Q4T_CHECK(!new_id.empty() && old_id != new_id);
  }
  ObjectStore store(f.options);
  BinaryStore binary(store);
  BinaryAccess access{Access().scope, Clock::now() + 5s, {}};
  auto verify = [&](const std::string& id, const std::string& expected) {
    BinaryRead read;
    auto result = binary.Open(access, ObjectKind::kToolRun, id, 60, &read);
    if (!Ok(result) || read.manifest.bytes != expected.size()) return false;
    std::string value;
    if (!read.manifest.chunks.empty() && !Ok(binary.Read(access, read, 0, &value)))
      return false;
    return value == expected && Ok(binary.Close(access, &read));
  };
  Q4T_CHECK(verify(old_id, std::string("q\0t", 3)) && verify(new_id, "bar") &&
            verify(empty_id, ""));
  bool sent = false;
  AgentSessionRoute route{AgentSessionRouteKind::kArtifact, session, {}, old_id};
  auto get = [&](const StateAccess& who, std::string_view method) {
    return agent_detail::HandleArtifacts(store, who, route, method, Parse("{}"), -1, &sent);
  };
  Q4T_CHECK(get(Access("client:peer"), "DELETE").http_status == 404);
  auto deleted = get(Access(), "DELETE");
  Q4T_CHECK(Ok(deleted) && deleted.value.GetBool("deleted") &&
            deleted.value.GetString("id") == old_id && !sent);
  Q4T_CHECK(get(Access(), "GET").http_status == 404 && verify(new_id, "bar"));
  auto missing = page(store, Parse("{\"after\":\"" + old_id + "\"}"));
  Q4T_CHECK(missing.http_status == 400 && missing.value.GetString("param") == "after");
  auto filtered = page(store, Parse(R"({"environment_id":"env_other"})"));
  Q4T_CHECK(Ok(filtered) && filtered.value.GetArray("data")->array.empty());
  auto rest = page(store, Parse("{}"));
  Q4T_CHECK(Ok(rest) && rest.value.GetArray("data")->array.size() == 3);
  return true;
}

Q4T_TEST(hosted_workspace_retention_collects_orphan_after_reopen) {
  Fixture f;
  const std::string root = "/v1/agents/environments";
  const auto templates = root + "/templates";
  const auto cutoff = std::time(nullptr) - 30;
  ObjectRequest orphan;
  orphan.kind = ObjectKind::kConversationItem;
  orphan.id = "item_orphan";
  orphan.scope = Access().scope;
  std::string template_id, workspace_id, session_id;
  {
    ObjectStore store(f.options);
    auto item = orphan;
    item.operation = ObjectOperation::kPut;
    item.created_at = cutoff - 1;
    item.ttl_seconds = 0;
    item.data = Parse(R"({"item":{"type":"message","role":"user","content":"old"}})");
    Q4T_CHECK(Ok(store.Execute(item, Access().deadline)));
    auto tmpl = HandleEnvironmentTemplate(store, "POST", templates,
        R"({"files":[{"type":"inline","path":"/workspace/record","data":"cTR0"}]})",
        Access());
    Q4T_CHECK(Ok(tmpl));
    template_id = tmpl.value.GetString("id");
    const auto setup = "{\"environment\":{\"type\":\"openai_hosted\","
                       "\"environment_template_id\":\"" + template_id + "\"}}";
    auto warm = HandleHostedEnvironment(store, "POST", root, setup,
                                        Access(), "gc-replay");
    Q4T_CHECK(Ok(warm));
    workspace_id = warm.value.GetString("id");
    auto request = Parse("{\"agent\":{\"model\":\"cpu\"},\"environment\":{"
                         "\"type\":\"openai_hosted\",\"environment_id\":\"" +
                         workspace_id + "\"}}");
    ResponsesExecution idle(store);
    auto session = PrepareAgentSessionExecution(store, request, Config(),
                                                Access(), cutoff + 30, idle);
    Q4T_CHECK(Ok(session) && !idle.Prepared());
    session_id = session.value.GetString("id");
  }
  ObjectStore reopened(f.options);
  auto plan = reopened.Retention(cutoff, 128, {}, Access().deadline);
  // The encryption keyring has its own internal scope. Only the tenant
  // orphan should appear in the collection plan.
  Q4T_CHECK(Ok(plan) && plan.value.GetInt("eligible_objects") == 1 &&
            plan.value.GetArray("candidates") &&
            plan.value.GetArray("candidates")->array.size() == 1 &&
            plan.value.GetArray("candidates")->array.front().GetString("id") == orphan.id);
  auto apply = reopened.Retention(cutoff, 128, plan.value.GetString("plan_sha256"),
                                  Access().deadline);
  Q4T_CHECK(Ok(apply) && apply.value.GetInt("deleted_objects") == 1 &&
            reopened.Execute(orphan, Access().deadline).http_status == 404);
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(reopened, session_id, "", Access(), &view)) &&
            view.session.GetString("status") == "idle" && view.turns.array.empty());
  Q4T_CHECK(Ok(HandleEnvironmentTemplate(reopened, "GET",
      templates + "/" + template_id, "", Access())));
  auto files = HandleHostedEnvironment(reopened, "GET",
      root + "/" + workspace_id + "/files", "", Access(), "");
  Q4T_CHECK(Ok(files) && files.value.GetArray("data")->array.size() == 1 &&
            files.value.GetArray("data")->array.front().GetInt("size_bytes") == 3);
  return true;
}

Q4T_TEST(
    hosted_workspace_new_standalone_allows_128_sessions_and_legacy_stays_single) {
  Fixture f;
  ObjectStore db(f.options);
  const auto access = Access();
  const std::string root = "/v1/agents/environments";
  const auto fresh = [&] {
    return HandleHostedEnvironment(
        db, "POST", root, R"({"environment":{"type":"openai_hosted"}})",
        Access(), "");
  };
  const auto attach = [&](const std::string& id) {
    auto request = Parse(
        R"({"agent":{"model":"cpu"},"environment":{"type":"openai_hosted"}})");
    auto environment = *request.Find("environment");
    Set(&environment, "environment_id",
        q4t::server::responses_detail::String(id));
    Set(&request, "environment", std::move(environment));
    ResponsesExecution run(db);
    return PrepareAgentSessionExecution(db, request, Config(), Access(),
                                        std::time(nullptr), run);
  };
  auto old = fresh();
  Q4T_CHECK(Ok(old));
  ObjectRequest legacy;
  legacy.kind = ObjectKind::kEnvironment;
  legacy.scope = access.scope;
  legacy.id = old.value.GetString("id");
  auto row = db.Execute(legacy, Access().deadline);
  Q4T_CHECK(Ok(row));
  legacy.operation = ObjectOperation::kPut;
  legacy.data = *row.value.Find("data");
  std::erase_if(legacy.data.object, [](const auto& field) {
    return field.first == "attached_sessions";
  });
  legacy.expected_revision = row.value.GetInt("revision");
  legacy.expires_at = row.value.GetInt("expires_at");
  Q4T_CHECK(Ok(db.Execute(legacy, Access().deadline)));
  Q4T_CHECK(Ok(attach(legacy.id)) && attach(legacy.id).http_status == 409);

  auto standalone = fresh();
  Q4T_CHECK(Ok(standalone));
  const auto id = standalone.value.GetString("id");
  std::vector<std::string> ids;
  for (size_t n = 0; n < 128; ++n) {
    auto session = attach(id);
    Q4T_CHECK(Ok(session));
    ids.push_back(session.value.GetString("id"));
  }
  auto overflow = attach(id);
  Q4T_CHECK(overflow.http_status == 409 &&
            overflow.code == "environment_session_limit");
  const auto file = HandleHostedEnvironment(
      db, "POST", root + "/" + id + "/files",
      R"({"type":"inline","path":"/workspace/shared.txt","data":"cTR0"})",
      Access(), "");
  Q4T_CHECK(Ok(file));
  for (const auto& sid : {ids.front(), ids.back()}) {
    AgentSessionView view;
    Q4T_CHECK(Ok(ReadAgentSessionTurn(db, sid, "", Access(), &view)));
    const auto* files = view.session.Find("environment")->GetArray("files");
    Q4T_CHECK(files && files->array.size() == 1 &&
              files->array[0].GetString("path") == "/workspace/shared.txt");
  }
  return true;
}

namespace {
ObjectRequest WorkspaceRecord(ObjectStore& db, const std::string& id,
                              const StateAccess& access) {
  ObjectRequest change;
  change.kind = ObjectKind::kEnvironment;
  change.id = id;
  change.scope = access.scope;
  auto read = db.Execute(change, access.deadline);
  if (!read.ok()) throw std::runtime_error("Missing fixture workspace");
  change.operation = ObjectOperation::kPut;
  change.data = *read.value.Find("data");
  change.expected_revision = read.value.GetInt("revision");
  change.expires_at = read.value.GetInt("expires_at");
  return change;
}

ObjectReply AttachWorkspace(ObjectStore& db, const StateAccess& access,
                            const std::string& model, const std::string& env) {
  const auto request =
      Parse("{\"agent\":{\"model\":\"" + model +
            "\",\"reasoning\":{\"effort\":\"none\"}},\"environment\":{\"type\":"
            "\"openai_hosted\",\"environment_id\":\"" +
            env + "\"}}");
  auto config = Config();
  config.model = model;
  ResponsesExecution run(db);
  return PrepareAgentSessionExecution(db, request, config, access,
                                      std::time(nullptr), run);
}

ObjectReply SeedAttachedWorkspace(ObjectStore& db, const StateAccess& access,
                                  const std::string& model, std::string* env) {
  const std::string path = "/v1/agents/environments";
  auto prepared = HandleHostedEnvironment(
      db, "POST", path,
      R"({"environment":{"type":"openai_hosted","files":[{"type":"inline","path":"/workspace/outputs/release.txt","data":"NDcyCg=="}]}})",
      access, "");
  if (!prepared.ok()) return prepared;
  *env = prepared.value.GetString("id");
  return AttachWorkspace(db, access, model, *env);
}
}  // namespace

Q4T_TEST(hosted_workspace_pending_files_survive_deletion_and_worker_reopen) {
  Fixture f;
  const auto access = Access("client:alpha");
  const BinaryAccess io{access.scope, access.deadline, {}};
  const std::string root = "/v1/agents/environments";
  std::string id, sid, source, body;
  {
    ObjectStore db(f.options);
    auto file = UploadReleaseFixture(db, io);
    Q4T_CHECK(Ok(file));
    source = file.value.GetString("id");
    body = "{\"environment\":{\"type\":\"openai_hosted\",\"files\":["
        "{\"type\":\"file_id\",\"path\":\"/workspace/a\",\"file_id\":\"" + source +
        "\"},{\"type\":\"file_id\",\"path\":\"/workspace/b\",\"file_id\":\"" + source + "\"}]}}";
    Q4T_CHECK(HandleHostedEnvironment(db, "POST", root, body, Access("client:beta"),
                                      "group", true).http_status == 404);
    auto pending = HandleHostedEnvironment(db, "POST", root, body, access, "group", true);
    Q4T_CHECK(Ok(pending) && pending.value.GetString("status") == "pending");
    id = pending.value.GetString("id");
    auto queued = WorkspaceRecord(db, id, access);
    auto graph = InspectObjectRetention("environment", queued.data);
    Q4T_CHECK(!graph.uncertain && graph.active && graph.references.size() == 1);
    Q4T_CHECK(Ok(Files(db).Erase(io, source)));
    auto session = AttachWorkspace(db, access, "cpu", id);
    Q4T_CHECK(Ok(session));
    sid = session.value.GetString("id");
    auto replay = HandleHostedEnvironment(db, "POST", root, body, access, "group", true);
    Q4T_CHECK(Ok(replay) && replay.value.GetString("id") == id &&
              replay.value.GetString("status") == "pending");
  }
  ObjectStore reopened(f.options);
  auto head = reopened.NextEnvironmentPreparation("", access.deadline);
  Q4T_CHECK(Ok(head) && head.value.GetString("id") == id &&
            !head.value.Has("preparation_sources"));
  AgentEventCursor cursor;
  Json rows;
  bool settled = false;
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(reopened, sid, access, &cursor, &rows, &settled)) &&
            !settled && rows.array.size() == 3 &&
            rows.array[1].GetString("type") == "agent.session.environment.pending");
  Q4T_CHECK(Ok(CompleteEnvironmentPreparation(reopened, access, id)));
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(reopened, sid, access, &cursor, &rows, &settled)) &&
            settled && rows.array.size() == 2 &&
            rows.array[0].GetString("type") == "agent.session.environment.ready" &&
            rows.array[1].GetString("type") == "agent.session.environment.connected");
  auto ready = HandleHostedEnvironment(reopened, "GET", root + "/" + id, "", access, "");
  Q4T_CHECK(Ok(ready) && ready.value.GetString("status") == "connected");
  const auto& files = ready.value.GetArray("files")->array;
  Q4T_CHECK(files.size() == 2 && files.front().GetString("file_id") == source &&
            files.front().GetString("id") != files.back().GetString("id"));
  auto installed = WorkspaceRecord(reopened, id, access);
  Json definition;
  Q4T_CHECK(Ok(environment_detail::OpenDefinition(reopened, access, id,
      *installed.data.Find("sealed_definition"), &definition)));
  for (const auto& file : definition.GetArray("files")->array)
    Q4T_CHECK(file.GetString("data") == "NDc0Cg==");
  Q4T_CHECK(!installed.data.Has("preparation_sources") &&
            reopened.NextEnvironmentPreparation("", access.deadline).value.GetString("id").empty());
  return true;
}

Q4T_TEST(hosted_workspace_pending_index_rotates_clients_and_their_jobs) {
  Fixture f;
  ObjectStore db(f.options);
  for (const auto* scope : {"client:alpha", "client:beta"}) {
    const auto access = Access(scope);
    const BinaryAccess io{access.scope, access.deadline, {}};
    const auto upload = UploadReleaseFixture(db, io);
    Q4T_CHECK(Ok(upload));
    const auto id = upload.value.GetString("id");
    const auto input = "{\"environment\":{\"type\":\"openai_hosted\",\"files\":["
        "{\"type\":\"file_id\",\"path\":\"/workspace/a\",\"file_id\":\"" + id +
        "\"},{\"type\":\"file_id\",\"path\":\"/workspace/b\",\"file_id\":\"" + id + "\"}]}}";
    for (int i = 0; i < 2; ++i)
      Q4T_CHECK(Ok(HandleHostedEnvironment(db, "POST", "/v1/agents/environments",
                                           input, access, "", true)));
  }
  std::string cursor;
  std::set<std::string> jobs;
  std::vector<std::string> owners;
  for (int i = 0; i < 4; ++i) {
    auto item = db.NextEnvironmentPreparation(cursor, Access().deadline);
    Q4T_CHECK(Ok(item) && jobs.insert(item.value.GetString("id")).second);
    owners.push_back(item.value.GetString("owner"));
    cursor = item.value.GetString("after");
  }
  Q4T_CHECK(owners[0] != owners[1] && owners[0] == owners[2] &&
            owners[1] == owners[3]);
  return true;
}

Q4T_TEST(hosted_workspace_expired_preparation_releases_valid_source_pins) {
  Fixture f;
  ObjectStore db(f.options);
  const auto access = Access();
  const BinaryAccess io{access.scope, access.deadline, {}};
  const auto uploaded = UploadReleaseFixture(db, io);
  Q4T_CHECK(Ok(uploaded));
  const auto id = uploaded.value.GetString("id");
  const auto body = "{\"environment\":{\"type\":\"openai_hosted\",\"files\":["
      "{\"type\":\"file_id\",\"path\":\"/workspace/a\",\"file_id\":\"" + id +
      "\"},{\"type\":\"file_id\",\"path\":\"/workspace/b\",\"file_id\":\"" + id + "\"}]}}";
  for (const bool expired : {false, true}) {
    auto pending = HandleHostedEnvironment(db, "POST", "/v1/agents/environments",
                                           body, access, "", true);
    Q4T_CHECK(Ok(pending));
    const auto env = pending.value.GetString("id");
    auto change = WorkspaceRecord(db, env, access);
    const auto pin = change.data.GetArray("preparation_sources")->array[0].GetString("pin");
    if (expired) Set(&change.data, "prepare_before", Parse("1"));
    else Set(&change.data, "sealed_definition", Parse(R"("invalid")"));
    Q4T_CHECK(Ok(db.Execute(change, access.deadline)) &&
              Ok(CompleteEnvironmentPreparation(db, access, env)));
    auto terminal = WorkspaceRecord(db, env, access);
    Q4T_CHECK(environment_detail::ValidFailedPreparation(terminal.data));
    Q4T_CHECK(terminal.data.GetString("failure_code") ==
              (expired ? "workspace_preparation_expired" : "workspace_definition_invalid"));
    BinaryRead closed;
    Q4T_CHECK(BinaryStore(db).ResumeRead(io, ObjectKind::kFile, id, pin, &closed)
                  .http_status == 404);
  }
  return true;
}

Q4T_TEST(hosted_workspace_pending_checksum_failure_reaches_session_subscription) {
  Fixture f;
  const auto access = Access("client:alpha");
  const BinaryAccess io{access.scope, access.deadline, {}};
  const std::string root = "/v1/agents/environments";
  ObjectStore db(f.options);
  auto file = UploadReleaseFixture(db, io);
  Q4T_CHECK(Ok(file));
  const auto source = file.value.GetString("id");
  BinaryRead pin;
  Q4T_CHECK(Ok(Files(db).Open(io, source, &pin)) && pin.manifest.chunks.size() == 1);
  ObjectRequest bad;
  bad.kind = ObjectKind::kToolRun;
  bad.id = pin.manifest.chunks.front().id;
  bad.scope = access.scope;
  auto stored = db.Execute(bad, access.deadline);
  Q4T_CHECK(Ok(stored));
  bad.operation = ObjectOperation::kPut;
  bad.expected_revision = stored.value.GetInt("revision");
  bad.data = *stored.value.Find("data");
  Set(&bad.data, "base64", Parse(R"("AAAAAA==")"));
  Q4T_CHECK(Ok(db.Execute(bad, access.deadline)));
  Q4T_CHECK(Ok(BinaryStore(db).Close(io, &pin)));
  const auto body = "{\"environment\":{\"type\":\"openai_hosted\",\"files\":["
      "{\"type\":\"file_id\",\"path\":\"/workspace/a\",\"file_id\":\"" + source +
      "\"},{\"type\":\"file_id\",\"path\":\"/workspace/b\",\"file_id\":\"" + source + "\"}]}}";
  auto queued = HandleHostedEnvironment(db, "POST", root, body, access, "bad", true);
  Q4T_CHECK(Ok(queued) && queued.value.GetString("status") == "pending");
  const auto id = queued.value.GetString("id");
  auto session = AttachWorkspace(db, access, "cpu", id);
  Q4T_CHECK(Ok(session));
  const auto sid = session.value.GetString("id");
  AgentEventCursor cursor;
  Q4T_CHECK(Ok(OpenAgentEventSubscription(db, sid, access, &cursor)));
  Q4T_CHECK(Ok(CompleteEnvironmentPreparation(db, access, id)));
  Json rows;
  bool settled = false;
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(db, sid, access, &cursor, &rows, &settled)) &&
            rows.array.size() == 1 &&
            rows.array[0].GetString("type") == "agent.session.environment.failed" &&
            rows.array[0].Find("environment")->Find("error")->GetString("code") ==
                "workspace_source_invalid");
  auto result = HandleHostedEnvironment(db, "POST", root, body, access, "bad", true);
  Q4T_CHECK(Ok(result) && result.value.GetString("status") == "failed");
  const auto record = WorkspaceRecord(db, id, access);
  auto graph = InspectObjectRetention("environment", record.data);
  Q4T_CHECK(!graph.uncertain && graph.references == std::vector<std::string>{sid});
  const auto handoff = std::filesystem::path(f.options.directory).parent_path();
  std::ofstream out(handoff / "handoff.json");
  out << "{\"tenant\":\"alpha\",\"damaged\":\"" << source << "\"}\n";
  Q4T_CHECK(out.good());
  return true;
}

Q4T_TEST(hosted_workspace_checkpoint_preserves_files_and_expires_content) {
  Fixture f;
  const auto access = Access();
  const std::string path = "/v1/agents/environments";
  std::string env, sid;
  {
    ObjectStore db(f.options);
    auto session = SeedAttachedWorkspace(db, access, "cpu", &env);
    Q4T_CHECK(Ok(session));
    sid = session.value.GetString("id");
    auto old = WorkspaceRecord(db, env, access);
    Set(&old.data, "last_activity_at",
        Parse(std::to_string(std::time(nullptr) - 1210)));
    Q4T_CHECK(Ok(db.Execute(old, access.deadline)));
    auto view =
        HandleHostedEnvironment(db, "GET", path + "/" + env, "", access, "");
    Q4T_CHECK(Ok(view) && view.value.GetString("status") == "suspended");
    auto checkpoint = WorkspaceRecord(db, env, access);
    Q4T_CHECK(checkpoint.data.GetInt("checkpoint_until") -
                  checkpoint.data.GetInt("suspended_at") ==
              7 * 24 * 3600);
  }
  ObjectStore db(f.options);
  auto read = HandleHostedEnvironment(db, "GET", path + "/" + env + "/files",
                                      "", access, "");
  Q4T_CHECK(Ok(read) && read.value.GetArray("data")->array.size() == 1);
  auto awake = WorkspaceRecord(db, env, access);
  Q4T_CHECK(awake.data.Find("resource")->GetString("status") == "connected" &&
            !awake.data.Has("checkpoint_until"));
  Set(&awake.data, "last_activity_at",
      Parse(std::to_string(std::time(nullptr) - 1220)));
  Q4T_CHECK(Ok(db.Execute(awake, access.deadline)));
  auto checkpoint = WorkspaceRecord(db, env, access);
  Q4T_CHECK(checkpoint.data.Find("resource")->GetString("status") ==
            "suspended");
  Set(&checkpoint.data, "checkpoint_until",
      Parse(std::to_string(std::time(nullptr) - 1)));
  Q4T_CHECK(Ok(db.Execute(checkpoint, access.deadline)));
  auto expired = WorkspaceRecord(db, env, access);
  Q4T_CHECK(expired.data.Find("resource")->GetString("status") == "expired" &&
            !expired.data.Has("sealed_definition") &&
            !expired.data.Has("input_snapshots") &&
            !expired.data.Has("_q4t_application_payload"));
  Q4T_CHECK(!InspectObjectRetention("environment", expired.data).uncertain);
  auto barred = HandleHostedEnvironment(db, "GET", path + "/" + env + "/files",
                                        "", access, "");
  Q4T_CHECK(barred.http_status == 409);
  AgentSessionView history;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(db, sid, "", access, &history)) &&
            history.session.GetString("id") == sid);
  return true;
}

Q4T_TEST(hosted_workspace_busy_and_waiting_turns_hold_checkpoint) {
  Fixture f;
  ObjectStore db(f.options);
  const auto access = Access();
  const std::string path = "/v1/agents/environments";
  auto warm = HandleHostedEnvironment(
      db, "POST", path, R"({"environment":{"type":"openai_hosted"}})", access,
      "");
  Q4T_CHECK(Ok(warm));
  const auto env = warm.value.GetString("id");
  auto request = Parse(R"({"agent":{"model":"cpu","tools":[{"type":"function",
    "name":"lookup","description":"Read a record","parameters":{"type":"object",
    "properties":{}}}]},"environment":{"type":"openai_hosted"},
    "input":"Read the record."})");
  auto binding = *request.Find("environment");
  Set(&binding, "environment_id", *warm.value.Find("id"));
  Set(&request, "environment", std::move(binding));
  auto config = Config();
  config.structured = true;
  ResponsesExecution run(db);
  auto session = PrepareAgentSessionExecution(db, request, config, access,
                                              std::time(nullptr), run);
  Q4T_CHECK(Ok(session));
  run.BindBackgroundControl(
      std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 5s));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
  const auto past = Parse(std::to_string(std::time(nullptr) - 1250));
  auto stale = [&] {
    auto mutation = WorkspaceRecord(db, env, access);
    Set(&mutation.data, "last_activity_at", past);
    if (!Ok(db.Execute(mutation, access.deadline))) return std::string{};
    auto view =
        HandleHostedEnvironment(db, "GET", path + "/" + env, "", access, "");
    return view.value.GetString("status");
  };
  Q4T_CHECK(stale() == "connected");
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_record", "lookup", "{}"};
  Q4T_CHECK(run.Append(delta, "null", &wire));
  Q4T_CHECK(Ok(run.Finish(false, 1, {9, 0, 8, 0}, std::time(nullptr), &wire)));
  // A pending call stays live beyond the idle duration even when inference
  // finished before that window. Cancel is new activity by the client.
  ObjectRequest response;
  response.kind = ObjectKind::kResponse;
  response.id = run.Id();
  response.scope = access.scope;
  auto record = db.Execute(response, access.deadline);
  Q4T_CHECK(Ok(record));
  response.data = *record.value.Find("data");
  response.operation = ObjectOperation::kPut;
  response.expected_revision = record.value.GetInt("revision");
  response.expires_at = record.value.GetInt("expires_at");
  Set(&response.data, "agent_turn_finished_at", past);
  Q4T_CHECK(Ok(db.Execute(response, access.deadline)) &&
            stale() == "connected");
  auto cancelled = CancelAgentSessionTurn(
      db, nullptr, session.value.GetString("id"),
      Parse(R"({"events":[{"type":"agent.session.input.cancel"}]})"),
      "cancel-record", access);
  Q4T_CHECK(Ok(cancelled) && stale() == "connected");
  return true;
}

Q4T_TEST(hosted_workspace_detached_checkpoint_leaves_bounded_expiry_receipt) {
  Fixture f;
  ObjectStore db(f.options);
  const auto access = Access();
  std::string env;
  auto session = SeedAttachedWorkspace(db, access, "cpu", &env);
  Q4T_CHECK(Ok(session));
  ObjectRequest owner;
  owner.kind = ObjectKind::kAgentSession;
  owner.id = session.value.GetString("id");
  owner.scope = access.scope;
  auto record = db.Execute(owner, access.deadline);
  Q4T_CHECK(Ok(record));
  owner.operation = ObjectOperation::kErase;
  owner.expected_revision = record.value.GetInt("revision");
  auto disconnected = WorkspaceRecord(db, env, access);
  auto resource = *disconnected.data.Find("resource");
  Set(&resource, "status", Parse(R"("disconnected")"));
  Set(&disconnected.data, "resource", std::move(resource));
  Set(&disconnected.data, "attached_sessions", Parse("[]"));
  Set(&disconnected.data, "last_activity_at",
      Parse(std::to_string(std::time(nullptr) - 1220)));
  const ObjectRequest detach[] = {std::move(owner), std::move(disconnected)};
  Q4T_CHECK(Ok(db.ExecuteBatch(detach, access.deadline)));
  auto checkpoint = WorkspaceRecord(db, env, access);
  Q4T_CHECK(checkpoint.data.Find("resource")->GetString("status") ==
            "suspended");
  Set(&checkpoint.data, "checkpoint_until",
      Parse(std::to_string(std::time(nullptr) - 1)));
  Q4T_CHECK(Ok(db.Execute(checkpoint, access.deadline)));
  auto receipt = WorkspaceRecord(db, env, access);
  Q4T_CHECK(receipt.data.Find("resource")->GetString("status") == "expired" &&
            receipt.expires_at > std::time(nullptr) &&
            receipt.expires_at <= std::time(nullptr) + 86400 &&
            !receipt.data.Has("sealed_definition"));
  return true;
}

Q4T_TEST(hosted_workspace_corrupt_checkpoint_cannot_reactivate) {
  Fixture f;
  ObjectStore db(f.options);
  const auto access = Access();
  const std::string root = "/v1/agents/environments/";
  std::string env;
  Q4T_CHECK(Ok(SeedAttachedWorkspace(db, access, "cpu", &env)));
  auto aged = WorkspaceRecord(db, env, access);
  Set(&aged.data, "last_activity_at",
      Parse(std::to_string(std::time(nullptr) - 1220)));
  Q4T_CHECK(Ok(db.Execute(aged, access.deadline)));
  auto broken = WorkspaceRecord(db, env, access);
  Q4T_CHECK(broken.data.Find("resource")->GetString("status") == "suspended");
  Set(&broken.data, "sealed_definition", Parse(R"("damaged-checkpoint")"));
  Q4T_CHECK(Ok(db.Execute(broken, access.deadline)));
  auto files =
      HandleHostedEnvironment(db, "GET", root + env + "/files", "", access, "");
  Q4T_CHECK(!files.ok());
  auto after = WorkspaceRecord(db, env, access);
  Q4T_CHECK(after.expected_revision == broken.expected_revision + 1 &&
            after.data.Find("resource")->GetString("status") == "suspended");
  return true;
}

Q4T_TEST(hosted_workspace_stream_replays_both_committed_transitions) {
  Fixture f;
  const auto access = Access();
  std::string env, sid, sibling;
  AgentEventCursor first, second;
  {
    ObjectStore db(f.options);
    auto session = SeedAttachedWorkspace(db, access, "cpu", &env);
    Q4T_CHECK(Ok(session));
    sid = session.value.GetString("id");
    auto other = AttachWorkspace(db, access, "cpu", env);
    Q4T_CHECK(Ok(other));
    sibling = other.value.GetString("id");
    Q4T_CHECK(Ok(OpenAgentEventSubscription(db, sid, access, &first)));
    Q4T_CHECK(Ok(OpenAgentEventSubscription(db, sibling, access, &second)));
    Q4T_CHECK(first.environment_sequence == second.environment_sequence &&
              first.environment_sequence > 0);
    auto old = WorkspaceRecord(db, env, access);
    Set(&old.data, "last_activity_at",
        Parse(std::to_string(std::time(nullptr) - 1250)));
    Q4T_CHECK(Ok(db.Execute(old, access.deadline)));
    ObjectRequest get;
    get.kind = ObjectKind::kEnvironment;
    get.scope = access.scope;
    get.id = env;
    auto state = db.Execute(get, access.deadline);
    Q4T_CHECK(Ok(state) &&
              state.value.Find("data")->Find("resource")->GetString("status") ==
                  "suspended");
    ObjectRequest wake;
    Q4T_CHECK(Ok(environment_detail::PrepareWorkspaceActivity(
        db, access, state.value, &wake, sid, "turn_fixture")));
    Q4T_CHECK(Ok(db.Execute(wake, access.deadline)));
  }
  // The subscriber was between polls for both transitions. Reopening the
  // worker must preserve their order and the private turn association.
  ObjectStore db(f.options);
  Json a, b;
  bool settled = false;
  Q4T_CHECK(
      Ok(ReplayAgentSessionEvents(db, sid, access, &first, &a, &settled)));
  Q4T_CHECK(
      Ok(ReplayAgentSessionEvents(db, sibling, access, &second, &b, &settled)));
  Q4T_CHECK(a.array.size() == 2 && b.array.size() == 2 && !settled);
  for (size_t i = 0; i < a.array.size(); ++i) {
    const std::string status = i == 0 ? "suspended" : "connected";
    Q4T_CHECK(a.array[i].GetString("type") ==
                  "agent.session.environment." + status &&
              a.array[i].Find("environment")->GetString("status") == status &&
              a.array[i].Find("environment")->GetString("id") == env);
    Q4T_CHECK(b.array[i].GetString("session_id") == sibling &&
              b.array[i].Find("turn_id")->IsNull() &&
              a.array[i].GetString("event_id") !=
                  b.array[i].GetString("event_id"));
  }
  Q4T_CHECK(a.array[1].GetString("turn_id") == "turn_fixture");
  Q4T_CHECK(
      Ok(ReplayAgentSessionEvents(db, sid, access, &first, &a, &settled)) &&
      a.array.empty());
  Q4T_CHECK(OpenAgentEventSubscription(db, sid, Access("client:peer"), &first)
                .http_status == 404);
  return true;
}

Q4T_TEST(
    hosted_workspace_stream_detects_retention_gap_without_private_payload) {
  Fixture f;
  ObjectStore db(f.options);
  const auto access = Access();
  std::string env;
  Q4T_CHECK(Ok(SeedAttachedWorkspace(db, access, "cpu", &env)));
  auto record = WorkspaceRecord(db, env, access);
  const auto prior = record.data.GetInt("environment_sequence");
  for (size_t i = 0; i <= environment_detail::kEnvironmentEventLimit; ++i)
    environment_detail::AppendEnvironmentStatus(
        &record.data, (i % 2 == 0) ? "suspended" : "connected");
  Q4T_CHECK(Ok(db.Execute(record, access.deadline)));
  ObjectRequest read;
  read.scope = access.scope;
  read.id = env;
  read.kind = ObjectKind::kEnvironment;
  read.operation = ObjectOperation::kEnvironmentEvents;
  read.data = Parse("{}");
  Set(&read.data, "after_sequence", Parse(std::to_string(prior)));
  Q4T_CHECK(db.Execute(read, access.deadline).code ==
            "environment_event_cursor_expired");
  Set(&read.data, "after_sequence", Parse(std::to_string(prior + 1)));
  auto events = db.Execute(read, access.deadline);
  Q4T_CHECK(Ok(events) && events.value.GetArray("events")->array.size() ==
                              environment_detail::kEnvironmentEventLimit);
  for (const auto& row : events.value.GetArray("events")->array)
    Q4T_CHECK(row.object.size() == 2 && row.Has("status") &&
              row.Has("sequence"));
  return true;
}

Q4T_TEST(hosted_workspace_recovery_fixture_uses_persisted_activity_clock) {
  // The recovery client opens this actual, authenticated store under its own
  // lease. Only its preceding activity time is advanced to bound GPU use.
  Fixture f;
  const auto access = Access("client:alpha");
  ObjectStore db(f.options);
  std::string env;
  auto session = SeedAttachedWorkspace(db, access, "qwen3.8-flash-next", &env);
  Q4T_CHECK(Ok(session));
  auto sibling = AttachWorkspace(db, access, "qwen3.8-flash-next", env);
  Q4T_CHECK(Ok(sibling));
  auto change = WorkspaceRecord(db, env, access);
  const auto now = std::time(nullptr);
  Set(&change.data, "last_activity_at", Parse(std::to_string(now - 1200 + 90)));
  Q4T_CHECK(Ok(db.Execute(change, access.deadline)));
  const auto file =
      std::filesystem::path(f.options.directory).parent_path() / "handoff.json";
  std::ofstream out(file);
  out << "{\"tenant\":\"alpha\",\"environment\":\"" << env
      << "\",\"session\":\"" << session.value.GetString("id")
      << "\",\"sibling\":\"" << sibling.value.GetString("id")
      << "\",\"idle_deadline\":" << now + 90 << "}\n";
  Q4T_CHECK(out.good());
  return true;
}

Q4T_TEST(hosted_workspace_two_claims_commit_only_one_session_and_response) {
  Fixture f;
  ObjectStore store(f.options);
  const std::string root = "/v1/agents/environments";
  auto created = HandleHostedEnvironment(store, "POST", root,
      R"({"environment":{"type":"openai_hosted"}})", Access(), "claim");
  Q4T_CHECK(Ok(created));
  const auto env = created.value.GetString("id");
  auto request = Parse("{\"agent\":{\"model\":\"cpu\"},\"input\":\"hello\","
      "\"environment\":{\"type\":\"openai_hosted\",\"environment_id\":\"" + env + "\"}}");
  ResponsesExecution one(store), two(store);
  auto prepare = [&](ResponsesExecution& run) {
    return PrepareAgentSessionExecution(store, request, Config(), Access(),
                                        std::time(nullptr), run);
  };
  auto first = prepare(one), second = prepare(two);
  Q4T_CHECK(Ok(first) && Ok(second));
  std::string wire;
  for (auto* run : {&one, &two})
    run->BindBackgroundControl(std::make_shared<RequestControl>(
        run->Id(), "", Clock::now() + 5s));
  Q4T_CHECK(Ok(one.Begin(&wire)) && two.Begin(&wire).http_status == 409);
  AgentSessionView view;
  Q4T_CHECK(ReadAgentSessionTurn(store, second.value.GetString("id"), "", Access(), &view).http_status == 404);
  Q4T_CHECK(ResponsesState(store).Retrieve(two.Id(), Access()).http_status == 404);
  auto retry = HandleHostedEnvironment(store, "POST", root,
      R"({"environment":{"type":"openai_hosted"}})", Access(), "claim");
  Q4T_CHECK(Ok(retry) && retry.value.GetString("status") == "connected");
  return true;
}

Q4T_TEST(environment_template_http_bounds_apply_to_input_and_count_unicode) {
  using Shape = EnvironmentTemplateShape;
  auto chinese_name = std::string{};
  for (int i = 0; i < 256; ++i) chinese_name += "界";
  for (const auto shape : {Shape::kCreate, Shape::kUpdate}) {
    ChatPlanError error;
    const auto accepts = [&](const Json& value) {
      return ValidateEnvironmentTemplate(value, shape, &error).ok();
    };
    auto definition = Parse(R"({"name":null,"setup_commands":[{"command":""}]})");
    Q4T_CHECK(accepts(definition));
    Set(&definition, "name", Parse("\"" + chinese_name + "\""));
    Q4T_CHECK(accepts(definition));
    Set(&definition, "name", Parse("\"" + chinese_name + "界\""));
    Q4T_CHECK(!accepts(definition) && error.param == "name");
    Q4T_CHECK(!accepts(Parse(R"({"name":""})")));
    Q4T_CHECK(!accepts(Parse(R"({"env":{"":"private"}})")));
    Q4T_CHECK(accepts(Parse(R"({"env":{"项目":"private"}})")));
    auto commands = Parse("[]");
    for (int i = 0; i < 16; ++i) commands.array.push_back(Parse(R"({"command":""})"));
    Set(&definition, "name", {});
    Set(&definition, "setup_commands", commands);
    Q4T_CHECK(accepts(definition));
    commands.array.push_back(commands.array.front());
    Set(&definition, "setup_commands", commands);
    Q4T_CHECK(!accepts(definition) && error.param == "setup_commands");
    Q4T_CHECK(ValidateEnvironmentTemplate(
        definition, Shape::kStoredDefinition, &error));
  }
  return true;
}

Q4T_TEST(environment_template_inline_limits_count_decoded_file_bytes) {
  constexpr size_t limit = 5 * 1024 * 1024;
  std::string at_limit;
  Q4T_CHECK(q4t::io::EncodeBase64(std::string(limit, 'q'), 6990508,
                                   &at_limit));
  const auto single = [&](const std::string& encoded) {
    auto file = Parse(R"({"type":"inline","path":"/workspace/one","data":""})");
    file.object.back().second.str = encoded;
    return file;
  };
  ChatPlanError error;
  auto file = single(at_limit);
  Q4T_CHECK(ValidateEnvironment(file, EnvironmentShape::kFileCreate, &error));
  // One more byte uses the same base64 string length and removes its padding.
  auto over = at_limit;
  Q4T_CHECK(over.back() == '=');
  over.back() = 'A';
  Q4T_CHECK(!ValidateEnvironment(single(over), EnvironmentShape::kFileCreate,
                                 &error) && error.param == "data");
  auto body = Parse(R"({"files":[]})");
  auto& files = body.object.front().second.array;
  files.push_back(file);
  Set(&file, "path", Parse(R"("/workspace/two")"));
  files.push_back(std::move(file));
  for (auto shape : {EnvironmentTemplateShape::kCreate,
                     EnvironmentTemplateShape::kUpdate})
    Q4T_CHECK(ValidateEnvironmentTemplate(body, shape, &error));
  auto third = single("YQ==");
  Set(&third, "path", Parse(R"("/workspace/three")"));
  files.push_back(std::move(third));
  Q4T_CHECK(!ValidateEnvironmentTemplate(body, EnvironmentTemplateShape::kCreate,
                                         &error) &&
            error.param == "files[2].data");
  Q4T_CHECK(ValidateEnvironmentTemplate(
      body, EnvironmentTemplateShape::kStoredDefinition, &error));
  return true;
}

Q4T_TEST(environment_template_max_inline_file_survives_reopen_and_rejects_mixed_parts) {
  Fixture f;
  constexpr size_t file_bytes = 5 * 1024 * 1024;
  std::string encoded;
  Q4T_CHECK(q4t::io::EncodeBase64(std::string(file_bytes, 'q'), 6990508, &encoded));
  auto file = Parse(R"({"type":"inline","path":"/workspace/records","data":""})");
  auto data = *file.Find("data");
  data.str = encoded;
  Set(&file, "data", std::move(data));
  auto definition = Parse(R"({"files":[]})");
  definition.object.front().second.array.push_back(std::move(file));
  const auto root = std::string("/v1/agents/environments/templates");
  const auto access = [] {
    return StateAccess{"client:large-template", Clock::now() + 60s, {}};
  };
  std::string id;
  ObjectRequest orphan;
  orphan.kind = ObjectKind::kConversationItem;
  orphan.id = "item_unrelated";
  orphan.scope = access().scope;
  const auto cutoff = std::time(nullptr) - 30;
  {
    ObjectStore objects(f.options);
    auto put = orphan;
    put.operation = ObjectOperation::kPut;
    put.created_at = cutoff - 1;
    put.ttl_seconds = 0;
    put.data = Parse(R"({"item":{"type":"message","role":"user","content":"old"}})");
    Q4T_CHECK(Ok(objects.Execute(put, access().deadline)));
    auto result = HandleEnvironmentTemplate(objects, "POST", root,
                                            OutputJson(definition), access());
    Q4T_CHECK(Ok(result) && result.http_status == 201);
    id = result.value.GetString("id");
    Q4T_CHECK(result.value.GetArray("files")->array.front().GetInt("size_bytes") ==
              file_bytes);
  }
  ObjectStore objects(f.options);
  auto plan = objects.Retention(cutoff, 128, {}, access().deadline);
  Q4T_CHECK(Ok(plan) && plan.value.GetInt("eligible_objects") == 1 &&
            plan.value.GetArray("candidates")->array.at(0).GetString("id") ==
                orphan.id);
  auto collected = objects.Retention(cutoff, 128, plan.value.GetString("plan_sha256"),
                                     access().deadline);
  Q4T_CHECK(Ok(collected) && collected.value.GetInt("deleted_objects") == 1 &&
            objects.Execute(orphan, access().deadline).http_status == 404);
  ObjectRequest read;
  read.scope = access().scope;
  read.kind = ObjectKind::kEnvironmentTemplate;
  read.id = id;
  auto row = objects.Execute(read, access().deadline);
  Q4T_CHECK(Ok(row));
  const auto sealed = *row.value.Find("data")->Find("sealed_definition");
  Q4T_CHECK(sealed.GetArray("parts") && sealed.GetArray("parts")->array.size() == 2);
  Json opened;
  auto open = [&](const std::string& target, const Json& envelope) {
    return environment_detail::OpenDefinition(objects, access(), target, envelope, &opened);
  };
  Q4T_CHECK(Ok(open(id, sealed)) &&
            opened.GetArray("files")->array.front().GetString("data") == encoded);
  Q4T_CHECK(open(id + "_other", sealed).http_status == 503);
  auto changed = sealed;
  auto parts = *changed.GetArray("parts");
  std::swap(parts.array.front(), parts.array.back());
  Set(&changed, "parts", parts);
  Q4T_CHECK(open(id, changed).http_status == 503);
  parts.array.pop_back();
  Set(&changed, "parts", parts);
  Q4T_CHECK(open(id, changed).http_status == 503);
  const auto path = root + "/" + id;
  auto updated = HandleEnvironmentTemplate(objects, "POST", path,
      R"({"files":null,"name":"cleared"})", access());
  Q4T_CHECK(Ok(updated) && updated.value.GetArray("files")->array.empty());
  row = objects.Execute(read, access().deadline);
  Q4T_CHECK(Ok(row) && row.value.Find("data")->Find("sealed_definition")->IsString());
  return true;
}

Q4T_TEST(environment_template_seals_private_inputs_and_preserves_patch_semantics) {
  Fixture f;
  const std::string root = "/v1/agents/environments/templates";
  std::string id;
  {
    ObjectStore objects(f.options);
    auto created = HandleEnvironmentTemplate(objects, "POST", root,
        R"({"name":"docs","env":{"API_TOKEN":"private-environment-value"},
          "setup_commands":[{"command":"private-setup-token"}],
          "files":[{"type":"inline","path":"/workspace/record","data":"SGVsbG8="}],
          "network":{"access":"restricted","allowed_domains":[],
                     "blocked_domains":["private.example"]},
          "packages":{"python":["pinned-package"]}})", Access());
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    Q4T_CHECK(created.http_status == 201 && id.starts_with("environment_template_") &&
              created.value.GetString("object") == "agent.environment.template");
    const auto path = root + "/" + id;
    auto unchanged = HandleEnvironmentTemplate(objects, "POST", path, "", Access());
    Q4T_CHECK(Ok(unchanged));
    const auto stored = HandleEnvironmentTemplate(objects, "GET", path, "", Access());
    Q4T_CHECK(Ok(stored) && OutputJson(stored.value) ==
                                OutputJson(unchanged.value));
    Q4T_CHECK(HandleEnvironmentTemplate(objects, "POST", path, "null", Access()).http_status == 400);
    Q4T_CHECK(HandleEnvironmentTemplate(objects, "POST", path, "{", Access()).http_status == 400);
    Q4T_CHECK(HandleEnvironmentTemplate(objects, "POST", path, "", Access("client:peer")).http_status == 404);
    auto wire = OutputJson(created.value);
    for (const auto* confidential : {"private-environment-value", "private-setup-token",
                                      "SGVsbG8=", "private.example"})
      Q4T_CHECK(wire.find(confidential) == std::string::npos);
    Q4T_CHECK(created.value.GetArray("files")->array.front().GetInt("size_bytes") == 5);
    Q4T_CHECK(created.value.Find("packages")->GetArray("system")->array.empty());
    ObjectRequest read;
    read.kind = ObjectKind::kEnvironmentTemplate;
    read.scope = Access().scope;
    read.id = id;
    auto row = objects.Execute(read, Access().deadline);
    Q4T_CHECK(Ok(row) && OutputJson(row.value).find("private-setup-token") == std::string::npos);
    std::string plain;
    StateCipherBinding binding{"q4t.agents", "environment", "template_definition", id};
    const auto sealed = row.value.Find("data")->GetString("sealed_definition");
    Q4T_CHECK(Ok(StateCipher(objects).Open(sealed, binding, Access(), &plain)) &&
              Parse(plain).Find("env")->GetString("API_TOKEN") == "private-environment-value");
    binding.item_id += "_other";
    Q4T_CHECK(!StateCipher(objects).Open(sealed, binding, Access(), &plain).ok());
  }
  ObjectStore objects(f.options);
  const auto path = root + "/" + id;
  const auto call = [&](const char* method, const std::string& route,
                        const std::string& body = "", StateAccess access = Access()) {
    return HandleEnvironmentTemplate(objects, method, route, body, access);
  };
  auto updated = call("POST", path, R"({"name":"new","desktop":{"enabled":true}})");
  Q4T_CHECK(Ok(updated) && updated.http_status == 200 && updated.value.GetString("name") == "new" &&
            updated.value.GetArray("files")->array.size() == 1 &&
            updated.value.Find("desktop")->GetBool("enabled"));
  for (const char* bad : {
           R"({"files":[{"type":"inline","path":"/workspace/record","data":"SB=="}]})",
           R"({"files":[{"type":"inline","path":"/record","data":""}]})",
           R"({"files":[{"type":"inline","path":"/workspace/../record","data":""}]})",
           R"({"network":{"access":"enabled","blocked_domains":["example.org"]}})",
           R"({"network":{"access":"disabled","blocked_domains":["example.org"]}})",
           R"({"network":{"access":"restricted","blocked_domains":["*.example.org"]}})",
           R"({"network":{"access":"restricted","allowed_domains":["a.org"],"blocked_domains":["b.org"]}})",
           R"({"packages":{"python":"unexpected"}})"})
    Q4T_CHECK(call("POST", path, bad).http_status == 400);
  for (const bool reverse : {false, true}) {
    auto files = Parse(R"([{"type":"inline","data":"","path":"/workspace/a"},
                           {"type":"inline","data":"","path":"/workspace/a.extra"},
                           {"type":"inline","data":"","path":"/workspace/a/b"}])");
    if (reverse) std::reverse(files.array.begin(), files.array.end());
    auto request = Parse("{}");
    Set(&request, "files", files);
    Q4T_CHECK(call("POST", path, OutputJson(request)).http_status == 400);
  }
  Q4T_CHECK(OutputJson(call("GET", path).value) == OutputJson(updated.value));
  auto reset = call("POST", path, R"({"name":null,"files":null,"desktop":null,"network":null})");
  Q4T_CHECK(Ok(reset) && reset.value.Find("name")->IsNull() &&
            reset.value.GetArray("files")->array.empty() &&
            reset.value.Find("network")->GetString("access") == "disabled" &&
            !reset.value.Find("desktop")->GetBool("enabled"));
  auto second = call("POST", root);
  Q4T_CHECK(Ok(second));
  auto page = call("GET", root+"?limit=1&order=asc");
  Q4T_CHECK(Ok(page) && page.value.GetBool("has_more"));
  auto after = call("GET", root+"?after="+page.value.GetString("last_id")+"&order=asc");
  Q4T_CHECK(Ok(after) && !after.value.GetBool("has_more") &&
            page.value.GetString("last_id") != after.value.GetString("last_id"));
  for (const auto* method : {"GET", "DELETE"})
    Q4T_CHECK(call(method, path, "", Access("client:other")).http_status == 404);
  Q4T_CHECK(call("GET", root, "", Access("client:other")).value.GetArray("data")->array.empty());
  Q4T_CHECK(Ok(call("DELETE", path)) && call("GET", path).http_status == 404);
  return true;
}

Q4T_TEST(agent_session_wire_shapes_follow_the_sdk_transport_fields) {
  ChatPlanError error;
  for (const char* input : {
           R"({"agent":{"model":"cpu"},"environment":{"type":"none"}})",
           R"({"agent_id":"agent_1","environment":{"type":"none"},
               "stream":true,"input":"hello"})"}) {
    Q4T_CHECK(ValidateAgentSession(Parse(input), AgentSessionShape::kCreate,
                                   &error));
  }
  for (const char* input : {
           R"({"agent_id":"agent_1"})",
           R"({"environment":{"type":"none","container_size":"medium"}})",
           R"({"environment":{"type":"none"},"toolHandlers":{}})",
           R"({"environment":{"type":"none"},"stream":"true"})"}) {
    Q4T_CHECK(!ValidateAgentSession(Parse(input), AgentSessionShape::kCreate,
                                    &error));
  }
  Q4T_CHECK(ValidateAgentSession(
      Parse(R"({"id":"as_1","object":"agent.session.deleted","deleted":true})"),
      AgentSessionShape::kDeleted, &error));
  Q4T_CHECK(!ValidateAgentSession(
      Parse(R"({"id":"as_1","object":"agent.deleted","deleted":true})"),
      AgentSessionShape::kDeleted, &error));
  return true;
}

Q4T_TEST(agent_session_prepares_native_input_and_validates_public_snapshot) {
  Fixture f;
  ObjectStore store(f.options);
  AgentSessionStart start;
  auto begin = [&](const Json& request) {
    return PrepareDirectAgentSession(store, request, Config(), Access(), "session_1",
                                     123, &start);
  };
  auto request = Parse(R"({"agent":{"model":"cpu"},
    "environment":{"type":"none"},"input":"project records",
    "metadata":{"project":"q4t"},"spend_control":{"limit":25}})");
  Q4T_CHECK(Ok(begin(request)));
  Q4T_CHECK(start.session.GetString("object") == "agent.session" &&
            start.session.GetString("status") == "in_progress" &&
            start.session.GetInt("last_active_at") == 123);
  Q4T_CHECK(start.session.Find("agent")->GetString("model") == "cpu");
  Q4T_CHECK(start.session.Find("spend_control")->Find("consumed")->IsNull());
  Q4T_CHECK(start.input.array[0].Find("content")->array[0].GetString("text") ==
            "project records");
  for (const char* invalid : {"null", "[]", R"("")",
                               R"([{"role":"user","content":[]}])"}) {
    auto bad = request;
    Set(&bad, "input", Parse(invalid));
    Q4T_CHECK(begin(bad).http_status == 400);
  }
  Set(&request, "stream_options", Parse(R"({"include_obfuscation":false})"));
  Q4T_CHECK(begin(request).value.GetString("param") == "stream_options");
  Set(&request, "stream", Parse("true"));
  Set(&request, "prompt_cache_options", Parse("{}"));
  Q4T_CHECK(Ok(begin(request)) && !start.session.Has("stream_options") &&
            start.session.Find("prompt_cache_options")->GetString("ttl") == "30m");
  for (const auto* invalid : {R"({"include_obfuscation":null})",
                              R"({"include_obfuscation":"false"})", R"({"other":true})",
                              "null"}) {
    auto bad = request;
    Set(&bad, "stream_options", Parse(invalid));
    Q4T_CHECK(begin(bad).http_status == 400);
  }
  for (const auto* invalid : {R"({"ttl":"24h"})", R"({"ttl":null})",
                              R"({"ttl":1800})", R"({"mode":"explicit"})"}) {
    auto bad = request;
    Set(&bad, "prompt_cache_options", Parse(invalid));
    Q4T_CHECK(begin(bad).http_status == 400);
  }
  Set(&request, "spend_control", Parse(R"({"limit":0})"));
  Q4T_CHECK(begin(request).http_status == 400);
  return true;
}

Q4T_TEST(agent_session_snapshot_owns_settings_and_omits_transport_secrets) {
  Fixture f;
  ObjectStore store(f.options);
  auto source = HandleAgentRegistration(
      store, "POST", "/v1/agents", R"({"model":"cpu","name":"records",
        "instructions":"original","tools":[{"type":"mcp","server_label":"docs",
        "transport":{"type":"http","server_url":"https://example.org",
        "headers":{"x-correlation":"private-config"}}}]})", Config(), Access());
  Q4T_CHECK(Ok(source));
  auto request = Parse(R"({"environment":{"type":"none"},"input":"hello",
                            "agent":{"instructions":"one session"}})");
  Set(&request, "agent_id", *source.value.Find("id"));
  Q4T_CHECK(ResolveSessionAgent(store, request, Config(), Access("client:other"))
                .http_status == 404);
  auto snapshot = ResolveSessionAgent(store, request, Config(), Access());
  Q4T_CHECK(Ok(snapshot) && snapshot.value.GetString("name") == "records" &&
            snapshot.value.GetString("instructions") == "one session");
  Q4T_CHECK(!snapshot.value.Has("metadata") &&
            OutputJson(snapshot.value).find("private-config") == std::string::npos);
  auto saved = HandleAgentRegistration(store, "GET",
      "/v1/agents/" + source.value.GetString("id"), "", Config(), Access());
  Q4T_CHECK(Ok(saved) && saved.value.GetString("instructions") == "original" &&
            OutputJson(saved.value).find("private-config") != std::string::npos);
  auto inline_request = Parse(R"({"environment":{"type":"none"},"input":"hi",
    "agent":{"model":"cpu","tools":[{"type":"mcp","server_label":"docs",
    "transport":{"type":"http","server_url":"https://example.org",
    "authorization":"private-inline"}}]}})");
  ChatPlanError error;
  Q4T_CHECK(ValidateAgentSession(inline_request, AgentSessionShape::kCreate,
                                 &error));
  auto ephemeral = ResolveSessionAgent(store, inline_request, Config(), Access());
  Q4T_CHECK(Ok(ephemeral) && ephemeral.value.GetString("id").starts_with("agent_") &&
            OutputJson(ephemeral.value).find("private-inline") == std::string::npos);
  Q4T_CHECK(ResolveSessionAgent(store, Parse("{}"), Config(), Access())
                .http_status == 400);
  return true;
}

Q4T_TEST(agent_session_turn_shares_queue_receipt_and_reopens_native_output) {
  Fixture f;
  const auto request = Parse(R"({"agent":{"model":"cpu"},
    "environment":{"type":"none"},"input":"what is six times seven?"})");
  std::string id, turn, trace_before_restart;
  {
    ObjectStore store(f.options);
    ResponsesExecution run(store);
    auto prepared = PrepareAgentSessionExecution(store, request, Config(), Access(),
                                                 std::time(nullptr), run);
    Q4T_CHECK(Ok(prepared));
    id = prepared.value.GetString("id");
    AgentSessionView view;
    Q4T_CHECK(ReadAgentSessionTurn(store, id, "", Access(), &view).http_status == 404);
    run.BindBackgroundControl(std::make_shared<RequestControl>(
        run.Id(), "", Clock::now() + 5s));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)));
    Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
    turn = view.turn.GetString("id");
    Q4T_CHECK(view.turn.GetString("status") == "queued" &&
              view.items.array.size() == 1 &&
              view.turn.Find("started_at")->IsNull());
    Q4T_CHECK(Ok(run.StartRunning(&wire)));
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kContent;
    delta.text = "42";
    Q4T_CHECK(run.Append(delta, "null", &wire));
    Q4T_CHECK(Ok(run.Finish(false, 0, {12, 1, 2, 0}, std::time(nullptr), &wire)));
    Q4T_CHECK(ResponsesState(store).Erase(run.Id(), Access()).http_status == 409);
    auto traces = ListAgentSessionTraces(store, id, {}, Access());
    Q4T_CHECK(Ok(traces) && traces.value.GetString("first_id") == turn);
    trace_before_restart = OutputJson(traces.value);
  }
  ObjectStore store(f.options);
  auto traces = ListAgentSessionTraces(store, id, {}, Access());
  Q4T_CHECK(Ok(traces) && OutputJson(traces.value) == trace_before_restart);
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, turn, Access(), &view)));
  Q4T_CHECK(view.session.GetString("status") == "idle" &&
            view.turn.GetString("status") == "completed" &&
            view.turn.GetInt("completed_at") >= view.turn.GetInt("started_at") &&
            view.turn.GetInt("started_at") > 0);
  Q4T_CHECK(view.items.array.size() == 2 &&
            view.items.array.back().GetArray("content")->array[0].GetString("text") == "42");
  Q4T_CHECK(view.session.Find("usage")->GetInt("total_tokens") == 14 &&
            !view.session.Find("usage")->Find("input_tokens_details")->Has("cache_write_tokens"));
  Q4T_CHECK(ReadAgentSessionTurn(store, id, "turn_other", Access(), &view).http_status == 404);
  Q4T_CHECK(ReadAgentSessionTurn(store, id, turn, Access("client:other"), &view).http_status == 404);
  return true;
}

Q4T_TEST(agent_session_enforces_its_own_json_schema_in_responses) {
  Fixture f;
  ObjectStore store(f.options);
  auto config = Config();
  config.structured = true;
  auto body = Parse(R"({"agent":{"model":"cpu","text":{"format":{
    "type":"json_schema","schema":{"type":"object","properties":{
    "value":{"type":"integer"}},"required":["value"],"additionalProperties":false}
    }}},"environment":{"type":"none"},"input":"Return the current revision."})");
  ResponsesExecution run(store);
  auto created = PrepareAgentSessionExecution(store, body, config, Access(),
                                              std::time(nullptr), run);
  Q4T_CHECK(Ok(created) && run.Prepared());
  const auto* supplied = body.Find("agent")->Find("text")->Find("format");
  const auto* published =
      created.value.Find("agent")->Find("text")->Find("format");
  Q4T_CHECK(OutputJson(*published) == OutputJson(*supplied));
  const auto* native = run.Envelope().request.Find("text")->Find("format");
  Q4T_CHECK(native->GetBool("strict") && !native->GetString("name").empty());
  Q4T_CHECK(OutputJson(*native->Find("schema")) ==
            OutputJson(*supplied->Find("schema")));
  auto extra = *supplied;
  Set(&extra, "name", Parse(R"("client-name")"));
  auto invalid = body;
  auto agent = *body.Find("agent");
  auto text = *agent.Find("text");
  Set(&text, "format", extra);
  Set(&agent, "text", text);
  Set(&invalid, "agent", agent);
  ResponsesExecution rejected(store);
  auto denied = PrepareAgentSessionExecution(store, invalid, config, Access(),
                                             std::time(nullptr), rejected);
  Q4T_CHECK(denied.http_status == 400 &&
            denied.value.GetString("param") == "agent.text.format.name");
  return true;
}

Q4T_TEST(agent_session_keeps_rejected_model_output_out_of_the_next_turn) {
  Fixture f;
  auto config = Config();
  auto now = std::time(nullptr);
  std::string id, response_id, turn;
  {
    ObjectStore store(f.options);
    ResponsesExecution run(store);
    auto create = Parse(R"({"agent":{"model":"cpu"},"environment":{"type":"none"},
      "input":"first lookup","prompt_cache_options":{"ttl":"12h"}})");
    auto prepared = PrepareAgentSessionExecution(store, create, config, Access(), now, run);
    Q4T_CHECK(Ok(prepared));
    id = prepared.value.GetString("id");
    response_id = run.Id();
    run.BindBackgroundControl(std::make_shared<RequestControl>(response_id, "", Clock::now() + 5s));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
    ResponseDelta refused;
    refused.kind = ResponseDelta::Kind::kRefusal;
    refused.text = "rejected fragment./q4t_refusal>";
    Q4T_CHECK(run.Append(refused, "null", &wire));
    ResponsesExecution::ObserveError(&run, 502, "incomplete refusal frame", "response_parse_failed");
    Q4T_CHECK(Ok(run.CloseUnfinished()));
  }
  ObjectStore reopened(f.options);
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(reopened, id, "", Access(), &view)));
  Q4T_CHECK(view.turn.GetString("status") == "failed" && view.session.GetString("status") == "idle");
  turn = view.turn.GetString("id");
  const auto previous = ResponsesState(reopened).Retrieve(response_id, Access());
  Q4T_CHECK(Ok(previous) && previous.value.GetString("status") == "failed" &&
            OutputJson(*previous.value.Find("output")).find("rejected fragment") != std::string::npos);
  auto follow = Parse(R"({"events":[{"type":"agent.session.input.message",
    "input":[{"role":"user","content":[{"type":"input_text","text":"second lookup"}]}]}]})");
  ResponsesExecution next(reopened);
  bool replay = false;
  Q4T_CHECK(Ok(PrepareAgentSessionEvents(reopened, id, follow, "next-lookup", config,
                                        Access(), next, &replay)) && !replay);
  const auto prompt = OutputJson(*next.Generation().generation_request.Find("messages"));
  const auto boundary = prompt.find("The preceding turn ended with invalid model output");
  Q4T_CHECK(boundary != std::string::npos && prompt.find("first lookup") < boundary &&
            prompt.find("second lookup") != std::string::npos && prompt.find("second lookup") > boundary &&
            prompt.find("rejected fragment") == std::string::npos &&
            next.Envelope().cache.ttl_seconds == 43200);
  next.BindBackgroundControl(std::make_shared<RequestControl>(next.Id(), "", Clock::now() + 5s));
  std::string wire;
  Q4T_CHECK(Ok(next.Begin(&wire)) && Ok(next.StartRunning(&wire)));
  ResponseDelta answer;
  answer.kind = ResponseDelta::Kind::kContent;
  answer.text = "42";
  Q4T_CHECK(next.Append(answer, "null", &wire) && Ok(next.Finish(false, 0, {4,0,1,0}, now, &wire)));
  Q4T_CHECK(Ok(ReadAgentSessionTurn(reopened, id, turn, Access(), &view)) &&
            view.turn.GetString("status") == "failed" && view.turns.array.size() == 2);
  Q4T_CHECK(ReadAgentSessionTurn(reopened, id, turn, Access("client:other"), &view).http_status == 404);
  return true;
}

Q4T_TEST(agent_session_turn_reports_the_original_failure_category) {
  Fixture f;
  ObjectStore store(f.options);
  const auto request = Parse(R"({"agent":{"model":"cpu"},
    "environment":{"type":"none"},"input":"lookup"})");
  struct Case {
    int status;
    const char* native;
    const char* projected;
    bool retryable;
  };
  const Case cases[] = {
      {429, "client_rpm_exhausted", "rate_limit_exceeded", true},
      {429, "client_tpm_exhausted", "rate_limit_exceeded", true},
      {408, "request_deadline_exceeded", "request_timeout", true},
      {400, "client_prompt_limit_exceeded", "invalid_request", true},
      {400, "client_output_limit_exceeded", "invalid_request", true},
      {400, "context_length_exceeded", "context_length_exceeded", false},
      {503, "service_draining", "server_overloaded", true},
      {429, "client_capacity_exhausted", "server_overloaded", true},
      {502, "response_parse_failed", "server_error", true},
      {502, "compaction_refused", "server_error", true},
      {502, "compaction_incomplete", "server_error", true},
      {502, "compaction_not_reduced", "server_error", true},
      {502, "structured_output_invalid", "server_error", true},
      {502, "structured_output_incomplete", "server_error", true},
      {503, "constraint_dependency_unavailable", "server_error", false},
      {500, "client_rate_invalid", "server_error", false},
  };
  for (const auto& item : cases) {
    ResponsesExecution run(store);
    auto prepared = PrepareAgentSessionExecution(store, request, Config(),
                                                Access(), std::time(nullptr), run);
    Q4T_CHECK(Ok(prepared));
    const auto id = prepared.value.GetString("id");
    run.BindBackgroundControl(std::make_shared<RequestControl>(
        run.Id(), "", Clock::now() + 5s));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
    ResponsesExecution::ObserveError(&run, item.status, "original message",
                                     item.native);
    Q4T_CHECK(Ok(run.CloseUnfinished()));
    AgentSessionView view;
    Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
    Q4T_CHECK(view.session.GetString("status") ==
                  (item.retryable ? "idle" : "failed") &&
              view.session.Find("error")->IsNull() == item.retryable);
    const auto* error = view.turn.Find("error");
    Q4T_CHECK(view.turn.GetString("status") == "failed" && error &&
              error->GetString("code") == item.projected &&
              error->GetString("message") == "original message");
    AgentEventCursor cursor;
    Json events;
    bool settled = false;
    Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor,
                                          &events, &settled)));
    Q4T_CHECK(settled && events.array.size() >= 2);
    const auto& failure = events.array[events.array.size() - 2];
    Q4T_CHECK(failure.GetString("type") == "agent.session.turn.failed" &&
              failure.Find("turn")->Find("error")->GetString("code") ==
                  item.projected);
    Q4T_CHECK(events.array.back().GetString("type") ==
              (item.retryable ? "agent.session.idle" : "agent.session.failed"));
    auto traces = ListAgentSessionTraces(store, id, {}, Access());
    Q4T_CHECK(Ok(traces) && traces.value.GetArray("data")->array.size() == 1);
    const auto* resources = traces.value.GetArray("data")->array.front()
                                .Find("otlp")->GetArray("resourceSpans");
    Q4T_CHECK(resources && resources->array.size() == 1);
    const auto& spans = resources->array.front().GetArray("scopeSpans")
                            ->array.front().GetArray("spans")->array;
    Q4T_CHECK(spans.size() == 2 &&
              spans.front().Find("status")->GetInt("code") == 2 &&
              spans.back().Find("status")->GetInt("code") == 2 &&
              OutputJson(traces.value).find("original message") ==
                  std::string::npos);
  }
  return true;
}

Q4T_TEST(agent_session_time_reminders_refresh_only_in_the_model_prompt) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  const auto config = Config();
  for (bool enabled : {false, true}) {
    auto request = Parse(R"({"agent":{"model":"cpu","experimental":{}},
        "environment":{"type":"none"},"input":"Tell me the time"})");
    auto agent = *request.Find("agent");
    Set(&agent, "experimental", Parse(enabled ? R"({"time_awareness":true})"
                                              : R"({"time_awareness":false})"));
    Set(&request, "agent", std::move(agent));
    ResponsesExecution run(store);
    const auto before = std::chrono::floor<std::chrono::seconds>(
        std::chrono::system_clock::now());
    auto started = PrepareAgentSessionExecution(store, request, config,
                                                Access(), 42, run);
    Q4T_CHECK(Ok(started));
    const std::string marker = "Current UTC time: ";
    const auto first = OutputJson(run.Generation().generation_request);
    const auto at = first.find(marker);
    Q4T_CHECK((at != first.npos) == enabled);
    Q4T_CHECK(OutputJson(started.value).find(marker) == first.npos &&
              OutputJson(run.Envelope().request).find(marker) == first.npos);
    if (!enabled) continue;
    const auto stamp = first.substr(at + marker.size(), 20);
    const auto after = std::chrono::floor<std::chrono::seconds>(
        std::chrono::system_clock::now());
    Q4T_CHECK(stamp >= std::format("{:%FT%TZ}", before) &&
              stamp <= std::format("{:%FT%TZ}", after));
    std::this_thread::sleep_until(after + 1s);
    ResponsesGenerationPlan next;
    ChatPlanError error;
    Q4T_CHECK(PrepareResponsesGeneration(run.Envelope(), run.Generation().input.items,
                                         config, &next, &error));
    const auto prompt = OutputJson(next.generation_request);
    Q4T_CHECK(prompt.find(marker) != prompt.npos && prompt.find(stamp) == prompt.npos);
  }
  return true;
}

Q4T_TEST(agent_session_deferred_function_discovery_survives_turn_reconfiguration) {
  for (bool replace : {false, true}) {
    Fixture f;
    ObjectStore store(f.options);
    auto config = Config();
    config.structured = true;
    const auto definition = Parse(R"({"model":"cpu","tools":[{"type":"tool_search"},
      {"type":"function","name":"read_release","defer_loading":true,
       "description":"Read the release","parameters":{"type":"object","properties":{}}}]})");
    auto saved = HandleAgentRegistration(store, "POST", "/v1/agents",
                                         OutputJson(definition), config, Access());
    Q4T_CHECK(Ok(saved) && saved.value.GetArray("tools")->array.size() == 2);
    auto request = Parse(R"({"agent_id":"unused","environment":{"type":"none"},
                             "input":"Find and call read_release"})");
    if (replace)
      Set(&request, "prompt_cache_options", Parse(R"({"ttl":"12h"})"));
    Set(&request, "agent_id", *saved.value.Find("id"));
    const auto now = std::time(nullptr);
    ResponsesExecution run(store);
    auto session = PrepareAgentSessionExecution(store, request, config, Access(), now, run);
    Q4T_CHECK(Ok(session) && run.HasToolSearch());
    const auto& tools = session.value.Find("agent")->GetArray("tools")->array;
    Q4T_CHECK(tools.size() == 1 && tools[0].GetBool("defer_loading"));
    const auto id = session.value.GetString("id");
    run.BindBackgroundControl(std::make_shared<RequestControl>(
        run.Id(), "", Clock::now() + 10s));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
    ResponseDelta discovery;
    discovery.kind = ResponseDelta::Kind::kTool;
    discovery.tool_start = true;
    discovery.call = {0, "search_release", std::string(kResponsesToolSearchModelName),
                      R"({"arguments_json":"{\"paths\":[\"read_release\"]}"})"};
    Q4T_CHECK(run.Append(discovery, "null", &wire));
    bool waiting = false;
    Q4T_CHECK(Ok(run.RunToolSearches(1, &waiting, [](const auto&) { return true; })) &&
              !waiting);
    ResponsesGenerationPlan discovered;
    Q4T_CHECK(Ok(run.ContinueFileSearch(2, config, {}, &discovered)));
    ResponseDelta lookup;
    lookup.kind = ResponseDelta::Kind::kTool;
    lookup.tool_start = true;
    lookup.call = {0, "call_release", "read_release", "{}"};
    Q4T_CHECK(run.Append(lookup, "null", &wire) &&
              Ok(run.Finish(false, 1, {9, 0, 8, 0}, now, &wire)));
    AgentSessionView view;
    Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)) &&
              view.turn.GetString("status") == "waiting" && view.items.array.size() == 2 &&
              view.items.array.back().GetString("name") == "read_release");
    AgentEventCursor cursor;
    Json events;
    bool settled = false;
    Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor, &events, &settled)));
    size_t calls = 0;
    for (const auto& event : events.array) {
      if (event.GetString("type") != "agent.session.turn.item.added") continue;
      Q4T_CHECK(event.GetInt("output_index", -1) == 0 &&
                event.Find("item")->GetString("name") == "read_release");
      ++calls;
    }
    Q4T_CHECK(calls == 1);
    AgentEventCursor live;
    Q4T_CHECK(Ok(OpenAgentEventSubscription(store, id, Access(), &live)));
    auto update = replace
        ? Parse(R"({"agent":{"tools":[{"type":"function","name":"read_release",
               "defer_loading":true,"description":"Replacement description",
               "parameters":{"type":"object","properties":{"build":{"type":"integer"}}}}]}})")
        : Parse(R"({"agent":{"tools":[]}})");
    Set(&update, "prompt_cache_options",
        replace ? Json{} : Parse(R"({"ttl":"12h"})"));
    auto changed = UpdateAgentSession(store, id, update, config, Access());
    Q4T_CHECK(Ok(changed) && changed.value.Has("prompt_cache_options") != replace);
    Q4T_CHECK(run.Envelope().cache.ttl_seconds == (replace ? 43200 : 1800));
    auto results = Parse(R"({"events":[{"type":"agent.session.input.tool_result",
      "turn_id":"turn","call_id":"call_release","success":true,"output":"rev452"}]})");
    Set(&results.object[0].second.array[0], "turn_id", *view.turn.Find("id"));
    ResponsesExecution resumed(store);
    bool replay = false;
    Q4T_CHECK(Ok(PrepareAgentSessionEvents(store, id, results, "fill-release", config,
                                          Access(), resumed, &replay)) &&
              resumed.HasToolSearch() == replace);
    Q4T_CHECK(resumed.Envelope().cache.ttl_seconds == run.Envelope().cache.ttl_seconds);
    const auto* original_ttl = view.turn.Find("prompt_cache_options");
    Q4T_CHECK(original_ttl &&
              (replace ? original_ttl->GetString("ttl") == "12h"
                       : original_ttl->IsNull()));
    const auto frozen_turn = view.turn.GetString("id");

    Q4T_CHECK(resumed.Envelope().request.Has("prompt_cache_options") == replace);
    const auto* active = resumed.Generation().generation_request.GetArray("tools");
    if (replace) {
      Q4T_CHECK(active && active->array.size() == 2);
      const auto catalog = OutputJson(*active);
      Q4T_CHECK(catalog.find("Read the release") == std::string::npos &&
                catalog.find("Replacement description") != std::string::npos &&
                catalog.find("build") != std::string::npos);
    } else {
      Q4T_CHECK(!active || active->array.empty());
    }
    resumed.BindBackgroundControl(std::make_shared<RequestControl>(
        resumed.Id(), "", Clock::now() + 10s));
    Q4T_CHECK(Ok(resumed.Begin(&wire)) && Ok(resumed.StartRunning(&wire)));
    ResponseDelta text;
    text.kind = ResponseDelta::Kind::kContent;
    text.text = "rev452";
    Q4T_CHECK(resumed.Append(text,"null",&wire) &&
              Ok(resumed.Finish(false, 0, {6, 0, 1, 0}, now, &wire)));
    for (auto* subscription : {&cursor, &live}) {
      Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), subscription,
                                           &events, &settled)) && settled);
      size_t indexed = 0;
      for (const auto& event : events.array) {
        if (!event.Has("output_index")) continue;
        Q4T_CHECK(event.GetInt("output_index", -1) == 1);
        ++indexed;
      }
      Q4T_CHECK(indexed >= 3);
    }
    auto follow = Parse(R"({"events":[{"type":"agent.session.input.message",
      "input":[{"role":"user","content":[{"type":"input_text","text":"again"}]}]}]})");
    ResponsesExecution next(store);
    Q4T_CHECK(Ok(PrepareAgentSessionEvents(store, id, follow, "follow-release", config,
                                          Access(), next, &replay)) &&
              !next.HasToolSearch());
    Q4T_CHECK(next.Envelope().cache.ttl_seconds == (replace ? 1800 : 43200));
    Q4T_CHECK(next.Envelope().request.Has("prompt_cache_options") != replace);
    AgentSessionView reread;
    Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, frozen_turn, Access(), &reread)));
    const auto* saved_ttl = reread.turn.Find("prompt_cache_options");
    Q4T_CHECK(saved_ttl && OutputJson(*saved_ttl) == OutputJson(*original_ttl));
    const auto& configured = replace ? resumed.Envelope().cache : next.Envelope().cache;
    const std::array points{
        PromptCacheBoundary{1024, 0, PromptCacheBoundary::Kind::kEligibleMessage}};
    PromptCachePlan cache;
    Q4T_CHECK(configured.requested && PlanPromptCache(configured, points, 1200, &cache));
    Q4T_CHECK(cache.writes.size() == 1 && cache.writes[0].ttl_seconds == 43200);

    const auto* remaining = next.Generation().generation_request.GetArray("tools");
    Q4T_CHECK(!remaining || remaining->array.empty());
  }
  return true;
}

Q4T_TEST(agent_session_tool_action_requires_a_completed_owned_call) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  const auto request = Parse(R"({"agent":{"model":"cpu","tools":[
    {"type":"function","name":"lookup","description":"Read a project record",
     "parameters":{"type":"object","properties":{"revision":{"type":"integer"}}}}]},
    "environment":{"type":"none"},"input":"Look up revision 442."})");
  const auto now = std::time(nullptr);
  auto config = Config();
  Q4T_CHECK(PrepareAgentSessionExecution(store, request, config, Access(),
                                         now, run).code ==
            "structured_backend_unavailable");
  config.structured = true;
  auto prepared = PrepareAgentSessionExecution(store, request, config,
                                               Access(), now, run);
  Q4T_CHECK(Ok(prepared));
  const auto id = prepared.value.GetString("id");
  run.BindBackgroundControl(std::make_shared<RequestControl>(
      run.Id(), "", Clock::now() + 5s));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_lookup", "lookup", R"({"revision":442})"};
  Q4T_CHECK(run.Append(delta, "null", &wire));
  Q4T_CHECK(Ok(run.Checkpoint()));
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
  Q4T_CHECK(view.session.GetArray("required_actions")->array.empty());
  AgentEventCursor active_cursor;
  Json active_events;
  bool active_terminal = false;
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &active_cursor,
                                        &active_events, &active_terminal)));
  Q4T_CHECK(!active_terminal);
  for (const auto& event : active_events.array)
    Q4T_CHECK(event.GetString("type") != "agent.session.turn.item.added" ||
              event.Find("item")->GetString("type") != "function_call");
  Q4T_CHECK(Ok(run.Finish(false, 1, {9, 0, 8, 0}, std::time(nullptr), &wire)));
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
  const auto& actions = view.session.GetArray("required_actions")->array;
  Q4T_CHECK(view.session.GetString("status") == "requires_action" &&
            view.turn.GetString("status") == "waiting" &&
            view.turn.Find("completed_at")->IsNull() && actions.size() == 1);
  Q4T_CHECK(actions[0].GetString("call_id") == "call_lookup" &&
            actions[0].Find("arguments")->GetInt("revision") == 442 &&
            actions[0].GetString("turn_id") == view.turn.GetString("id"));
  auto results = Parse(R"({"events":[{"type":"agent.session.input.tool_result",
    "turn_id":"unknown","call_id":"call_lookup","success":true,
    "output":"revision 442"}]})");
  ResponsesExecution next(store);
  bool replay = false;
  auto submit = [&](const Json& events, const char* key, ResponsesExecution& owner) {
    return PrepareAgentSessionEvents(store, id, events, key, config, Access(),
                                     owner, &replay);
  };
  Q4T_CHECK(submit(results, "lookup-wrong", next).http_status == 409);
  Set(&results.object[0].second.array[0], "turn_id", *view.turn.Find("id"));
  Q4T_CHECK(Ok(submit(results, "lookup-1", next)) && next.Prepared() && !replay);
  ResponsesExecution racing(store);
  Q4T_CHECK(Ok(submit(results, "lookup-1", racing)) && !replay);
  racing.BindBackgroundControl(std::make_shared<RequestControl>(
      racing.Id(), "", Clock::now() + 5s));
  next.BindBackgroundControl(std::make_shared<RequestControl>(
      next.Id(), "", Clock::now() + 5s));
  Q4T_CHECK(Ok(next.Begin(&wire)));
  auto lost_race = racing.Begin(&wire);
  Q4T_CHECK(lost_race.code == "object_revision_conflict");
  Q4T_CHECK(Ok(ReconcileAgentEventReceipt(store, id, results, "lookup-1",
                                          Access(), lost_race)));
  Q4T_CHECK(ResponsesState(store).Retrieve(racing.Id(), Access()).http_status == 404);
  ResponsesExecution retry(store);
  Q4T_CHECK(Ok(submit(results, "lookup-1", retry)) && replay && !retry.Prepared());
  auto conflict = results;
  Set(&conflict.object[0].second.array[0], "output", Parse(R"("different")"));
  Q4T_CHECK(submit(conflict, "lookup-1", retry).code == "idempotency_key_conflict");
  Q4T_CHECK(Ok(next.StartRunning(&wire)));
  delta = {};
  delta.kind = ResponseDelta::Kind::kContent;
  delta.text = "442";
  Q4T_CHECK(next.Append(delta, "null", &wire));
  Q4T_CHECK(Ok(next.Finish(false, 0, {15, 0, 1, 0}, std::time(nullptr), &wire)));
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)));
  Q4T_CHECK(view.turns.array.size() == 1 &&
            view.turn.GetString("status") == "completed" &&
            view.items.array.size() == 4 &&
            view.items.array[2].GetString("type") == "function_call_output" &&
            view.items.array[2].GetString("output") == "revision 442" &&
            view.session.GetArray("required_actions")->array.empty() &&
            view.session.Find("usage")->GetInt("total_tokens") == 33);
  AgentEventCursor cursor;
  Json events;
  bool settled = false;
  std::set<std::string> identities;
  std::vector<std::string> types;
  std::string streamed_text;
  for (int batch = 0; batch < 8 && !settled; ++batch) {
    Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor,
                                          &events, &settled)));
    Q4T_CHECK(!events.array.empty());
    for (const auto& event : events.array) {
      ChatPlanError invalid;
      Q4T_CHECK(ValidateAgentSession(event, AgentSessionShape::kEvent, &invalid));
      const auto event_id = event.GetString("event_id");
      Q4T_CHECK(event_id.starts_with("evt_") && event_id.find(run.Id()) == event_id.npos &&
                identities.insert(event_id).second);
      types.push_back(event.GetString("type"));
      if (types.back() == "agent.session.turn.item.added" &&
          event.Find("item")->GetString("type") == "function_call")
        Q4T_CHECK(event.Find("item")->Find("arguments")->GetInt("revision") == 442 &&
                  event.Find("item")->GetString("status") == "completed");
      if (types.back() == "agent.session.turn.output_text.delta")
        streamed_text += event.GetString("delta");
    }
  }
  Q4T_CHECK(settled && streamed_text == "442" &&
            types.front() == "agent.session.created" &&
            types.back() == "agent.session.idle");
  for (const auto* once : {"agent.session.turn.created", "agent.session.requires_action",
                           "agent.session.turn.completed"})
    Q4T_CHECK(std::count(types.begin(), types.end(), once) == 1);
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor, &events, &settled)) &&
            events.array.empty() && !settled);
  AgentEventCursor peer;
  Q4T_CHECK(ReplayAgentSessionEvents(store, id, Access("client:other"), &peer,
                                     &events, &settled).http_status == 404);
  AgentEventCursor subscription;
  Q4T_CHECK(Ok(OpenAgentEventSubscription(store, id, Access(), &subscription)));
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &subscription, &events, &settled)) &&
            events.array.empty());
  const auto first_turn = view.turn.GetString("id");
  const auto follow = Parse(R"({"events":[{"type":"agent.session.input.message",
    "input":[{"role":"user","content":[{"type":"input_text","text":"again"}]}]}]})");
  ResponsesExecution later(store);
  Q4T_CHECK(Ok(submit(follow, "follow-1", later)) && later.Prepared() && !replay);
  later.BindBackgroundControl(std::make_shared<RequestControl>(
      later.Id(), "", Clock::now() + 5s));
  Q4T_CHECK(Ok(later.Begin(&wire)) &&
            Ok(ReadAgentSessionTurn(store, id, "", Access(), &view, true)));
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &subscription, &events, &settled)) &&
            !events.array.empty() && events.array.front().GetString("type") == "agent.session.turn.created" &&
            events.array.front().GetString("turn_id") != first_turn);
  Q4T_CHECK(view.turns.array.size() == 2 && view.turn.GetString("id") != first_turn &&
            view.items.array.size() == 5);
  ItemViewOptions paging;
  paging.limit = 1;
  auto page = ListAgentSessionTraces(store, id, paging, Access());
  Q4T_CHECK(Ok(page) && page.value.GetBool("has_more"));
  const auto pending = page.value.GetArray("data")->array.front();
  paging.after = pending.GetString("id");
  Q4T_CHECK(paging.after == view.turn.GetString("id") &&
            pending.Find("otlp")->GetArray("resourceSpans")->array.empty());
  page = ListAgentSessionTraces(store, id, paging, Access());
  Q4T_CHECK(Ok(page) && !page.value.GetBool("has_more") &&
            page.value.GetString("first_id") == first_turn);
  const auto& trace = page.value.GetArray("data")->array.front();
  Q4T_CHECK(trace.GetString("session_id") == id &&
            trace.GetString("object") == "agent.session.trace");
  const auto& resources = trace.Find("otlp")->GetArray("resourceSpans")->array;
  Q4T_CHECK(resources.size() == 1);
  const auto& spans = resources.front()
                          .GetArray("scopeSpans")
                          ->array.front()
                          .GetArray("spans")
                          ->array;
  Q4T_CHECK(spans.size() == 3);
  const auto& root = spans.back();
  Q4T_CHECK(root.GetString("traceId").size() == 32 &&
            root.GetString("spanId").size() == 16 &&
            root.GetString("name") == "q4t.agent.turn" &&
            !root.Has("parentSpanId"));
  for (size_t i = 0; i < 2; ++i)
    Q4T_CHECK(spans[i].GetString("traceId") == root.GetString("traceId") &&
              spans[i].GetString("parentSpanId") == root.GetString("spanId") &&
              spans[i].GetString("endTimeUnixNano") >=
                  spans[i].GetString("startTimeUnixNano"));
  Q4T_CHECK(spans[0].GetString("spanId") != spans[1].GetString("spanId") &&
            OutputJson(trace).find("revision 442") == std::string::npos);
  paging.descending = false;
  paging.after = first_turn;
  Q4T_CHECK(ListAgentSessionTraces(store, id, paging, Access())
                .value.GetString("last_id") == pending.GetString("id"));
  paging.after = "turn_unknown";
  Q4T_CHECK(ListAgentSessionTraces(store, id, paging, Access()).http_status ==
                400 &&
            ListAgentSessionTraces(store, id, paging, Access("client:other"))
                    .http_status == 404);
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, first_turn, Access(), &view)) &&
            view.items.array.size() == 4 && view.turn.GetString("status") == "completed");
  Q4T_CHECK(Ok(later.CloseUnfinished()));
  return true;
}

Q4T_TEST(
    agent_session_cancel_preserves_saved_results_and_never_retargets_a_retry) {
  Fixture f;
  ObjectStore store(f.options);
  auto config = Config();
  config.structured = true;
  const auto start = Parse(R"({"agent":{"model":"cpu","tools":[
    {"type":"function","name":"lookup","description":"Read a record","parameters":{"type":"object","properties":{}}}]},
    "environment":{"type":"none"},"input":"look up both project releases"})");
  ResponsesExecution run(store);
  auto session = PrepareAgentSessionExecution(store, start, config, Access(),
                                              std::time(nullptr), run);
  Q4T_CHECK(Ok(session));
  const auto id = session.value.GetString("id");
  run.BindBackgroundControl(
      std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 5s));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
  for (size_t i = 0; i < 2; ++i) {
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.call = {i, "call_" + std::to_string(i), "lookup", "{}"};
    Q4T_CHECK(run.Append(delta, "null", &wire));
  }
  Q4T_CHECK(Ok(run.Finish(false, 2, {9, 0, 8, 0}, std::time(nullptr), &wire)));
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, "", Access(), &view)) &&
            view.session.GetArray("required_actions")->array.size() == 2);
  const auto turn = view.turn.GetString("id");
  auto result = Parse(R"({"events":[{"type":"agent.session.input.tool_result",
    "turn_id":"","call_id":"call_0","success":true,"output":"release 442"}]})");
  Set(&result.object[0].second.array.front(), "turn_id", *view.turn.Find("id"));
  ResponsesExecution partial(store);
  bool replay = false;
  const auto cancel =
      Parse(R"({"events":[{"type":"agent.session.input.cancel"}]})");
  // Neither a lost unkeyed POST nor a key with no recorded outcome can
  // supply a tool result or cancel a pending turn on an SDK retry.
  for (const auto* key : {"", "saved"}) {
    auto failed = PrepareAgentSessionEvents(store, id, result, key, config,
                                            Access(), partial, &replay, true);
    Q4T_CHECK(failed.http_status == 409 &&
              failed.code == "stored_write_outcome_unknown" &&
              !partial.Prepared() && !replay);
    auto refused =
        CancelAgentSessionTurn(store, nullptr, id, cancel, key, Access(), true);
    Q4T_CHECK(refused.http_status == 409 &&
              refused.code == "stored_write_outcome_unknown");
    Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, turn, Access(), &view)) &&
              view.turn.GetString("status") == "waiting" &&
              view.session.GetArray("required_actions")->array.size() == 2);
  }
  Q4T_CHECK(Ok(PrepareAgentSessionEvents(store, id, result, "saved", config,
                                         Access(), partial, &replay)) &&
            !partial.Prepared());
  AgentEventCursor live;
  Q4T_CHECK(Ok(OpenAgentEventSubscription(store, id, Access(), &live)) &&
            live.waiting);
  Q4T_CHECK(Ok(PrepareAgentSessionEvents(store, id, result, "saved", config,
                                         Access(), partial, &replay, true)) &&
            replay && !partial.Prepared());
  Q4T_CHECK(CancelAgentSessionTurn(store, nullptr, id, cancel, "saved",
                                   Access(), true)
                .code == "idempotency_key_conflict");
  Q4T_CHECK(CancelAgentSessionTurn(store, nullptr, id, cancel, "saved",
                                   Access("client:other"), true)
                .http_status == 404);
  Q4T_CHECK(CancelAgentSessionTurn(store, nullptr, id, cancel, "stop",
                                   Access("client:other"))
                .http_status == 404);
  Q4T_CHECK(
      CancelAgentSessionTurn(store, nullptr, id, cancel, "saved", Access())
          .http_status == 409);
  Q4T_CHECK(
      Ok(CancelAgentSessionTurn(store, nullptr, id, cancel, "stop", Access())));
  Q4T_CHECK(Ok(ReadAgentSessionTurn(store, id, turn, Access(), &view)) &&
            view.turn.GetString("status") == "cancelled" &&
            view.session.GetString("status") == "idle" &&
            view.session.GetArray("required_actions")->array.empty() &&
            view.items.array.back().GetString("output") == "release 442");
  Json events;
  bool settled = false;
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &live, &events,
                                        &settled)) &&
            settled && events.array.size() == 2 &&
            events.array.front().GetString("type") ==
                "agent.session.turn.cancelled" &&
            events.array.back().GetString("type") == "agent.session.idle");
  const auto once = events.array.front().GetString("event_id");
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &live, &events,
                                        &settled)) &&
            events.array.empty() && !settled);
  AgentEventCursor history;
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &history, &events,
                                        &settled)) &&
            settled);
  Q4T_CHECK(events.array.at(events.array.size() - 2).GetString("event_id") ==
            once);
  for (const auto& ev : events.array)
    Q4T_CHECK(ev.GetString("type") != "agent.session.turn.item.added" ||
              ev.Find("item")->GetString("type") != "function_call");
  auto follow =
      Parse(R"({"events":[{"type":"agent.session.input.message","input":[
    {"role":"user","content":[{"type":"input_text","text":"what was the saved result?"}]}]}]})");
  ResponsesExecution next(store);
  Q4T_CHECK(Ok(PrepareAgentSessionEvents(store, id, follow, "follow", config,
                                         Access(), next, &replay)));
  next.BindBackgroundControl(
      std::make_shared<RequestControl>(next.Id(), "", Clock::now() + 5s));
  Q4T_CHECK(Ok(next.Begin(&wire)));
  auto row = ResponsesState(store).ReadRecord(next.Id(), Access());
  Q4T_CHECK(Ok(row));
  const auto* inherited = row.value.GetArray("history");
  Q4T_CHECK(inherited &&
            std::ranges::count_if(
                inherited->array,
                [](const auto& item) {
                  return item.GetString("type") == "function_call_output" &&
                         item.GetString("output") == "release 442";
                }) == 1 &&
            std::ranges::none_of(inherited->array, [](const auto& item) {
              return item.GetString("call_id") == "call_1";
            }));
  Q4T_CHECK(
      Ok(CancelAgentSessionTurn(store, nullptr, id, cancel, "stop", Access())));
  Q4T_CHECK(Ok(CancelAgentSessionTurn(store, nullptr, id, cancel, "stop",
                                      Access(), true)));
  Q4T_CHECK(CancelAgentSessionTurn(store, nullptr, id, cancel, "stop-next",
                                   Access(), true)
                .code == "stored_write_outcome_unknown");
  bool cancelled = true;
  Q4T_CHECK(Ok(next.CheckParentCancellation(&cancelled)) && !cancelled);
  // Lose the signalling executor after writing the intent. Restored queued work
  // observes the same durable intent before starting the model.
  Q4T_CHECK(
      CancelAgentSessionTurn(store, nullptr, id, cancel, "stop-next", Access())
          .http_status == 503);
  ResponsesExecution restored(store);
  Q4T_CHECK(Ok(restored.RestoreQueued(next.Id(), config, Access())));
  Q4T_CHECK(Ok(restored.CheckParentCancellation(&cancelled)) && cancelled);
  Q4T_CHECK(Ok(next.Cancel()) &&
            Ok(CancelAgentSessionTurn(store, nullptr, id, cancel, "stop-next",
                                      Access())));
  int terminals = 0;
  for (int i = 0; i < 4; ++i) {
    Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &live, &events, &settled)));
    for (const auto& event : events.array)
      terminals += event.GetString("type") == "agent.session.turn.cancelled";
  }
  Q4T_CHECK(terminals == 1);
  return true;
}

Q4T_TEST(agent_session_turn_exhausted_object_quota_leaves_no_orphan) {
  Fixture f;
  f.options.max_client_objects = 1;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  const auto request = Parse(R"({"agent":{"model":"cpu"},
    "environment":{"type":"none"},"input":"project records"})");
  auto prepared = PrepareAgentSessionExecution(store, request, Config(), Access(),
                                               std::time(nullptr), run);
  Q4T_CHECK(Ok(prepared));
  run.BindBackgroundControl(std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 5s));
  std::string wire;
  auto rejected = run.Begin(&wire);
  Q4T_CHECK(!rejected.ok() && !rejected.commit_unknown && rejected.http_status == 429);
  AgentSessionView view;
  Q4T_CHECK(ReadAgentSessionTurn(store, prepared.value.GetString("id"), "", Access(), &view).http_status == 404);
  Q4T_CHECK(ResponsesState(store).Retrieve(run.Id(), Access()).http_status == 404);
  return true;
}

Q4T_TEST(agent_session_settings_use_cas_filtered_pages_and_immutable_step_settings) {
  Fixture f;
  ObjectStore store(f.options);
  auto config = Config();
  config.structured = true;
  auto start = Parse(R"({"agent":{"model":"cpu"},"environment":{"type":"none"},
    "metadata":{"team":"unfiltered"},"input":"hello"})");
  for (int index = 0; index < 10; ++index) {
    ResponsesExecution run(store);
    auto created = PrepareAgentSessionExecution(store, start, config, Access(),
                                               std::time(nullptr), run);
    Q4T_CHECK(Ok(created));
    run.BindBackgroundControl(std::make_shared<RequestControl>(
        run.Id(), "", Clock::now() + 5s));
    std::string wire;
    Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
    Q4T_CHECK(Ok(run.Finish(false, 0, {4, 0, 0, 0}, std::time(nullptr), &wire)));
    if (index != 0 && index != 9) continue;
    const auto id = created.value.GetString("id");
    auto update = Parse(R"({"metadata":{"team":"records"},"review":"auto_review",
      "spend_control":{"limit":25},"agent":{"reasoning":{"effort":"low"}}})");
    Q4T_CHECK(UpdateAgentSession(store, id, update, config, Access("client:other")).http_status == 404);
    auto updated = UpdateAgentSession(store, id, update, config, Access());
    Q4T_CHECK(Ok(updated) && updated.value.GetString("status") == "idle" &&
              updated.value.Find("spend_control")->GetInt("limit") == 25 &&
              updated.value.Find("agent")->Find("reasoning")->GetString("effort") == "low");
    AgentEventCursor cursor;
    Json events;
    bool settled = false;
    Q4T_CHECK(Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor, &events, &settled)));
    const auto* snapshot = events.array.front().Find("session");
    Q4T_CHECK(snapshot && snapshot->GetString("review") == "none" &&
              snapshot->Find("metadata")->GetString("team") == "unfiltered");
  }
  auto query = Parse(R"({"metadata[team]":"records","limit":1,"order":"asc"})");
  Q4T_CHECK(ListAgentSessions(store, Parse(R"({"metadata[]":"records"})"),
                              Access()).http_status == 400);
  auto page = ListAgentSessions(store, query, Access());
  Q4T_CHECK(Ok(page) && page.value.GetBool("has_more") &&
            page.value.GetArray("data")->array.size() == 1);
  const auto first = page.value.GetString("last_id");
  Set(&query, "after", *page.value.Find("last_id"));
  page = ListAgentSessions(store, query, Access());
  Q4T_CHECK(Ok(page) && !page.value.GetBool("has_more") &&
            page.value.GetArray("data")->array.size() == 1 &&
            page.value.GetString("last_id") != first);
  auto peer = ListAgentSessions(store, Parse("{}"), Access("client:other"));
  Q4T_CHECK(Ok(peer) && peer.value.GetArray("data")->array.empty());
  auto reset = UpdateAgentSession(store, first,
      Parse(R"({"metadata":null,"spend_control":{"limit":null},"agent":{"tools":null}})"),
      config, Access());
  Q4T_CHECK(Ok(reset) && reset.value.Find("metadata")->object.empty() &&
            !reset.value.Has("spend_control"));
  auto invalid = UpdateAgentSession(store, first, Parse(R"({"agent":{"model":"foreign"}})"),
                                    config, Access());
  Q4T_CHECK(invalid.http_status == 404);
  return true;
}

Q4T_TEST(vault_credentials_cipher_binding_rotation_scope_and_cascade) {
  Fixture f;
  ObjectStore objects(f.options);
  auto api = [&](std::string method, std::string path, std::string body = "",
                 StateAccess access = Access()) {
    return HandleAgentVault(objects, method, path, body, access);
  };
  const auto vault = api("POST", "/v1/vaults", "{}").value.GetString("id");
  const auto path = "/v1/vaults/" + vault;
  const auto credentials = path + "/credentials";
  auto entry = api("POST", credentials,
      R"({"name":" bearer ","auth":{"type":"static_bearer","token":"fixture-bearer-original","mcp_server_url":"https://records.example.test/mcp"},"metadata":{"project":"q4t"}})");
  Q4T_CHECK(Ok(entry));
  const auto id = entry.value.GetString("id");
  const auto resource = credentials + "/" + id;
  Q4T_CHECK(id.starts_with("cred_") && entry.value.GetString("name") == "bearer" &&
            !entry.value.Find("auth")->Has("token"));
  auto raw = [&] {
    ObjectRequest r;
    r.kind = ObjectKind::kVault;
    r.id = vault;
    r.scope = Access().scope;
    return objects.Execute(r, Access().deadline).value;
  };
  Json saved = raw();
  Q4T_CHECK(OutputJson(saved).find("fixture-bearer-original") == std::string::npos);
  auto sealed = saved.Find("data")->GetArray("credentials")->array.front().GetString("sealed");
  std::string plain;
  const StateCipherBinding binding{"q4t-vault", vault, "credential-auth", id};
  Q4T_CHECK(Ok(StateCipher(objects).Open(sealed, binding, Access(), &plain)) &&
            Parse(plain).GetString("token") == "fixture-bearer-original");
  auto wrong = binding;
  wrong.template_id = "vault_wrong";
  Q4T_CHECK(!StateCipher(objects).Open(sealed, wrong, Access(), &plain).ok());
  wrong = binding;
  wrong.item_id = "cred_other";
  Q4T_CHECK(!StateCipher(objects).Open(sealed, wrong, Access(), &plain).ok());
  Q4T_CHECK(!StateCipher(objects).Open(sealed, binding, Access("client:peer"), &plain).ok());
  Q4T_CHECK(api("POST", resource,
      R"({"auth":{"type":"environment_variable","secret_value":"different-method"}})").http_status == 400);
  auto rotated = api("POST", resource,
      R"({"auth":{"type":"static_bearer","token":"fixture-bearer-next"},"metadata":{}})");
  Q4T_CHECK(Ok(rotated) && rotated.value.Find("metadata")->object.empty());
  Q4T_CHECK(api("GET", resource, "", Access("client:peer")).http_status == 404);
  saved = raw();
  sealed = saved.Find("data")->GetArray("credentials")->array.front().GetString("sealed");
  Q4T_CHECK(Ok(StateCipher(objects).Open(sealed, binding, Access(), &plain)) &&
            Parse(plain).GetString("token") == "fixture-bearer-next");
  Q4T_CHECK(Ok(api("DELETE", path)));
  saved = raw();
  Q4T_CHECK(!saved.Find("data")->GetArray("credentials")->array.front().Has("sealed"));
  auto archived = api("GET", credentials + "?status=archived");
  Q4T_CHECK(Ok(archived) && archived.value.GetString("last_id") == id);
  Q4T_CHECK(api("POST", resource, R"({"metadata":{}})").http_status == 409);
  for (const auto& p : std::filesystem::recursive_directory_iterator(f.options.directory)) {
    if (!p.is_regular_file()) continue;
    std::ifstream file(p.path(), std::ios::binary);
    const std::string content{std::istreambuf_iterator<char>(file), {}};
    Q4T_CHECK(content.find("fixture-bearer-") == std::string::npos);
  }
  return true;
}

Q4T_TEST(agent_vault_refresh_forms_bind_authentication_method_and_resource) {
  const auto grant = Parse(R"({"client_id":"a b:c","refresh_token":"r+&",
    "scope":"one two","resource":"https://r/x","token_endpoint_auth":
    {"type":"client_secret_basic","client_secret":"p:+"}})");
  std::map<std::string, std::string> headers;
  std::string body;
  Q4T_CHECK(Ok(mcp_detail::BuildGrant(grant, &headers, &body)));
  Q4T_CHECK(headers.at("Authorization") == "Basic YStiJTNBYzpwJTNBJTJC" &&
            headers.at("Content-Type") == "application/x-www-form-urlencoded");
  Q4T_CHECK(body ==
            "grant_type=refresh_token&refresh_token=r%2B%26"
            "&resource=https%3A%2F%2Fr%2Fx&scope=one+two");
  auto saved = grant;
  Set(&saved, "token_endpoint_auth",
      Parse(R"({"type":"client_secret_post","client_secret":"p:+"})"));
  Q4T_CHECK(Ok(mcp_detail::BuildGrant(saved, &headers, &body)) &&
            !headers.contains("Authorization") &&
            body.find("&client_id=a+b%3Ac&client_secret=p%3A%2B&") !=
                body.npos);
  Set(&saved, "token_endpoint_auth", Parse(R"({"type":"none"})"));
  Q4T_CHECK(Ok(mcp_detail::BuildGrant(saved, &headers, &body)) &&
            !headers.contains("Authorization") &&
            body.find("client_secret") == body.npos);
  Set(&saved, "token_endpoint_auth", Parse(R"({"type":"client_secret_post"})"));
  Q4T_CHECK(!mcp_detail::BuildGrant(saved, &headers, &body).ok());
  return true;
}

Q4T_TEST(agent_vault_refresh_validates_bearer_expiry_and_rotated_grant) {
  Json result;
  auto decode = [&](std::string_view fields) {
    return mcp_detail::DecodeGrant("{" + std::string(fields) + "}", 100,
                                   &result);
  };
  Q4T_CHECK(
      Ok(decode(R"("token_type":"bEaReR","access_token":"new","expires_in":60,
               "refresh_token":"next","scope":"read")")));
  Q4T_CHECK(result.GetString("expires_at") == "1970-01-01T00:02:40Z" &&
            result.Find("refresh")->GetString("refresh_token") == "next" &&
            !result.Find("refresh")->Has("scope"));
  Q4T_CHECK(Ok(decode(R"("token_type":"Bearer","access_token":"next")")) &&
            !result.Has("refresh") && !result.Has("expires_at"));
  for (const auto* fields :
       {R"("token_type":"Other","access_token":"t")", R"("access_token":"t")",
        R"("token_type":"bearer","access_token":"a b")",
        R"("token_type":"bearer","access_token":"t","expires_in":-1)",
        R"("token_type":"bearer","access_token":"t","expires_in":1.5)",
        R"("token_type":"bearer","access_token":"t","expires_in":253402300800)",
        R"("token_type":"bearer","access_token":"t","refresh_token":null)",
        R"("token_type":"bearer","access_token":"t","access_token":"x")"})
    Q4T_CHECK(decode(fields).code == "oauth_refresh_response_invalid");
  return true;
}

Q4T_TEST(agent_vault_refresh_defers_only_explicit_issuer_refusal) {
  const std::string retry = R"({"error":"temporarily_unavailable"})";
  for (const auto& [header, expected] :
       std::vector<std::pair<std::string, int64_t>>{
           {"0", 101},
           {"20", 120},
           {"", 105},
           {"invalid", 105},
           {"Thu, 01 Jan 1970 00:03:20 GMT", 200},
           {"Thu, 01 Jan 1970 00:00:00 GMT", 101},
           {"123456789012345678901234567890", 253402300799LL}}) {
    for (const auto status : {400, 429, 503}) {
      McpTransportReceipt receipt;
      receipt.outcome_unknown = true;
      auto result =
          mcp_detail::DecodeGrantRefusal(status, retry, header, 100, &receipt);
      Q4T_CHECK(result.http_status == 503 && !receipt.outcome_unknown &&
                receipt.result.GetInt("retry_at") == expected);
    }
  }
  for (
      const auto& [status, body] : std::vector<std::pair<int, std::string>>{
          {502, retry},
          {401, retry},
          {503, "{"},
          {400, R"({"error":"invalid_grant"})"},
          {503,
           R"({"error":"temporarily_unavailable","access_token":"issued"})"},
          {429,
           R"({"error":"temporarily_unavailable","error":"invalid_grant"})"},
          {503,
           R"({"error":"temporarily_unavailable","error_description":false})"}}) {
    McpTransportReceipt receipt;
    receipt.outcome_unknown = true;
    Q4T_CHECK(mcp_detail::DecodeGrantRefusal(status, body, "5", 100, &receipt)
                      .http_status == 502 &&
              receipt.outcome_unknown && !receipt.result.Has("retry_at"));
  }
  return true;
}

Q4T_TEST(agent_vault_refresh_inspection_and_uncertain_grants_do_not_replay) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  const auto vault =
      HandleAgentVault(objects, "POST", "/v1/vaults", "{}", Access())
          .value.GetString("id");
  const std::string path = "/v1/vaults/" + vault + "/credentials";
  const std::string target = "https://records.example/mcp";
  const auto body =
      R"({"name":"read","auth":{"type":"mcp_oauth","access_token":"expired",
    "mcp_server_url":"https://records.example/mcp","expires_at":"2001-01-01T00:00:00Z",
    "refresh":{"token_endpoint":"https://issuer.example/token","client_id":"reader",
    "refresh_token":"original","token_endpoint_auth":{"type":"none"}}}})";
  const auto cred = HandleAgentVault(objects, "POST", path, body, Access())
                        .value.GetString("id");
  const auto attached = Parse("[\"" + vault + "\"]");
  std::string token = "discard";
  bool needs_refresh = false;
  auto inspect = [&] {
    return vault_detail::ResolveMcpToken(objects, Access(), attached, cred,
                                         target, &token, nullptr,
                                         &needs_refresh);
  };
  Q4T_CHECK(!cred.empty() && Ok(inspect()) && needs_refresh && token.empty());
  ObjectRequest req;
  req.kind = ObjectKind::kVault;
  req.scope = Access().scope;
  req.id = vault;
  auto marker = [&](const char* name, const Json& value) {
    auto saved = objects.Execute(req, Access().deadline, {});
    if (!saved.ok()) return false;
    auto write = req;
    write.data = *saved.value.Find("data");
    auto entries = *write.data.Find("credentials");
    auto& row = entries.array.front();
    std::erase_if(row.object, [](const auto& field) {
      return field.first == "refreshing" || field.first == "retry_at";
    });
    Set(&row, name, value);
    Set(&write.data, "credentials", std::move(entries));
    write.operation = ObjectOperation::kPut;
    write.expected_revision = saved.value.GetInt("revision");
    write.ttl_seconds = 0;
    return Ok(objects.Execute(write, Access().deadline, {}));
  };
  for (const auto* malformed :
       {"0", "1.5", "253402300800", "null", "\"123\""}) {
    Q4T_CHECK(marker("retry_at", Parse(malformed)) &&
              inspect().code == "credential_state_invalid" && token.empty());
  }
  Q4T_CHECK(marker("refreshing", Parse("false")) &&
            inspect().code == "credential_state_invalid");
  Q4T_CHECK(marker("retry_at", Parse("253402300799")) &&
            inspect().code == "oauth_refresh_unavailable" && token.empty());
  Q4T_CHECK(Ok(HandleAgentVault(objects, "POST", path + "/" + cred,
                                R"({"metadata":{"a":"b"}})", Access())));
  Q4T_CHECK(inspect().code == "oauth_refresh_unavailable");
  Q4T_CHECK(marker("retry_at", Parse("1")) && Ok(inspect()) && needs_refresh);
  Q4T_CHECK(marker("refreshing", Parse("true")));
  Q4T_CHECK(inspect().code == "oauth_refresh_pending" && token.empty());
  Q4T_CHECK(Ok(HandleAgentVault(objects, "POST", path + "/" + cred,
                                R"({"metadata":{"a":"b"}})", Access())));
  Q4T_CHECK(inspect().code == "oauth_refresh_pending" && token.empty());
  Q4T_CHECK(Ok(HandleAgentVault(
      objects, "POST", path + "/" + cred,
      R"({"auth":{"type":"mcp_oauth","refresh":{"refresh_token":"replacement"}}})",
      Access())));
  Q4T_CHECK(Ok(inspect()) && needs_refresh && token.empty());
  Q4T_CHECK(Ok(HandleAgentVault(objects, "DELETE", "/v1/vaults/" + vault, "",
                                Access())));
  Q4T_CHECK(inspect().http_status == 404 && token.empty());
  return true;
}

Q4T_TEST(agent_vault_renewable_binding_changes_on_owner_auth_edits_only) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  const auto vault =
      HandleAgentVault(objects, "POST", "/v1/vaults", "{}", Access())
          .value.GetString("id");
  const auto path = "/v1/vaults/" + vault + "/credentials";
  const auto body =
      R"({"name":"read","auth":{"type":"mcp_oauth","access_token":"same",
    "mcp_server_url":"https://records.example/mcp",
    "refresh":{"token_endpoint":"https://issuer.example/token","client_id":"reader",
    "refresh_token":"original","token_endpoint_auth":{"type":"none"}}}})";
  const auto a = HandleAgentVault(objects, "POST", path, body, Access())
                     .value.GetString("id");
  const auto b = HandleAgentVault(objects, "POST", path, body, Access())
                     .value.GetString("id");
  auto attached = Parse("[\"" + vault + "\"]");
  std::string token, binding;
  auto get = [&](const std::string& id, StateAccess access = Access()) {
    return vault_detail::ResolveMcpToken(objects, access, attached, id,
                                         "https://records.example/mcp", &token,
                                         nullptr, nullptr, &binding);
  };
  Q4T_CHECK(Ok(get(a)) && binding.size() == 64 && token == "same");
  const auto first = binding;
  Q4T_CHECK(Ok(get(b)) && binding != first && token == "same");
  Q4T_CHECK(Ok(HandleAgentVault(objects, "POST", path + "/" + a,
                                R"({"metadata":{"x":"1"}})", Access())));
  Q4T_CHECK(Ok(get(a)) && binding == first);
  Q4T_CHECK(Ok(HandleAgentVault(
      objects, "POST", path + "/" + a,
      R"({"auth":{"type":"mcp_oauth","access_token":"same"}})", Access())));
  Q4T_CHECK(Ok(get(a)) && binding != first && token == "same");
  Q4T_CHECK(get(a, Access("client:other")).http_status == 404 &&
            binding.empty() && token.empty());
  Q4T_CHECK(
      Ok(HandleAgentVault(objects, "DELETE", path + "/" + a, "", Access())));
  Q4T_CHECK(get(a).http_status == 404 && binding.empty() && token.empty());
  return true;
}

Q4T_TEST(agent_mcp_resolves_only_attached_active_exact_url_credentials) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  const auto vault = HandleAgentVault(objects, "POST", "/v1/vaults", "{}", Access()).value.GetString("id");
  const auto path = "/v1/vaults/" + vault + "/credentials";
  const auto body = R"({"name":"test","auth":{"type":"static_bearer","token":"fixture-only",
     "mcp_server_url":"https://SERVER.example:443/tools?project=one"}})";
  const auto first = HandleAgentVault(objects, "POST", path, body, Access()).value.GetString("id");
  const std::string target = "https://server.example/tools?project=one";
  const auto attached = Parse("[\"" + vault + "\"]");
  std::string token;
  auto get = [&](const std::string& id, const std::string& url) {
    return vault_detail::ResolveMcpToken(objects, Access(), attached, id, url, &token);
  };
  Q4T_CHECK(!first.empty() && Ok(get("", target)) && token == "fixture-only");
  Q4T_CHECK(Ok(get(first, target)) && token == "fixture-only");
  for (const auto* url : {"https://server.example/other?project=one",
                          "https://server.example/tools?project=two",
                          "https://server.example:444/tools?project=one",
                          "http://server.example/tools?project=one",
                          "https://other.example/tools?project=one"}) {
    Q4T_CHECK(get(first, url).http_status == 404 && token.empty());
    Q4T_CHECK(Ok(get("", url)) && token.empty());
  }
  Q4T_CHECK(get(first, target + "#ignored").http_status == 400 && token.empty());
  Q4T_CHECK(vault_detail::ResolveMcpToken(objects, Access("client:other"), attached,
      first, target, &token).http_status == 404 && token.empty());
  Q4T_CHECK(vault_detail::ResolveMcpToken(objects, Access(), Parse("[]"), first,
      target, &token).http_status == 404 && token.empty());
  const auto second = HandleAgentVault(objects, "POST", path, body, Access()).value.GetString("id");
  Q4T_CHECK(!second.empty() && get("", target).code == "mcp_credential_ambiguous" && token.empty());
  Q4T_CHECK(Ok(get(first, target)) && token == "fixture-only");
  Q4T_CHECK(Ok(HandleAgentVault(objects, "DELETE", path + "/" + first, "", Access())));
  Q4T_CHECK(get(first, target).http_status == 404 && token.empty());
  Q4T_CHECK(Ok(get("", target)) && token == "fixture-only");
  Q4T_CHECK(Ok(HandleAgentVault(objects, "DELETE", path + "/" + second, "", Access())));
  Q4T_CHECK(get("", target).http_status == 404 && token.empty());
  const auto oauth = HandleAgentVault(objects, "POST", path,
    R"({"name":"exp","auth":{"type":"mcp_oauth","access_token":"expired",
    "mcp_server_url":"https://server.example/tools?project=one","expires_at":"2000-01-01T00:00:00Z"}})", Access());
  Q4T_CHECK(Ok(oauth) && get("", target).code == "mcp_credential_expired" && token.empty());
  Q4T_CHECK(Ok(HandleAgentVault(objects, "POST", path + "/" + oauth.value.GetString("id"),
    R"({"auth":{"type":"mcp_oauth","access_token":"current","expires_at":"9999-12-31T23:59:59Z"}})", Access())));
  Q4T_CHECK(Ok(get("", target)) && token == "current");
  return true;
}

Q4T_TEST(chatkit_registered_mcp_vault_uses_only_named_owned_credential) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  const auto create =
      HandleAgentVault(objects, "POST", "/v1/vaults", "{}", Access());
  Q4T_CHECK(Ok(create));
  const auto vault = create.value.GetString("id");
  const auto path = "/v1/vaults/" + vault + "/credentials";
  const auto url = "https://records.example/project";
  const auto body =
      R"({"name":"documents","auth":{"type":"static_bearer",)"
      R"("token":"fixture-key","mcp_server_url":"https://records.example/project"}})";
  const auto grant = HandleAgentVault(objects, "POST", path, body, Access());
  Q4T_CHECK(Ok(grant));
  const auto id = grant.value.GetString("id");
  auto empty = vault_detail::WorkflowCredentialVault(objects, Access(), "");
  auto owned = vault_detail::WorkflowCredentialVault(objects, Access(), id);
  Q4T_CHECK(Ok(empty) && empty.value.IsArray() && empty.value.array.empty() &&
            Ok(owned) && owned.value.array.size() == 1 &&
            owned.value.array.front().str == vault);
  std::string token;
  Q4T_CHECK(Ok(vault_detail::ResolveMcpToken(objects, Access(), empty.value, "",
                                             url, &token)) &&
            token.empty());
  Q4T_CHECK(Ok(vault_detail::ResolveMcpToken(objects, Access(), owned.value, id,
                                             url, &token)) &&
            token == "fixture-key");
  Q4T_CHECK(
      vault_detail::WorkflowCredentialVault(objects, Access("client:other"), id)
          .http_status == 404);
  Q4T_CHECK(
      Ok(HandleAgentVault(objects, "DELETE", path + "/" + id, "", Access())));
  Q4T_CHECK(vault_detail::ResolveMcpToken(objects, Access(), owned.value, id,
                                          url, &token)
                    .http_status == 404 &&
            token.empty());
  return true;
}

Q4T_TEST(agent_vault_oauth_expiry_uses_offset_fraction_and_full_year_range) {
  using namespace std::chrono;
  const auto now = sys_days{year{2026}/November/23} + 500ms;
  Q4T_CHECK(!SchemaDateTimeAfter("2026-11-23T08:00:00.50+08:00", now));
  Q4T_CHECK(SchemaDateTimeAfter("2026-11-22T19:00:00.5000000001-05:00", now));
  Q4T_CHECK(!SchemaDateTimeAfter("2026-11-23T00:00:00.499999999Z", now));
  Q4T_CHECK(SchemaDateTimeAfter("9999-12-31T00:00:00Z", now));
  Q4T_CHECK(!SchemaDateTimeAfter("0001-01-01T00:00:00Z", now));
  Q4T_CHECK(!SchemaDateTimeAfter("2026-02-31T00:00:00Z", now));
  return true;
}

Q4T_TEST(vault_credentials_oauth_environment_projection_and_negative_inputs) {
  Fixture f;
  ObjectStore objects(f.options);
  auto api = [&](std::string method, std::string path, std::string body = "") {
    return HandleAgentVault(objects, method, path, body, Access());
  };
  auto vault = api("POST", "/v1/vaults", "{}").value.GetString("id");
  const auto path = "/v1/vaults/" + vault + "/credentials";
  auto oauth = api("POST", path, R"({"name":"OAuth","auth":{"type":"mcp_oauth",
    "mcp_server_url":"https://m.example.test","access_token":"fixture-access-1",
    "expires_at":"2027-01-01T00:00:00Z","refresh":{"client_id":"client",
    "refresh_token":"fixture-refresh-1","token_endpoint":"https://i.example.test/token",
    "token_endpoint_auth":{"type":"client_secret_basic","client_secret":"fixture-secret-1"}}}})");
  Q4T_CHECK(Ok(oauth) && OutputJson(oauth.value).find("fixture-") == std::string::npos);
  const auto id = oauth.value.GetString("id");
  auto rotated = api("POST", path + "/" + id,
      R"({"auth":{"type":"mcp_oauth","access_token":"fixture-access-2","refresh":{"refresh_token":null,"scope":"read","token_endpoint_auth":{"type":"client_secret_basic","client_secret":"fixture-secret-2"}}}})");
  Q4T_CHECK(Ok(rotated));
  auto auth = rotated.value.Find("auth");
  Q4T_CHECK(auth->Find("expires_at")->IsNull() &&
            auth->Find("refresh")->GetString("scope") == "read" &&
            !auth->Find("refresh")->Has("refresh_token"));
  auto bad = [&](const char* text) { return api("POST", path, text).http_status == 400; };
  Q4T_CHECK(bad(R"({"name":"bad","auth":{"type":"static_bearer","token":"x","mcp_server_url":"http://a.example.test"}})"));
  Q4T_CHECK(bad(R"({"name":"bad","auth":{"type":"static_bearer","token":"x","mcp_server_url":"https://a@b.example.test"}})"));
  Q4T_CHECK(bad(R"({"name":"bad","auth":{"type":"environment_variable","secret_name":"CODEX_HOME","secret_value":"x","networking":{"type":"unrestricted"}}})"));
  Q4T_CHECK(bad(R"({"name":"bad","auth":{"type":"environment_variable","secret_name":"VALID","secret_value":"line\nfeed","networking":{"type":"unrestricted"}}})"));
  auto env = api("POST", path,R"({"name":"env","auth":{"type":"environment_variable",
    "secret_name":"PROJECT_KEY","secret_value":"fixture-env-1",
    "networking":{"type":"limited","allowed_hosts":["EXAMPLE.COM"]}}})");
  Q4T_CHECK(Ok(env) && !env.value.Find("auth")->Has("secret_value") &&
            env.value.Find("auth")->Find("networking")->GetArray("allowed_hosts")->array.front().str == "example.com");
  auto env_path = path + "/" + env.value.GetString("id");
  Q4T_CHECK(Ok(api("POST", env_path, R"({"auth":{"type":"environment_variable","secret_value":"fixture-env-2"}})")));
  Q4T_CHECK(Ok(api("DELETE", env_path)));
  auto remaining = api("GET", path + "?status=active");
  Q4T_CHECK(Ok(remaining) && remaining.value.GetArray("data")->array.size() == 1 &&
            remaining.value.GetString("first_id") == id);
  return true;
}

namespace {
// Padding changes the number of UTF-8 bytes without changing the stored name.
std::string PaddedVaultName() {
  return std::string(1048574, ' ') + "\u3000界";
}

std::string VaultNameBody(const std::string& name, bool credential = false) {
  constexpr auto auth =
      R"({"auth":{"type":"static_bearer","token":"fixture",)"
      R"("mcp_server_url":"https://records.example.test/mcp"}})";
  auto input = Parse(credential ? auth : "{}");
  auto label = Parse(R"("")");
  label.str = name;
  Set(&input, "name", std::move(label));
  return OutputJson(input);
}
}  // namespace

Q4T_TEST(vault_create_checks_name_before_and_after_trimming) {
  Fixture f;
  ObjectStore store(f.options);
  auto create = [&](const std::string& name) {
    return HandleAgentVault(store, "POST", "/v1/vaults", VaultNameBody(name),
                            Access());
  };
  const auto large = PaddedVaultName();
  const auto created = create(large);
  Q4T_CHECK(Ok(created) && created.http_status == 201 &&
            created.value.GetString("name") == "界");
  const auto over = create(large + " ");
  Q4T_CHECK(over.http_status == 400 && over.value.GetString("param") == "name");
  std::string wide;
  for (int i = 0; i < 85; ++i) wide += "界";
  wide += ".";
  Q4T_CHECK(create(wide).value.GetString("name") == wide);
  Q4T_CHECK(create(wide + ".").http_status == 400);
  Q4T_CHECK(create("\u3000\t").http_status == 400);
  Q4T_CHECK(HandleAgentVault(store, "POST", "/v1/vaults", R"({"name":null})",
                             Access()).http_status == 400);
  return true;
}

Q4T_TEST(vault_rename_keeps_the_original_name_on_rejection) {
  Fixture f;
  ObjectStore store(f.options);
  const auto vault = HandleAgentVault(store, "POST", "/v1/vaults",
                                      R"({"name":"original"})", Access());
  Q4T_CHECK(Ok(vault));
  const auto path = "/v1/vaults/" + vault.value.GetString("id");
  auto rename = [&](const std::string& body) {
    return HandleAgentVault(store, "POST", path, body, Access());
  };
  const auto large = PaddedVaultName();
  Q4T_CHECK(rename(VaultNameBody(large + " ")).http_status == 400);
  auto get = [&] { return HandleAgentVault(store, "GET", path, "", Access()); };
  Q4T_CHECK(get().value.GetString("name") == "original");
  Q4T_CHECK(rename(VaultNameBody(large)).value.GetString("name") == "界");
  Q4T_CHECK(rename("{}").value.GetString("name") == "界");
  const auto cleared = rename(R"({"name":null})");
  Q4T_CHECK(Ok(cleared) && cleared.value.Has("name") &&
            cleared.value.Find("name")->IsNull());
  const auto read_back = get();
  Q4T_CHECK(Ok(read_back) && read_back.value.Has("name") &&
            read_back.value.Find("name")->IsNull());
  return true;
}

Q4T_TEST(vault_credential_uses_the_same_limits_before_storage) {
  Fixture f;
  ObjectStore store(f.options);
  const auto vault =
      HandleAgentVault(store, "POST", "/v1/vaults", "{}", Access());
  Q4T_CHECK(Ok(vault));
  const auto path =
      "/v1/vaults/" + vault.value.GetString("id") + "/credentials";
  auto create = [&](const std::string& name) {
    return HandleAgentVault(store, "POST", path, VaultNameBody(name, true),
                            Access());
  };
  const auto large = PaddedVaultName();
  const auto created = create(large);
  Q4T_CHECK(Ok(created) && created.http_status == 201 &&
            created.value.GetString("name") == "界");
  const auto over = create(large + " ");
  Q4T_CHECK(over.http_status == 400 && over.value.GetString("param") == "name");
  const auto listed = HandleAgentVault(store, "GET", path, "", Access());
  const auto* entries = listed.value.GetArray("data");
  Q4T_CHECK(Ok(listed) && entries && entries->array.size() == 1);
  return true;
}

Q4T_TEST(vault_create_metadata_preserves_creation_fields_across_lifecycle) {
  Fixture f;
  ObjectStore store(f.options);
  const std::string root = "/v1/vaults";
  Json metadata = Parse(R"({"team":"release"})");
  std::string key;
  for (size_t i = 0; i < 256; ++i) key += "界";
  metadata.object.emplace_back(key, Parse(R"("宽键")"));
  for (size_t i = metadata.object.size(); i < 1024; ++i) {
    metadata.object.emplace_back("key-" + std::to_string(i),
                                 Parse(R"("field")"));
  }
  auto call = [&](std::string_view verb, const std::string& route,
                  std::string data = "") {
    return HandleAgentVault(store, verb, route, data, Access());
  };
  auto body = Parse("{}");
  Set(&body, "metadata", metadata);
  const auto created = call("POST", root, OutputJson(body));
  Q4T_CHECK(Ok(created) && created.http_status == 201);
  const auto path = root + "/" + created.value.GetString("id");
  const auto expected = OutputJson(metadata);
  const auto same = [&](const ObjectReply& reply) {
    const auto* value = reply.value.Find("metadata");
    return Ok(reply) && value && OutputJson(*value) == expected;
  };
  Q4T_CHECK(same(created));
  Q4T_CHECK(same(call("GET", path)));
  Q4T_CHECK(same(call("POST", path, R"({"name":"Renamed"})")));
  auto page = call("GET", root + "?metadata%5Bteam%5D=release");
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 1);
  Q4T_CHECK(OutputJson(*page.value.GetArray("data")->array[0].Find(
                "metadata")) == expected);
  Q4T_CHECK(HandleAgentVault(store, "GET", path, "", Access("client:peer"))
                .http_status == 404);
  Q4T_CHECK(call("POST", path, OutputJson(body)).http_status == 400);
  Q4T_CHECK(same(call("GET", path)));
  Q4T_CHECK(Ok(call("DELETE", path)));
  Q4T_CHECK(same(call("GET", path)));
  return true;
}

Q4T_TEST(vault_create_metadata_checks_counts_unicode_and_nullable_fields) {
  Fixture f;
  ObjectStore store(f.options);
  const std::string root = "/v1/vaults";
  auto post = [&](const Json& metadata) {
    auto body = Parse("{}");
    Set(&body, "metadata", metadata);
    return HandleAgentVault(store, "POST", root, OutputJson(body), Access());
  };
  auto body = Parse(R"({"team":"q4t"})");
  for (size_t i = 1; i < 1025; ++i)
    body.object.emplace_back(std::to_string(i), Parse(R"("x")"));
  Q4T_CHECK(post(body).http_status == 400);
  std::string key;
  for (size_t i = 0; i < 257; ++i) key += "界";
  body = Parse("{}");
  body.object.emplace_back(key, Parse(R"("x")"));
  Q4T_CHECK(post(body).http_status == 400);
  Q4T_CHECK(post(Parse(R"({"":"x"})")).http_status == 400);
  Q4T_CHECK(post(Parse(R"({"team":7})")).http_status == 400);
  Q4T_CHECK(post(Parse("[]")).http_status == 400);
  auto too_long = Parse("{}");
  auto value = Parse(R"("")");
  value.str.assign(1048577, 'x');
  Set(&too_long, "long", std::move(value));
  Q4T_CHECK(post(too_long).http_status == 400);
  const auto created = post(Parse("null"));
  Q4T_CHECK(Ok(created) && created.value.Find("metadata")->object.empty());
  const auto path = root + "/" + created.value.GetString("id");
  Q4T_CHECK(
      HandleAgentVault(store, "POST", path, R"({"metadata":null})", Access())
          .http_status == 400);
  std::string query;
  for (int i = 0; i < 17; ++i)
    query += (i ? "&" : "?") + std::string("metadata%5Bk") + std::to_string(i) +
             "%5D=x";
  Q4T_CHECK(
      HandleAgentVault(store, "GET", root + query, "", Access()).http_status ==
      400);
  return true;
}

Q4T_TEST(vault_create_metadata_restores_full_unicode_values_from_storage) {
  Fixture f;
  const std::string root = "/v1/vaults";
  std::string wide;
  wide.reserve(4 * 1048576);
  for (size_t i = 0; i < 1048576; ++i) wide += "🌍";
  // Five legal fields also exceed the 16 MiB schema/compiler input budget.
  // The normal application body limit and the object-store quotas still apply.
  auto fields = Parse("{}");
  for (int i = 0; i < 5; ++i) {
    Json value = Parse(R"("")");
    value.str = wide;
    fields.object.emplace_back(std::to_string(i), std::move(value));
  }
  auto body = Parse("{}");
  Set(&body, "metadata", std::move(fields));
  const auto access = [] {
    return StateAccess{"client:vault-large", Clock::now() + 30s, {}};
  };
  std::string path;
  {
    ObjectStore store(f.options);
    const auto created =
        HandleAgentVault(store, "POST", root, OutputJson(body), access());
    Q4T_CHECK(Ok(created) && created.http_status == 201);
    path = root + "/" + created.value.GetString("id");
  }
  ObjectStore reopened(f.options);
  auto restored = HandleAgentVault(reopened, "GET", path, "", access());
  Q4T_CHECK(Ok(restored));
  const auto* metadata = restored.value.Find("metadata");
  Q4T_CHECK(metadata && metadata->object.size() == 5);
  for (const auto& field : metadata->object)
    Q4T_CHECK(field.second.str == wide);
  auto replaced = HandleAgentVault(
      reopened, "POST", path, R"({"metadata":{"team":"release"}})", access());
  Q4T_CHECK(Ok(replaced) &&
            replaced.value.Find("metadata")->object.size() == 1);
  return true;
}

Q4T_TEST(agent_vault_sdk_fields_owner_archive_and_session_binding) {
  Fixture f;
  ObjectStore store(f.options);
  const std::string base = "/v1/vaults";
  auto api = [&](std::string method, std::string path, std::string body = "",
                 StateAccess access = Access()) {
    return HandleAgentVault(store, method, path, body, access);
  };
  auto first = api("POST", base,
      R"({"name":"　 项目资料　","metadata":{"team":"资料","a":"1"}})");
  Q4T_CHECK(Ok(first));
  const auto id = first.value.GetString("id");
  const auto path = base + "/" + id;
  Q4T_CHECK(first.value.GetString("name") == "项目资料" && first.value.object.size() == 5);
  Q4T_CHECK(api("GET", path, "", Access("client:peer")).http_status == 404);
  auto blank = api("POST", base, "null");
  Q4T_CHECK(Ok(blank) && blank.value.Find("name")->IsNull());
  Q4T_CHECK(api("POST", base, R"({"name":null})").http_status == 400);
  Q4T_CHECK(api("POST", base, R"({"name":" \t "})").http_status == 400);
  Q4T_CHECK(api("POST", base, "{\"name\":\"" + std::string(257, 'x') + "\"}").http_status == 400);
  Q4T_CHECK(api("POST", path, R"({"metadata":null})").http_status == 400);
  Q4T_CHECK(api("POST", path, R"({"metadata":{"":"bad"}})").http_status == 400);
  Q4T_CHECK(api("POST", path, R"({"secret":"value"})").http_status == 400);
  auto update = api("POST", path, R"({"name":null})");
  Q4T_CHECK(Ok(update) && update.value.Find("name")->IsNull());
  auto matching = api("GET", base + "?metadata%5Bteam%5D=资料&metadata%5Ba%5D=1&status=active");
  Q4T_CHECK(Ok(matching) && matching.value.GetArray("data")->array.size() == 1);
  auto request = Parse(R"({"agent":{"model":"cpu"},"environment":{"type":"none"},"input":"lookup"})");
  Set(&request, "vault_ids", Parse("[\"" + id + "\"]"));
  AgentSessionStart start;
  Q4T_CHECK(Ok(PrepareDirectAgentSession(store, request, Config(), Access(), "s", 1, &start)));
  auto deleted = api("DELETE", path);
  Q4T_CHECK(Ok(deleted) && deleted.value.GetBool("deleted"));
  Q4T_CHECK(api("POST", path, "{}").http_status == 409);
  auto recovered = api("GET", path);
  Q4T_CHECK(Ok(recovered) && !recovered.value.Has("archived"));
  Q4T_CHECK(PrepareDirectAgentSession(store, request, Config(), Access(), "s", 1, &start).http_status == 404);
  auto archived = api("GET", base + "?status%5B%5D=archived");
  Q4T_CHECK(Ok(archived) && archived.value.GetString("first_id") == id);
  auto both = api("GET", base + "?status[]=active&status[]=archived&limit=1&order=asc");
  Q4T_CHECK(Ok(both) && both.value.GetBool("has_more"));
  auto next = api("GET", base + "?order=asc&after=" + both.value.GetString("last_id"));
  Q4T_CHECK(Ok(next) && next.value.GetArray("data")->array.size() == 1 &&
            next.value.GetString("first_id") != both.value.GetString("first_id"));
  Q4T_CHECK(api("GET", base + "?status=other").http_status == 400);
  Q4T_CHECK(api("GET", base + "?status=active&status[]=archived").http_status == 400);
  Q4T_CHECK(api("GET", base + "?metadata%5B%5D=x").http_status == 400);
  return true;
}

Q4T_TEST(agent_session_vaults_require_owned_identity_and_spend_limit_null_resets) {
  Fixture f;
  ObjectStore store(f.options);
  auto request = Parse(R"({"agent":{"model":"cpu"},"environment":{"type":"none"},
    "input":"records","vault_ids":["vault_1"],"spend_control":{"limit":null}})");
  ObjectRequest vault;
  vault.kind = ObjectKind::kVault;
  vault.operation = ObjectOperation::kPut;
  vault.scope = Access().scope;
  vault.id = "vault_1";
  vault.data = Parse(R"({"id":"vault_1","object":"vault"})");
  Q4T_CHECK(Ok(store.Execute(vault, Access().deadline)));
  AgentSessionStart start;
  Q4T_CHECK(Ok(PrepareDirectAgentSession(store, request, Config(), Access(), "s1", 1, &start)));
  Q4T_CHECK(!start.session.Has("spend_control") &&
            start.session.GetArray("vault_ids")->array.at(0).str == "vault_1");
  Q4T_CHECK(PrepareDirectAgentSession(store, request, Config(), Access("client:other"), "s1", 1, &start).http_status == 404);
  return true;
}

Q4T_TEST(agent_registration_owned_crud_defaults_and_stored_pagination) {
  Fixture f;
  ObjectStore store(f.options);
  const auto api = [&](std::string method, std::string path, std::string body = "",
                       StateAccess access = Access()) {
    return HandleAgentRegistration(store, method, path, body, Config(), access);
  };
  auto first = api("POST", "/v1/agents", R"({"model":"cpu","metadata":{"a":"1"},
    "multi_agent":{"enabled":true},"compaction":{},"tools":[{"type":"function",
    "name":"lookup","description":"Query","parameters":{}},{"type":"web_search"}]})");
  Q4T_CHECK(Ok(first));
  const auto id = first.value.GetString("id");
  const auto path = "/v1/agents/" + id;
  auto unchanged = api("POST", path);
  Q4T_CHECK(Ok(unchanged));
  const auto stored = api("GET", path);
  Q4T_CHECK(Ok(stored) && OutputJson(stored.value) ==
                              OutputJson(unchanged.value));
  Q4T_CHECK(api("POST", path, "null").http_status == 400);
  Q4T_CHECK(api("POST", path, "{").http_status == 400);
  Q4T_CHECK(api("POST", path, "", Access("client:peer")).http_status == 404);
  Q4T_CHECK(api("POST", "/v1/agents").http_status == 400);
  Q4T_CHECK(id.starts_with("agent_") && first.value.GetString("object") == "agent");
  Q4T_CHECK(first.value.Find("compaction")->GetBool("async"));
  Q4T_CHECK(first.value.Find("multi_agent")->GetInt("max_concurrent_subagents") == 6);
  Q4T_CHECK(!first.value.GetArray("tools")->array[0].GetBool("defer_loading"));
  Q4T_CHECK(first.value.GetArray("tools")->array[1].GetString("mode") == "live");
  Q4T_CHECK(api("GET", path, "", Access("client:foreign")).http_status == 404);
  auto changed = api("POST", path, R"({"name":"reader","metadata":null})");
  Q4T_CHECK(Ok(changed) && changed.value.GetString("name") == "reader" &&
            changed.value.Find("metadata")->object.empty());
  Q4T_CHECK(changed.value.GetArray("tools")->array.size() == 2);
  Q4T_CHECK(api("POST", path, R"({"multi_agent":{"enabled":true,"max_concurrent_subagents":0}})").http_status == 400);
  Q4T_CHECK(api("POST", path, R"({"model":"missing"})").http_status == 404);
  Q4T_CHECK(api("POST", path, R"({"tools":[{"type":"mcp","server_label":"docs",
    "transport":{"type":"http","server_url":"https://example.org","headers":{"Authorization":"secret"}}}]})").http_status == 400);
  Q4T_CHECK(api("GET", "/v1/agents?include=x").http_status == 400);
  Q4T_CHECK(api("GET", "/v1/agents/agent_").http_status == 404);
  Q4T_CHECK(api("PUT", path).http_status == 405);
  Q4T_CHECK(api("DELETE", path, "", Access("client:foreign")).http_status == 404);
  Q4T_CHECK(api("POST", path, R"({"unknown":true})").http_status == 400);
  Q4T_CHECK(api("POST", path, R"({"tools":[{"type":"mcp","server_label":"docs",
    "transport":{"type":"http","server_url":"https://exa mple.org"}}]})").http_status == 400);
  Q4T_CHECK(api("POST", path, R"({"tools":[{"type":"mcp","server_label":"docs",
    "transport":{"type":"http","server_url":"https://example.org","headers":{"x-note":"a\u0000b"}}}]})").http_status == 400);
  auto second = api("POST", "/v1/agents", R"({"model":"cpu"})");
  Q4T_CHECK(Ok(second));
  auto page = api("GET", "/v1/agents?order=asc&limit=1");
  Q4T_CHECK(Ok(page) && page.value.GetBool("has_more"));
  const auto cursor = page.value.GetString("last_id");
  auto next = api("GET", "/v1/agents?order=asc&limit=1&after=" + cursor);
  Q4T_CHECK(Ok(next) && !next.value.GetBool("has_more") &&
            next.value.GetString("last_id") != cursor);
  auto removed = api("DELETE", path);
  Q4T_CHECK(Ok(removed) && removed.value.GetString("object") == "agent.deleted" &&
            removed.value.GetString("id") == id && removed.value.GetBool("deleted"));
  Q4T_CHECK(api("GET", path).http_status == 404);
  return true;
}

Q4T_TEST(prompt_realtime_actual_business_definitions_follow_native_wire_schema) {
  const auto path = std::filesystem::path(__FILE__).parent_path().parent_path() /
                    "tools/serve_realtime/prompt_definitions.json";
  std::ifstream file(path);
  Q4T_CHECK(file.good());
  std::ostringstream bytes;
  bytes << file.rdbuf();
  auto definitions = Parse(bytes.str());
  Q4T_CHECK(definitions.IsObject() && definitions.object.size() == 5);
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  for (const auto& [name, definition] : definitions.object) {
    (void)name;
    Q4T_CHECK(Ok(registry.Create(definition, Config(), Access())));
    auto bad = definition;
    SetRequest(&bad, "reasoning", Parse(R"({"effort":"none"})"));
    // Retain the actual original business failure as a negative: the Realtime
    // wire enum differs from internal Responses' default no-reasoning mapping.
    const auto result = registry.Create(bad, Config(), Access());
    Q4T_CHECK(result.http_status == 400 && result.code == "invalid_prompt");
  }
  return true;
}

Q4T_TEST(prompt_agent_history_requires_selected_registration_and_use) {
  Fixture f;
  auto selected = Config();
  selected.responses_multi_agent = true;
  const auto definition = Parse(R"({
    "request":{"input":[
      {"type":"multi_agent_call","action":"wait_agent","call_id":"ac",
       "id":null,"arguments":"{\"target\":\"root/reader\"}",
       "agent":{"agent_name":"root"}},
      {"type":"message","id":"child","status":"completed","role":"assistant",
       "agent":{"agent_name":"root/reader"},"content":[
       {"type":"output_text","text":"internal","annotations":[]}]},
      {"type":"multi_agent_call_output","action":"wait_agent","call_id":"ac",
       "output":[{"type":"output_text","text":"794","annotations":[]}]},
      {"role":"user","content":"Answer {{question}}"}]},
    "variables":{"question":"string"}})");
  std::string id;
  {
    ObjectStore store(f.options);
    PromptRegistry registry(store);
    Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status ==
              400);
    auto other = definition;
    Set(&other, "api", Parse(R"("realtime")"));
    Q4T_CHECK(registry.Create(other, selected, Access()).http_status == 400);
    other = definition;
    SetRequest(&other, "multi_agent", Parse(R"({"enabled":true})"));
    Q4T_CHECK(registry.Create(other, selected, Access()).http_status == 400);
    auto created = registry.Create(Parse(
        R"({"request":{"input":"plain"},"variables":{}})"), Config(),
        Access());
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    Q4T_CHECK(registry.Append(id, 1, definition, Config(), Access())
                  .http_status == 400);
    Q4T_CHECK(Ok(registry.Append(id, 1, definition, selected, Access())));
  }
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  const auto version = registry.Retrieve(id, "2", Access());
  Q4T_CHECK(Ok(version));
  Q4T_CHECK(OutputJson(*version.value.Find("definition")) ==
            OutputJson(definition));
  Q4T_CHECK(!registry.Retrieve(id, "2", Access("client:other")).ok());
  const auto request = Parse(
      "{\"prompt\":{\"id\":\"" + id +
      R"(","variables":{"question":"the revision"}},"store":false})");
  Q4T_CHECK(registry.Expand(request, Config(), Access()).http_status == 400);
  auto expanded = registry.Expand(request, selected, Access());
  Q4T_CHECK(Ok(expanded));
  Q4T_CHECK(expanded.value.Find("prompt")->GetString("version") == "2");
  Q4T_CHECK(!expanded.value.Has("multi_agent"));
  ResponsesExecution run(store);
  Q4T_CHECK(Ok(run.Prepare(request, selected, Access(), 42)));
  Q4T_CHECK(run.Envelope().multi_agent_beta);
  Q4T_CHECK(!run.Envelope().options.Has("multi_agent"));
  const auto& chat = run.Generation().generation_request;
  std::string prompt, param, code;
  std::vector<VisionItem> media;
  Q4T_CHECK(PrepareChatPrompt(run.Generation().chat.Request(chat),
                              run.Generation().chat.constraints, &prompt,
                              &media, &param, &code));
  Q4T_CHECK(prompt.contains("794") && !prompt.contains("internal") &&
            prompt.contains("Answer the revision"));
  Q4T_CHECK(Ok(registry.Select(id, 2, "1", Access())));
  auto plain = Parse("{\"prompt\":{\"id\":\"" + id + "\"}}");
  Q4T_CHECK(Ok(registry.Expand(plain, Config(), Access())));
  auto pinned = request;
  Set(&pinned, "prompt", *expanded.value.Find("prompt"));
  Q4T_CHECK(!registry.Expand(pinned, Config(), Access()).ok());
  Q4T_CHECK(Ok(registry.Expand(pinned, selected, Access())));
  return true;
}

Q4T_TEST(prompt_agent_history_checks_the_combined_call_sequence) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto selected = Config();
  selected.responses_multi_agent = true;
  const auto definition = Parse(R"({"variables":{},"request":{"input":[
    {"type":"multi_agent_call","action":"list_agents","call_id":"a",
     "arguments":"{}"}]}})");
  const auto created = registry.Create(definition, selected, Access());
  Q4T_CHECK(Ok(created));
  const auto start = "{\"prompt\":{\"id\":\"" +
                     created.value.GetString("id") + "\"},\"input\":[";
  auto finish = Parse(R"({"type":"multi_agent_call_output",
      "action":"list_agents","call_id":"a","output":[
      {"type":"output_text","text":"reader"}]})");
  const auto invoke = [&](const Json& result, std::string extra = "") {
    const auto request = Parse(start + extra + OutputJson(result) + "]}");
    ResponsesExecution execution(store);
    return execution.Prepare(request, selected, Access(), 42);
  };
  Q4T_CHECK(Ok(invoke(finish)));
  Q4T_CHECK(!invoke(finish, R"({"role":"developer","content":"split"},)")
                 .ok());
  Q4T_CHECK(!invoke(finish, R"({"type":"function_call","name":"read",
            "call_id":"a","arguments":"{}"},)").ok());
  Set(&finish, "action", Parse(R"("wait_agent")"));
  Q4T_CHECK(!invoke(finish).ok());
  Set(&finish, "action", Parse(R"("list_agents")"));
  Set(&finish, "call_id", Parse(R"("b")"));
  Q4T_CHECK(!invoke(finish).ok());
  return true;
}

Q4T_TEST(prompt_versions_are_immutable_and_default_selection_is_cas) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  const auto first = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(first));
  Record(first.value);
  const auto id = first.value.GetString("id");
  Q4T_CHECK(first.value.GetInt("revision") == 1);
  auto original = registry.Retrieve(id, "1", Access());
  Q4T_CHECK(Ok(original));
  Record(original.value);
  auto second =
      registry.Append(id, 1, Definition("new {{value}}"), Config(), Access());
  Q4T_CHECK(Ok(second) && second.value.GetString("default_version") == "2");
  Q4T_CHECK(
      registry.Append(id, 1, Definition(), Config(), Access()).http_status ==
      409);
  Q4T_CHECK(OutputJson(registry.Retrieve(id, "1", Access()).value) ==
            OutputJson(original.value));
  Q4T_CHECK(registry.Select(id, 1, "1", Access()).http_status == 409);
  auto selected = registry.Select(id, 2, "1", Access());
  Q4T_CHECK(Ok(selected) && selected.value.GetInt("revision") == 3);
  Q4T_CHECK(registry.Select(id, 3, "99", Access()).http_status == 404);
  Q4T_CHECK(registry.Select(id, 3, "1", Access()).value.GetInt("revision") ==
            3);
  auto expanded = registry.Expand(Request(id), Config(), Access());
  Q4T_CHECK(Ok(expanded) &&
            expanded.value.Find("prompt")->GetString("version") == "1");
  return true;
}

Q4T_TEST(prompt_concurrent_append_has_one_committed_version) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto first = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(first));
  const auto id = first.value.GetString("id");
  ObjectReply left, right;
  std::jthread a([&] {
    left =
        registry.Append(id, 1, Definition("a {{value}}"), Config(), Access());
  });
  std::jthread b([&] {
    right =
        registry.Append(id, 1, Definition("b {{value}}"), Config(), Access());
  });
  a.join();
  b.join();
  Q4T_CHECK(left.ok() != right.ok());
  Q4T_CHECK((left.ok() ? right : left).http_status == 409);
  auto read = registry.Retrieve(id, "", Access());
  Q4T_CHECK(Ok(read));
  Q4T_CHECK(read.value.GetInt("revision") == 2 &&
            read.value.GetArray("versions")->array.size() == 2);
  return true;
}

Q4T_TEST(prompt_scope_isolates_lookup_mutation_and_pagination) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto one = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(one));
  auto two = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(two));
  const auto id = one.value.GetString("id");
  auto other = Access("client:prompt-b");
  Q4T_CHECK(registry.Retrieve(id, "", other).http_status == 404);
  Q4T_CHECK(registry.Expand(Request(id), Config(), other).http_status == 404);
  Q4T_CHECK(registry.Append(id, 1, Definition(), Config(), other).http_status ==
            404);
  Q4T_CHECK(registry.Select(id, 1, "1", other).http_status == 404);
  Q4T_CHECK(registry.Erase(id, other).http_status == 404);
  ObjectRequest page;
  page.limit = 1;
  page.descending = false;
  auto start = registry.List(page, Access());
  Q4T_CHECK(Ok(start));
  Record(start.value);
  Q4T_CHECK(start.value.GetBool("has_more") &&
            start.value.GetArray("data")->array.size() == 1);
  page.after = start.value.GetString("last_id");
  auto end = registry.List(page, Access());
  Q4T_CHECK(Ok(end));
  Q4T_CHECK(!end.value.GetBool("has_more") &&
            end.value.GetString("first_id") != page.after);
  page.after.clear();
  auto empty = registry.List(page, other);
  Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty());
  return true;
}

Q4T_TEST(prompt_substitution_is_single_pass_and_preserves_typed_media) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto definition = Parse(R"({"request":{"instructions":"Say {{label}}",
    "input":[{"role":"user","content":[{"type":"input_text","text":"Read {{text}} {{photo}} {{doc}}"}]}]},
    "variables":{"label":"string","text":"input_text","photo":"input_image","doc":"input_file"}})");
  auto created = registry.Create(definition, Config(), Access());
  Q4T_CHECK(Ok(created));
  auto request =
      Parse("{\"prompt\":{\"id\":\"" + created.value.GetString("id") + R"(",
    "variables":{"label":"{{text}} \\\n\"literal\"","text":{"type":"input_text","text":"{{label}}"},
    "photo":{"type":"input_image","image_url":"data:image/png;base64,AA==","detail":"low"},
    "doc":{"type":"input_file","file_id":"file_real"}}}})");
  auto expanded = registry.Expand(request, Config(), Access());
  Q4T_CHECK(Ok(expanded));
  Q4T_CHECK(expanded.value.GetString("instructions").find("{{text}}") !=
            std::string::npos);
  const auto& content =
      expanded.value.GetArray("input")->array[0].GetArray("content")->array;
  Q4T_CHECK(content.size() == 6 && content[1].GetString("text") == "{{label}}");
  Q4T_CHECK(content[3].GetString("image_url") == "data:image/png;base64,AA==");
  Q4T_CHECK(content[5].GetString("file_id") == "file_real");
  auto bad = request;
  auto ref = *bad.Find("prompt");
  auto vars = *ref.Find("variables");
  Set(&vars, "text", Parse("42"));
  Set(&ref, "variables", vars);
  Set(&bad, "prompt", ref);
  Q4T_CHECK(registry.Expand(bad, Config(), Access()).http_status == 400);
  return true;
}

Q4T_TEST(prompt_missing_extra_and_media_instruction_variables_are_rejected) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto created = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  for (const auto* values : {"null", "[]", "{}", R"({"name":"n","value":42})",
                             R"({"name":"n","value":"v","extra":"x"})"}) {
    auto request = Request(id);
    auto reference = *request.Find("prompt");
    Set(&reference, "variables", Parse(values));
    Set(&request, "prompt", reference);
    Q4T_CHECK(registry.Expand(request, Config(), Access()).http_status == 400);
  }
  auto media = Parse(
      R"({"request":{"instructions":"{{image}}"},"variables":{"image":"input_image"}})");
  Q4T_CHECK(registry.Create(media, Config(), Access()).http_status == 400);
  auto unused = Parse(
      R"({"request":{"instructions":"literal"},"variables":{"unused":"string"}})");
  Q4T_CHECK(registry.Create(unused, Config(), Access()).http_status == 400);
  return true;
}

Q4T_TEST(
    prompt_large_file_variable_preserves_source_without_inline_copy_limit) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  const auto definition = Parse(R"({"request":{"input":[{"role":"user",
    "content":"Read {{file}}"}]},"variables":{"file":"input_file"}})");
  const auto created = registry.Create(definition, Config(), Access());
  Q4T_CHECK(Ok(created));
  std::string encoded(4 * ((50000000ULL + 2) / 3), 'A');
  encoded.back() = '=';
  auto request =
      Parse("{\"prompt\":{\"id\":\"" + created.value.GetString("id") +
            R"(","variables":{"file":{
        "type":"input_file","filename":"capacity.bin","file_data":")" +
            encoded + R"("}}}})");
  const auto result = registry.Expand(request, Config(), Access());
  Q4T_CHECK(Ok(result));
  const auto& content =
      result.value.GetArray("input")->array[0].GetArray("content")->array;
  Q4T_CHECK(content.size() == 2 &&
            content[1].GetString("file_data") == encoded);
  Q4T_CHECK(content[1].GetString("filename") == "capacity.bin");
  return true;
}

Q4T_TEST(prompt_text_substitution_preserves_exact_cache_boundary) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto definition = Parse(R"({"request":{"input":[{"role":"user","content":[
    {"type":"input_text","text":"start {{x}} end","prompt_cache_breakpoint":{"mode":"explicit","ttl":"12h"}}]}]},
    "variables":{"x":"input_text"}})");
  auto created = registry.Create(definition, Config(), Access());
  Q4T_CHECK(Ok(created));
  auto request = Parse(
      "{\"prompt\":{\"id\":\"" + created.value.GetString("id") +
      R"(","variables":{"x":{"type":"input_text","text":"value","prompt_cache_breakpoint":{"mode":"explicit","ttl":"30m"}}}}})");
  auto expanded = registry.Expand(request, Config(), Access());
  Q4T_CHECK(Ok(expanded));
  const auto& parts =
      expanded.value.GetArray("input")->array[0].GetArray("content")->array;
  Q4T_CHECK(parts.size() == 3 && !parts[0].Has("prompt_cache_breakpoint"));
  Q4T_CHECK(parts[1].Find("prompt_cache_breakpoint")->GetString("ttl") ==
            "30m");
  Q4T_CHECK(parts[2].Find("prompt_cache_breakpoint")->GetString("ttl") ==
            "12h");
  return true;
}

Q4T_TEST(prompt_version_capacity_and_cancel_preserve_existing_state) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto created = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  for (int64_t version = 1; version < 64; ++version)
    Q4T_CHECK(
        Ok(registry.Append(id, version, Definition(), Config(), Access())));
  auto before = registry.Retrieve(id, "", Access());
  Q4T_CHECK(Ok(before));
  Q4T_CHECK(registry.Append(id, 64, Definition(), Config(), Access()).code ==
            "prompt_version_capacity");
  auto cancelled = Access();
  cancelled.cancelled = [] { return true; };
  Q4T_CHECK(!registry.Select(id, 64, "1", cancelled).ok());
  auto expired = Access();
  expired.deadline = Clock::now() - 1ms;
  Q4T_CHECK(!registry.Select(id, 64, "1", expired).ok());
  auto after = registry.Retrieve(id, "", Access());
  Q4T_CHECK(Ok(after));
  Q4T_CHECK(OutputJson(before.value) == OutputJson(after.value));
  return true;
}

Q4T_TEST(prompt_definition_cannot_set_authority_or_rewrite_message_roles) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  for (const auto* field : {"store", "background", "conversation", "prompt",
                            "client_id", "request_timeout_ms"}) {
    auto definition = Definition();
    auto request = *definition.Find("request");
    Set(&request, field, Parse("null"));
    Set(&definition, "request", request);
    Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status ==
              400);
  }
  auto role = Parse(
      R"({"request":{"input":[{"role":"{{role}}","content":"x"}]},"variables":{"role":"string"}})");
  Q4T_CHECK(registry.Create(role, Config(), Access()).http_status == 400);
  auto text_extra = Parse(
      R"({"request":{"input":[{"role":"user","content":[{"type":"input_text","text":"{{x}}","unknown":1}]}]},"variables":{"x":"string"}})");
  Q4T_CHECK(registry.Create(text_extra, Config(), Access()).http_status == 400);
  return true;
}

Q4T_TEST(prompt_effective_request_uses_overrides_and_actual_context) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto created = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(created));
  auto request =
      Request(created.value.GetString("id"),
              R"(,"instructions":"override","temperature":0.5,"store":false)");
  ResponsesExecution run(store);
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
  Q4T_CHECK(run.Envelope().options.GetString("instructions") == "override");
  Q4T_CHECK(run.Envelope().options.Find("temperature")->number == 0.5);
  Q4T_CHECK(!run.Envelope().store);
  const auto& chat = run.Generation().generation_request;
  std::string prompt, param, code;
  std::vector<VisionItem> media;
  Q4T_CHECK(PrepareChatPrompt(run.Generation().chat.Request(chat),
                              run.Generation().chat.constraints, &prompt,
                              &media, &param, &code));
  Q4T_CHECK(prompt.find("override") != prompt.npos &&
            prompt.find("42") != prompt.npos &&
            prompt.find("current") != prompt.npos);
  Q4T_CHECK(prompt.find("Answer reader") == prompt.npos &&
            prompt.find("{{") == prompt.npos);
  Q4T_CHECK(run.Envelope().options.Find("prompt")->GetString("version") == "1");
  const auto* reference = run.Output().Snapshot().Find("prompt");
  Q4T_CHECK(reference &&
            OutputJson(*reference) ==
                OutputJson(*run.Envelope().options.Find("prompt")));
  return true;
}

Q4T_TEST(prompt_expansion_cannot_bypass_client_output_or_input_bounds) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto definition = Definition();
  auto req = *definition.Find("request");
  Set(&req, "max_output_tokens", Parse("128"));
  Set(&definition, "request", req);
  auto created = registry.Create(definition, Config(), Access());
  Q4T_CHECK(Ok(created));
  auto config = Config();
  ClientLimits limits;
  limits.max_output_tokens = 8;
  config.client_limits = &limits;
  ResponsesExecution run(store);
  auto result =
      run.Prepare(Request(created.value.GetString("id")), config, Access(), 42);
  Q4T_CHECK(result.http_status == 400 &&
            result.code == "client_output_limit_exceeded");
  auto override =
      Request(created.value.GetString("id"), R"(,"max_output_tokens":8)");
  ResponsesExecution allowed(store);
  Q4T_CHECK(Ok(allowed.Prepare(override, config, Access(), 42)));
  auto too_large = Definition(std::string(262144, 'x') + "{{value}}");
  Q4T_CHECK(registry.Create(too_large, Config(), Access()).http_status == 413);
  std::string repeated;
  for (int i = 0; i < 512; ++i) repeated += "{{value}}";
  auto amplified = registry.Create(Definition(repeated), Config(), Access());
  Q4T_CHECK(Ok(amplified));
  auto big = Request(amplified.value.GetString("id"));
  auto ref = *big.Find("prompt");
  auto vars = *ref.Find("variables");
  Json text;
  text.type = Json::Type::kString;
  text.str.assign(400000, 'x');
  Set(&vars, "value", text);
  Set(&ref, "variables", vars);
  Set(&big, "prompt", ref);
  Q4T_CHECK(registry.Expand(big, Config(), Access()).code ==
            "prompt_expansion_limit");
  return true;
}

Q4T_TEST(
    prompt_queue_restores_frozen_version_after_registry_change_and_delete) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto created = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  ResponsesExecution queued(store);
  Q4T_CHECK(
      Ok(queued.Prepare(Request(id, R"(,"background":true,"stream":true)"),
                        Config(), Access(), 42, true)));
  const auto original = OutputJson(queued.Generation().generation_request);
  std::string wire;
  Q4T_CHECK(Ok(queued.Begin(&wire)));
  Q4T_CHECK(Ok(registry.Append(id, 1, Definition("changed {{value}}"), Config(),
                               Access())));
  Q4T_CHECK(Ok(registry.Erase(id, Access())));
  ResponsesExecution restored(store);
  Q4T_CHECK(Ok(restored.RestoreQueued(queued.Id(), Config(), Access())));
  Q4T_CHECK(OutputJson(restored.Generation().generation_request) == original);
  Q4T_CHECK(restored.Envelope().options.Find("prompt")->GetString("version") ==
            "1");
  Q4T_CHECK(Ok(restored.StartRunning(&wire)));
  ResponseDelta text;
  text.kind = ResponseDelta::Kind::kContent;
  text.text = "42";
  Q4T_CHECK(restored.Append(text, "null", &wire));
  Q4T_CHECK(Ok(restored.Finish(false, 0, {12, 0, 2, 0}, 43, &wire)));
  const auto* reference = restored.Output().Snapshot().Find("prompt");
  Q4T_CHECK(reference && reference->GetString("id") == id &&
            reference->GetString("version") == "1");
  Record(restored.Output().Snapshot());
  auto record = ResponsesState(store).ReadRecord(queued.Id(), Access());
  Q4T_CHECK(Ok(record));
  Q4T_CHECK(record.value.Find("request")->Find("prompt")->GetString(
                "version") == "1");
  Q4T_CHECK(record.value.GetArray("history")->array.size() == 2);
  for (const auto& event : record.value.GetArray("events")->array) {
    if (const auto* response = event.Find("response")) {
      Q4T_CHECK(response->Find("prompt") &&
                OutputJson(*response->Find("prompt")) ==
                    OutputJson(*reference));
    }
    Record(event);
  }
  return true;
}

Q4T_TEST(prompt_registry_restart_preserves_versions_and_default) {
  Fixture f;
  std::string id, previous;
  {
    ObjectStore store(f.options);
    PromptRegistry registry(store);
    auto created = registry.Create(Definition(), Config(), Access());
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    Q4T_CHECK(Ok(registry.Append(id, 1, Definition("v2 {{value}}"), Config(),
                                 Access())));
    previous = OutputJson(registry.Retrieve(id, "1", Access()).value);
  }
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto read = registry.Retrieve(id, "", Access());
  Q4T_CHECK(Ok(read));
  Q4T_CHECK(read.value.GetString("default_version") == "2");
  Q4T_CHECK(OutputJson(registry.Retrieve(id, "1", Access()).value) == previous);
  auto expanded = registry.Expand(Request(id), Config(), Access());
  Q4T_CHECK(Ok(expanded));
  Q4T_CHECK(OutputJson(expanded.value).find("v2 ") != std::string::npos);
  return true;
}

Q4T_TEST(prompt_storage_failure_does_not_block_plain_stateless_generation) {
  Fixture f;
  f.options.directory = "/proc/q4t-prompts-no-storage";
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto failed = registry.Expand(Request("prompt_none"), Config(), Access());
  Q4T_CHECK(!failed.ok());
  ResponsesExecution plain(store);
  Q4T_CHECK(Ok(plain.Prepare(
      Parse(
          R"({"input":"ordinary","store":false,"reasoning":{"effort":"none"}})"),
      Config(), Access(), 42)));
  return true;
}

Q4T_TEST(prompt_api_enforces_routes_revision_body_and_query) {
  Fixture f;
  ObjectStore store(f.options);
  Json body = Parse("{}");
  Set(&body, "definition", Definition());
  auto created = Api(store, "POST", "/v1/prompts", body);
  Q4T_CHECK(Ok(created));
  const auto path = "/v1/prompts/" + created.value.GetString("id");
  Q4T_CHECK(Api(store, "POST", path + "/versions", body).http_status == 400);
  Set(&body, "expected_revision", Parse("1"));
  auto append = Api(store, "POST", path + "/versions", body);
  Q4T_CHECK(Ok(append));
  Q4T_CHECK(Api(store, "POST", path + "/versions", body).http_status == 409);
  auto version = Api(store, "GET", path + "/versions/2");
  Q4T_CHECK(Ok(version));
  Record(version.value);
  Q4T_CHECK(Api(store, "POST", path,
                Parse(R"({"default_version":"1","expected_revision":2})"))
                .ok());
  for (const auto* suffix :
       {"?owner=other", "/versions/02", "/versions/2/more", "#fragment"})
    Q4T_CHECK(!Api(store, "GET", path + suffix).ok());
  Q4T_CHECK(Api(store, "GET", path, Parse("{}")).http_status == 400);
  Q4T_CHECK(Api(store, "PUT", path, body).http_status == 405);
  Q4T_CHECK(Api(store, "POST", path + "/versions/2", body).http_status == 405);
  Q4T_CHECK(Api(store, "GET", "/v1/prompts?limit=0").http_status == 400);
  Q4T_CHECK(Api(store, "GET", "/v1/prompts?limit=1&limit=2").http_status ==
            400);
  Q4T_CHECK(Api(store, "GET", "/v1/prompts?order=unknown").http_status == 400);
  auto list = Api(store, "GET", "/v1/prompts?limit=1&order=asc");
  Q4T_CHECK(Ok(list));
  Record(list.value);
  auto erased = Api(store, "DELETE", path);
  Q4T_CHECK(Ok(erased));
  Record(erased.value);
  Q4T_CHECK(Api(store, "GET", path).http_status == 404);
  return true;
}

Q4T_TEST(prompt_management_route_partitions_reads_and_writes) {
  for (const auto* path : {"/v1/prompts", "/v1/prompts/prompt_a",
                           "/v1/prompts/prompt_a/versions/1"}) {
    Q4T_CHECK(PromptMethodAllowed("GET", path));
    Q4T_CHECK(ClassifyHttpConnection("GET", path) ==
              HttpConnectionClass::kObservation);
    Q4T_CHECK(!IsCancellationRequest("GET", path));
  }
  for (const auto* path : {"/v1/prompts", "/v1/prompts/prompt_a",
                           "/v1/prompts/prompt_a/versions"}) {
    Q4T_CHECK(PromptMethodAllowed("POST", path));
    Q4T_CHECK(ClassifyHttpConnection("POST", path) ==
              HttpConnectionClass::kBusiness);
  }
  Q4T_CHECK(!PromptMethodAllowed("DELETE", "/v1/prompts/prompt_a/versions/1"));
  Q4T_CHECK(!PromptMethodAllowed("GET", "/v1/prompts/../versions/1"));
  Q4T_CHECK(
      !PromptMethodAllowed("GET", "/v1/prompts/prompt_a/versions/1/extra"));
  return true;
}

Q4T_TEST(prompt_snapshot_pins_version_and_survives_registry_deletion) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto created = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  const auto reference = *Request(id).Find("prompt");
  PromptSnapshot original;
  Q4T_CHECK(Ok(registry.Resolve(reference, Access(), &original)));
  const auto bytes = OutputJson(original.request);
  Q4T_CHECK(original.api == PromptApi::kResponses &&
            original.scope == Access().scope &&
            original.reference.GetString("version") == "1");
  Q4T_CHECK(Ok(
      registry.Append(id, 1, Definition("new {{value}}"), Config(), Access())));
  PromptSnapshot latest;
  Q4T_CHECK(Ok(registry.Resolve(reference, Access(), &latest)));
  Q4T_CHECK(latest.reference.GetString("version") == "2" &&
            OutputJson(latest.request) != bytes);
  Q4T_CHECK(Ok(registry.Select(id, 2, "1", Access())));
  Q4T_CHECK(Ok(registry.Erase(id, Access())));
  Q4T_CHECK(OutputJson(original.request) == bytes &&
            original.reference.GetString("version") == "1");
  Q4T_CHECK(registry.Resolve(reference, Access(), &original).http_status ==
            404);
  Q4T_CHECK(OutputJson(original.request) == bytes);
  return true;
}

Q4T_TEST(prompt_snapshot_scope_cancellation_and_deadline_are_atomic) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto created = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(created));
  const auto reference = *Request(created.value.GetString("id")).Find("prompt");
  PromptSnapshot snapshot;
  Q4T_CHECK(Ok(registry.Resolve(reference, Access(), &snapshot)));
  const auto before = OutputJson(snapshot.request);
  Q4T_CHECK(registry.Resolve(reference, Access("client:other"), &snapshot)
                .http_status == 404);
  auto cancelled = Access();
  cancelled.cancelled = [] { return true; };
  Q4T_CHECK(!registry.Resolve(reference, cancelled, &snapshot).ok());
  auto expired = Access();
  expired.deadline = Clock::now() - 1ms;
  Q4T_CHECK(!registry.Resolve(reference, expired, &snapshot).ok());
  Q4T_CHECK(snapshot.scope == Access().scope &&
            OutputJson(snapshot.request) == before &&
            snapshot.reference.GetString("version") == "1");
  Q4T_CHECK(registry.Resolve(reference, Access(), nullptr).http_status == 500);
  return true;
}

Q4T_TEST(prompt_realtime_definition_keeps_session_fields_and_hidden_prefix) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  const auto definition = Parse(R"({"api":"realtime","variables":{
    "name":"string","task":"string"},"request":{
    "instructions":"Address {{name}}", "input":[{"role":"user",
    "content":"{{task}}"}], "output_modalities":["text"],
    "max_output_tokens":45,"parallel_tool_calls":false,
    "reasoning":{"effort":"low"},"truncation":"disabled",
    "tools":[{"type":"function","name":"lookup","parameters":{
      "type":"object","properties":{"key":{"type":"string"}}}}],
    "tool_choice":{"type":"function","name":"lookup"},
    "audio":{"input":{"noise_reduction":null,"transcription":null}},
    "tracing":null}})");
  auto created = registry.Create(definition, Config(), Access());
  Q4T_CHECK(Ok(created));
  auto reference = Parse("{\"id\":\"" + created.value.GetString("id") +
                         R"(","variables":{"name":"reader",
                             "task":"{{name}} stays literal"}})");
  PromptSnapshot snapshot;
  Q4T_CHECK(Ok(registry.Resolve(reference, Access(), &snapshot)));
  Q4T_CHECK(snapshot.api == PromptApi::kRealtime &&
            snapshot.request.GetString("type") == "realtime" &&
            snapshot.request.GetString("instructions") == "Address reader");
  Q4T_CHECK(snapshot.request.GetArray("input")
                ->array[0]
                .GetArray("content")
                ->array[0]
                .GetString("text") == "{{name}} stays literal");
  for (const auto* key :
       {"output_modalities", "max_output_tokens", "parallel_tool_calls",
        "reasoning", "truncation", "tools", "tool_choice", "audio", "tracing"})
    Q4T_CHECK(OutputJson(*snapshot.request.Find(key)) ==
              OutputJson(*definition.Find("request")->Find(key)));
  return true;
}

Q4T_TEST(prompt_realtime_management_persists_api_across_restart) {
  Fixture f;
  std::string id;
  {
    ObjectStore store(f.options);
    auto created = Api(store, "POST", "/v1/prompts", Parse(R"({
      "definition":{"api":"realtime","request":{
        "instructions":"Use the actual tool result","max_output_tokens":"inf"
      },"variables":{}}})"));
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
  }
  ObjectStore restored(f.options);
  auto version = Api(restored, "GET", "/v1/prompts/" + id + "/versions/1");
  Q4T_CHECK(Ok(version) &&
            version.value.Find("definition")->GetString("api") == "realtime");
  PromptRegistry registry(restored);
  PromptSnapshot snapshot;
  Q4T_CHECK(Ok(
      registry.Resolve(Parse("{\"id\":\"" + id + "\"}"), Access(), &snapshot)));
  Q4T_CHECK(snapshot.api == PromptApi::kRealtime &&
            snapshot.request.GetString("max_output_tokens") == "inf");
  return true;
}

Q4T_TEST(prompt_api_types_do_not_silently_reinterpret_templates) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto definition = Parse(R"({"api":"realtime","request":{
    "instructions":"template"},"variables":{}})");
  auto created = registry.Create(definition, Config(), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  auto request = Parse("{\"prompt\":{\"id\":\"" + id + "\"}}");
  Q4T_CHECK(registry.Expand(request, Config(), Access()).http_status == 400);
  auto responses = Definition();
  Set(&responses, "api", Parse("\"responses\""));
  auto response_prompt = registry.Create(responses, Config(), Access());
  Q4T_CHECK(Ok(response_prompt));
  Q4T_CHECK(Ok(registry.Expand(Request(response_prompt.value.GetString("id")),
                               Config(), Access())));
  for (const auto* api : {"null", "false", "7", "\"other\""}) {
    Set(&definition, "api", Parse(api));
    Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status ==
              400);
  }
  return true;
}

Q4T_TEST(prompt_realtime_rejects_authority_recursive_prompt_and_bad_shape) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  const auto base = Parse(R"({"api":"realtime","request":{},"variables":{}})");
  for (const auto* field : {"prompt", "store", "background", "conversation",
                            "client_id", "request_timeout_ms", "id"}) {
    auto definition = base;
    SetRequest(&definition, field, Parse("null"));
    Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status ==
              400);
  }
  for (const auto* request : {R"({"type":"transcription"})",
                              R"({"audio":{"input":{"unknown":true}}})",
                              R"({"output_modalities":["video"]})"}) {
    auto definition = base;
    Set(&definition, "request", Parse(request));
    Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status ==
              400);
  }
  return true;
}

Q4T_TEST(prompt_realtime_credentials_cannot_be_persisted_in_tools_or_prefix) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  const auto base = Parse(R"({"api":"realtime","request":{"tools":[{
    "type":"mcp","server_label":"docs","server_url":"https://example.test/mcp"
  }]},"variables":{}})");
  Q4T_CHECK(Ok(registry.Create(base, Config(), Access())));
  for (const auto* field : {"authorization", "headers"}) {
    auto definition = base;
    auto tools = *definition.Find("request")->Find("tools");
    Set(&tools.array[0], field,
        Parse(std::string(field) == "headers"
                  ? R"({"Authorization":"fixture-credential"})"
                  : R"("fixture-credential")"));
    SetRequest(&definition, "tools", tools);
    Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status ==
              400);
  }
  auto definition = base;
  SetRequest(&definition, "input", Parse(R"([{
    "type":"tool_search_output","tools":[{"type":"mcp",
    "server_label":"other","server_url":"https://example.test/mcp",
    "authorization":"fixture-credential"}]}])"));
  Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status == 400);
  return true;
}

namespace {
Json ShellCredentialFixture() {
  return Parse(R"([{"type":"shell","environment":{"type":"container_auto",
    "network_policy":{"type":"allowlist","allowed_domains":["release.test"],
    "domain_secrets":[{"domain":"release.test","name":"RELEASE_TOKEN",
                       "value":"fixture-private-shell-value"}]}}}])");
}
bool SanitizedShell(const Json& value) {
  const auto text = OutputJson(value);
  return text.find("release.test") != text.npos &&
         text.find("fixture-private-shell-value") == text.npos &&
         text.find("RELEASE_TOKEN") == text.npos;
}
}  // namespace

Q4T_TEST(prompt_shell_credentials_are_rejected_before_version_storage) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto base = Parse(R"({"request":{},"variables":{}})");
  auto stored = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(stored));
  const auto id = stored.value.GetString("id");
  for (const auto* api : {"responses", "realtime"}) {
    for (const auto* source :
         {"tools", "additional_tools", "tool_search_output"}) {
      auto definition = base;
      Set(&definition, "api", responses_detail::String(api));
      if (std::string_view(source) == "tools") {
        SetRequest(&definition, "tools", ShellCredentialFixture());
      } else {
        auto item = std::string_view(source) == "additional_tools"
                        ? Parse(R"({"role":"developer"})")
                        : Parse(R"({"call_id":"search","execution":"client"})");
        Set(&item, "type", responses_detail::String(source));
        Set(&item, "tools", ShellCredentialFixture());
        SetRequest(&definition, "input", responses_detail::Array({item}));
      }
      const auto first = registry.Create(definition, Config(), Access());
      const auto next = registry.Append(id, 1, definition, Config(), Access());
      for (const auto* result : {&first, &next}) {
        Q4T_CHECK(result->http_status == 400 &&
                  result->code == "invalid_prompt" &&
                  result->value.GetString("param") == "definition.request" &&
                  result->message.find("fixture-private") == std::string::npos);
      }
    }
  }
  auto visible = registry.Retrieve(id, "", Access());
  Q4T_CHECK(Ok(visible) && visible.value.GetInt("revision") == 1 &&
            visible.value.GetArray("versions")->array.size() == 1);
  return true;
}

Q4T_TEST(prompt_legacy_shell_secrets_are_private_across_read_restart_and_cas) {
  Fixture f;
  ObjectRequest row;
  row.kind = ObjectKind::kPrompt;
  row.scope = Access().scope;
  row.id = "prompt_shell_legacy";
  {
    ObjectStore store(f.options);
    auto old = Parse(R"({"api":"realtime","request":{},"variables":{}})");
    SetRequest(&old, "tools", ShellCredentialFixture());
    auto item = Parse(R"({"type":"additional_tools","role":"developer"})");
    Set(&item, "tools", ShellCredentialFixture());
    SetRequest(&old, "input", responses_detail::Array({item}));
    auto version = Parse(R"({"version":"1","created_at":1})");
    Set(&version, "definition", old);
    row.data = Parse(R"({"format":1,"default_version":"1"})");
    Set(&row.data, "versions", responses_detail::Array({version}));
    row.operation = ObjectOperation::kPut;
    Q4T_CHECK(Ok(store.Execute(row, Access().deadline)));
  }
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto before = registry.Retrieve(row.id, "1", Access());
  Q4T_CHECK(Ok(before) && SanitizedShell(before.value));
  Q4T_CHECK(
      registry.Retrieve(row.id, "1", Access("client:other")).http_status ==
      404);
  PromptSnapshot snapshot;
  Q4T_CHECK(Ok(registry.Resolve(
      responses_detail::Object({{"id", responses_detail::String(row.id)}}),
      Access(), &snapshot)));
  Q4T_CHECK(SanitizedShell(snapshot.request));
  Q4T_CHECK(!snapshot.request.GetArray("input")->array.front().Has("content"));
  row.operation = ObjectOperation::kGet;
  auto raw = store.Execute(row, Access().deadline);
  Q4T_CHECK(Ok(raw) && raw.value.GetInt("revision") == 1 &&
            !SanitizedShell(raw.value));
  Q4T_CHECK(registry.Append(row.id, 2, Definition(), Config(), Access())
                .http_status == 409);
  Q4T_CHECK(Ok(registry.Append(row.id, 1, Definition(), Config(), Access())));
  raw = store.Execute(row, Access().deadline);
  Q4T_CHECK(Ok(raw) && raw.value.GetInt("revision") == 2 &&
            SanitizedShell(raw.value));
  return true;
}

Q4T_TEST(shell_credentials_leave_only_typed_public_fields_on_json_and_events) {
  auto tools = ShellCredentialFixture();
  auto ordinary = Parse(R"({"type":"function","name":"document","parameters":{
      "type":"object","properties":{"domain_secrets":{"description":"schema sentinel"}}}})");
  tools.array.push_back(ordinary);
  auto item = Parse(R"({"type":"tool_search_output","call_id":"found"})");
  Set(&item, "tools", tools);
  auto response = Parse(
      R"({"object":"response","metadata":{"domain_secrets":"client text"}})");
  Set(&response, "tools", tools);
  Set(&response, "output", responses_detail::Array({item}));
  for (auto public_value :
       {ResponsesPublicValue(response), ResponsesWireValue(response)}) {
    Q4T_CHECK(SanitizedShell(public_value));
    Q4T_CHECK(public_value.Find("metadata")->GetString("domain_secrets") ==
              "client text");
    Q4T_CHECK(OutputJson(public_value.GetArray("tools")->array.at(1)) ==
              OutputJson(ordinary));
  }
  for (auto view : {StoredItemView::kConversation, StoredItemView::kInputList,
                    StoredItemView::kAgentSession})
    Q4T_CHECK(SanitizedShell(ProjectStoredItem(item, {}, view)));
  auto event = Parse(R"({"type":"response.completed"})");
  Set(&event, "response", response);
  Q4T_CHECK(SanitizedShell(ResponsesWireValue(event)));
  event = Parse(R"({"type":"response.output_item.done"})");
  Set(&event, "item", item);
  Q4T_CHECK(SanitizedShell(ResponsesWireValue(event)));
  auto empty = Parse(R"({"object":"response","tools":[{"type":"shell",
    "environment":{"network_policy":{"type":"allowlist","domain_secrets":[]}}}]})");
  Q4T_CHECK(OutputJson(ResponsesPublicValue(empty)) == OutputJson(empty));
  auto message = Parse(R"({"type":"message","content":"domain_secrets"})");
  Q4T_CHECK(OutputJson(ResponsesPublicValue(message)) == OutputJson(message));
  return true;
}

Q4T_TEST(shell_discovery_state_strips_new_and_legacy_referenced_credentials) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesState state(store);
  auto item = Parse(
      R"({"type":"additional_tools","role":"developer","id":"item_shell_discovery"})");
  Set(&item, "tools", ShellCredentialFixture());
  auto resolved = state.ResolveItems(responses_detail::Array({item}), Access());
  Q4T_CHECK(Ok(resolved) && SanitizedShell(resolved.value));
  ObjectRequest row;
  row.operation = ObjectOperation::kPut;
  row.kind = ObjectKind::kConversationItem;
  row.scope = Access().scope;
  row.id = item.GetString("id");
  row.data = responses_detail::Object({{"item", item}});
  Q4T_CHECK(Ok(store.Execute(row, Access().deadline)));
  auto reference =
      Parse(R"([{"type":"item_reference","id":"item_shell_discovery"}])");
  auto original = state.ResolveItems(reference, Access());
  Q4T_CHECK(Ok(original) && SanitizedShell(original.value));
  Q4T_CHECK(state.ResolveItems(reference, Access("client:other")).http_status ==
            404);
  ConversationState conversations(store);
  auto created = conversations.Create(
      responses_detail::Object(), responses_detail::Array({item}), Access());
  Q4T_CHECK(Ok(created));
  ObjectRequest saved;
  saved.kind = ObjectKind::kConversation;
  saved.id = created.value.GetString("id");
  saved.scope = Access().scope;
  auto history = store.Execute(saved, Access().deadline);
  Q4T_CHECK(Ok(history) && SanitizedShell(history.value));
  saved.kind = ObjectKind::kConversationItem;
  saved.id = row.id;
  auto entry = store.Execute(saved, Access().deadline);
  Q4T_CHECK(Ok(entry) && SanitizedShell(entry.value));
  Q4T_CHECK(Ok(CompareStoredItem(item, original.value.array.at(0))));
  Set(&original.value.array.at(0), "role", responses_detail::String("user"));
  Q4T_CHECK(CompareStoredItem(item, original.value.array.at(0)).http_status ==
            409);
  return true;
}

namespace {
Json InterpreterTools() {
  return Parse(R"([{"type":"code_interpreter","container":{"type":"auto",
    "network_policy":{"type":"allowlist","allowed_domains":["receipt.test"],
    "domain_secrets":[{"name":"RECEIPT_KEY","domain":"receipt.test",
                       "value":"test-only-private-interpreter-marker"}]}}}])");
}
bool PrivateInterpreter(const Json& item) {
  const auto text = OutputJson(item);
  return text.find("receipt.test") != text.npos &&
         text.find("test-only-private-interpreter-marker") == text.npos &&
         text.find("RECEIPT_KEY") == text.npos;
}
}  // namespace

Q4T_TEST(interpreter_public_tools_and_discovery_preserve_client_fields) {
  auto tools = InterpreterTools();
  const auto ordinary = Parse(R"({"type":"function","name":"receipt",
    "parameters":{"type":"object","properties":{"domain_secrets":{"type":"string"}}}})");
  tools.array.push_back(ordinary);
  auto item = Parse(R"({"type":"additional_tools","role":"developer"})");
  Set(&item, "tools", tools);
  auto response = Parse(
      R"({"object":"response","metadata":{"domain_secrets":"ordinary text"}})");
  Set(&response, "tools", tools);
  Set(&response, "output", responses_detail::Array({item}));
  for (const auto& value :
       {ResponsesPublicValue(response), ResponsesWireValue(response)}) {
    Q4T_CHECK(PrivateInterpreter(value));
    Q4T_CHECK(value.Find("metadata")->GetString("domain_secrets") ==
              "ordinary text");
    Q4T_CHECK(OutputJson(value.GetArray("tools")->array.back()) ==
              OutputJson(ordinary));
  }
  for (auto view : {StoredItemView::kConversation, StoredItemView::kInputList,
                    StoredItemView::kAgentSession})
    Q4T_CHECK(PrivateInterpreter(ProjectStoredItem(item, {}, view)));
  return true;
}

Q4T_TEST(
    interpreter_reusable_prompt_rejects_live_credentials_and_keeps_version) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  auto base = Parse(R"({"request":{},"variables":{}})");
  auto created = registry.Create(Definition(), Config(), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  for (const auto* source :
       {"tools", "additional_tools", "tool_search_output"}) {
    auto definition = base;
    if (std::string_view(source) == "tools") {
      SetRequest(&definition, "tools", InterpreterTools());
    } else {
      auto item =
          std::string_view(source) == "additional_tools"
              ? Parse(R"({"type":"additional_tools","role":"developer"})")
              : Parse(
                    R"({"type":"tool_search_output","call_id":"search","execution":"client"})");
      Set(&item, "tools", InterpreterTools());
      SetRequest(&definition, "input", responses_detail::Array({item}));
    }
    auto saved = registry.Create(definition, Config(), Access());
    auto next = registry.Append(id, 1, definition, Config(), Access());
    Q4T_CHECK(saved.code == "invalid_prompt" && next.code == "invalid_prompt");
  }
  auto visible = registry.Retrieve(id, "", Access());
  return Ok(visible) && visible.value.GetInt("revision") == 1;
}

Q4T_TEST(interpreter_live_resource_does_not_publish_domain_credentials) {
  auto session = Parse(
      R"({"delegation":{"type":"responses","responses":{"model":"cpu"}}})");
  auto& settings = responses_detail::Field(
      responses_detail::Field(session, "delegation"), "responses");
  Set(&settings, "tools", InterpreterTools());
  Q4T_CHECK(RedactLiveResponseCredentials(&session));
  Q4T_CHECK(PrivateInterpreter(session));
  return !RedactLiveResponseCredentials(&session);
}

Q4T_TEST(interpreter_live_fork_strips_pending_and_legacy_discovery) {
  LiveResponsesDelegate active({}, {}, {});
  auto item = Parse(R"({"type":"additional_tools","role":"developer"})");
  Set(&item, "tools", InterpreterTools());
  Q4T_CHECK(active.Add(item).ok());
  bool rebind = false;
  auto saved = active.ForkHistory(&rebind);
  Q4T_CHECK(rebind && PrivateInterpreter(saved));
  // Imports from an older recorder cannot grant a new fork authorization.
  Set(&saved, "added", responses_detail::Array({item}));
  Set(&saved, "history", responses_detail::Array({item}));
  auto turn = Parse(R"({"completed":false,"results":[],"output":[]})");
  Set(&turn, "results", responses_detail::Array({item}));
  Set(&saved, "turn", turn);
  LiveResponsesDelegate fork({}, {}, {});
  Q4T_CHECK(fork.Restore(saved).ok());
  return PrivateInterpreter(fork.ForkHistory());
}

Q4T_TEST(interpreter_queue_retains_private_grant_without_public_plaintext) {
  Fixture f;
  ObjectStore store(f.options);
  ResponsesExecution run(store);
  auto request = Parse(R"({"input":"Read the project receipt","store":true})");
  Set(&request, "tools", InterpreterTools());
  Q4T_CHECK(Ok(run.Prepare(request, Config(), Access(), 42)));
  Json frozen;
  Q4T_CHECK(Ok(run.FreezeInputs(&frozen)));
  Q4T_CHECK(PrivateInterpreter(frozen) &&
            !frozen.GetString("shell_authority").empty());
  ResponsesExecution restored(store);
  Q4T_CHECK(Ok(restored.RestoreInputs(frozen, Config(), Access(), 43)));
  Json next;
  Q4T_CHECK(Ok(restored.FreezeInputs(&next)));
  Q4T_CHECK(PrivateInterpreter(next) &&
            next.GetString("shell_authority") ==
                frozen.GetString("shell_authority"));
  ResponsesExecution foreign(store);
  return !foreign.RestoreInputs(frozen, Config(), Access("client:other"), 43)
              .ok();
}

Q4T_TEST(interpreter_legacy_queue_and_event_recovery_never_reissue_raw_grants) {
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto base =
      Parse(R"({"input":"Read release receipt","store":true,"stream":true})");
  ResponsesExecution run(store);
  Q4T_CHECK(Ok(run.Prepare(base, Config(), Access(), 42)));
  Json frozen;
  Q4T_CHECK(Ok(run.FreezeInputs(&frozen)));
  Set(&responses_detail::Field(frozen, "request"), "tools", InterpreterTools());
  Set(&responses_detail::Field(frozen, "options"), "tools", InterpreterTools());
  ResponsesExecution restored(store);
  Q4T_CHECK(Ok(restored.RestoreInputs(frozen, Config(), Access(), 43)));
  Json next;
  Q4T_CHECK(Ok(restored.FreezeInputs(&next)) && PrivateInterpreter(next) &&
            !next.Has("shell_authority"));
  std::string wire;
  Q4T_CHECK(Ok(restored.Begin(&wire)));
  ObjectRequest row;
  row.scope = Access().scope;
  row.id = restored.Id();
  row.kind = ObjectKind::kResponse;
  auto read = store.Execute(row, Access().deadline);
  Q4T_CHECK(Ok(read));
  row.operation = ObjectOperation::kPut;
  row.expected_revision = read.value.GetInt("revision");
  row.data = *read.value.Find("data");
  auto& response = responses_detail::Field(row.data, "response");
  Set(&response, "tools", InterpreterTools());
  auto discovery = Parse(
      R"({"type":"tool_search_output","call_id":"lookup","execution":"client"})");
  Set(&discovery, "tools", InterpreterTools());
  Set(&row.data, "events",
      responses_detail::Array(
          {responses_detail::Object(
               {{"type", responses_detail::String("response.created")},
                {"response", response}}),
           responses_detail::Object(
               {{"type", responses_detail::String("response.output_item.done")},
                {"item", discovery}})}));
  Q4T_CHECK(Ok(store.Execute(row, Access().deadline)));
  ResponsesState state(store);
  ResponseStatePlan plan;
  auto load = state.LoadPlan(row.id, Access(), &plan);
  auto raw = state.ReadRecord(row.id, Access());
  Q4T_CHECK(Ok(raw) && Ok(load) && PrivateInterpreter(raw.value) &&
            PrivateInterpreter(load.value));
  return plan.shell_authority.empty() &&
         raw.value.GetArray("events")->array.size() == 2;
}

Q4T_TEST(prompt_realtime_token_limit_does_not_accept_fraction_or_overflow) {
  Fixture f;
  ObjectStore store(f.options);
  PromptRegistry registry(store);
  for (const auto* value : {"0", "1.5", "4097", "null", "true"}) {
    auto definition =
        Parse(R"({"api":"realtime","variables":{},"request":{}})");
    SetRequest(&definition, "max_output_tokens", Parse(value));
    Q4T_CHECK(registry.Create(definition, Config(), Access()).http_status ==
              400);
  }
  return true;
}

Q4T_TEST(agent_session_subagent_owned_history_survives_another_turn) {
  // The parent check scans the complete JSON, including random hexadecimal IDs.
  const auto private_reply =
      Parse(R"({"role":"assistant","content":"q4t-private-reader-reply-452"})");
  const auto private_answer = private_reply.GetString("content");
  Fixture fixture;
  auto config = Config();
  config.structured = true;
  const auto request = Parse(R"({"agent":{"model":"cpu","multi_agent":{"enabled":true,"max_concurrent_subagents":1}},
      "environment":{"type":"none"},"prompt_cache_options":{"ttl":"12h"},"input":"Delegate the lookup."})");
  const auto now = std::time(nullptr);
  std::string wire;
  const auto begin = [&](ResponsesExecution& run) {
    run.BindBackgroundControl(std::make_shared<RequestControl>(run.Id(), "", Clock::now() + 5s));
    return Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire));
  };
  const auto end = [&](ResponsesExecution& run) {
    ResponseDelta text;
    text.kind = ResponseDelta::Kind::kContent;
    text.text = "Done.";
    ResponsesGenerationPlan next;
    return Ok(run.ContinueFileSearch(12, config, {}, &next)) && run.Append(text, {}, &wire) &&
           Ok(run.Finish(false, 0, {27, 0, 16, 0}, now + 2, &wire));
  };
  std::function<bool()> inspect_claim;
  const auto dispatch = [&](ResponsesExecution& run, bool followup) {
    ResponseDelta call;
    call.kind = ResponseDelta::Kind::kTool;
    call.call = followup ? ResponseToolCall{0, "second", "multi_agent_followup_task",
                                          R"({"target":"root/reader","task":"recall"})"}
                         : ResponseToolCall{0, "first", "multi_agent_spawn_agent",
                                          R"({"name":"reader","task":"lookup"})"};
    if (!run.Append(call, {}, &wire)) return false;
    call.call = {1, followup ? "wait2" : "wait1", "multi_agent_wait_agent",
                 R"({"target":"root/reader"})"};
    if (!run.Append(call, {}, &wire)) return false;
    int invoked = 0;
    auto step = [&](const ResponsesAgentTree::Turn& turn, bool, Json* assistant, bool* done) {
      if (turn.name != "root/reader" || turn.messages.array.front().GetString("content") != "lookup" ||
          (followup && (turn.messages.array.size() != 3 ||
                       turn.messages.array[1].GetString("content") != private_answer ||
                       turn.messages.array[2].GetString("content") != "recall")))
        throw std::runtime_error("Child did not recover its own transcript");
      Json child_request = Parse("{}");
      const auto* cache = run.ConfigureAgentModelStep(turn, true, &child_request);
      ChatRequestPlan child_plan;
      ChatPlanError child_error;
      if (!PlanChatRequest(child_request, config, &child_plan, &child_error) ||
          child_request.Has("prompt_cache_options") || !cache ||
          cache->api != PromptCacheApi::kResponses || !cache->requested ||
          cache->ttl_seconds != 43200 ||
          child_request.GetArray("tools")->array.size() != 2 ||
          child_request.GetArray("messages")->array.front().GetString("role") != "system" ||
          child_request.GetArray("messages")->array.front().GetString("content").find(turn.name) == std::string::npos)
        throw std::runtime_error("Incorrect delegated identity or impossible operation advertised");
      if (inspect_claim && !inspect_claim()) throw std::runtime_error("Incorrect live child claim boundary");
      ++invoked;
      *assistant = private_reply;
      *done = true;
      return ObjectReply{};
    };
    return Ok(run.RunAgents(2, step, {})) && invoked == 1;
  };
  std::string id, parent;
  AgentEventCursor from_create, late;
  Json early_events = Parse("[]");
  const auto drain = [&](ObjectStore& store, AgentEventCursor& cursor, Json* out, bool terminal) {
    for (size_t i = 0; i < 16; ++i) {
      bool settled = false;
      Json batch;
      if (!Ok(ReplayAgentSessionEvents(store, id, Access(), &cursor, &batch, &settled))) return false;
      out->array.insert(out->array.end(), batch.array.begin(), batch.array.end());
      if (settled || batch.array.empty()) return settled == terminal;
    }
    return false;
  };
  {
    ObjectStore objects(fixture.options);
    ResponsesExecution first(objects);
    auto created = PrepareAgentSessionExecution(objects, request, config, Access(), now, first);
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    parent = created.value.Find("agent")->GetString("id");
    inspect_claim = [&] {
      if (!drain(objects, from_create, &early_events, false) ||
          !Ok(OpenAgentEventSubscription(objects, id, Access(), &late))) return false;
      Json now = Parse("[]");
      return drain(objects, late, &now, false) && now.array.empty() &&
             std::count_if(early_events.array.begin(), early_events.array.end(), [](const Json& e) {
               return e.GetString("type") == "agent.session.turn.in_progress" &&
                      e.Find("turn")->Find("subagent_id")->IsString();
             }) == 1;
    };
    Q4T_CHECK(begin(first) && dispatch(first, false) && end(first));
    auto old = ResponsesState(objects).ReadRecord(first.Id(), Access());
    Q4T_CHECK(Ok(old) && old.value.Has("agent_claim_cache_ttls"));
    auto& ttls = *old.value.Find("agent_claim_cache_ttls");
    const auto* claims = old.value.Find("agent_claim_times");
    Q4T_CHECK(agent_detail::ValidSubagentCacheTtls(ttls, claims));
    auto changed = ttls;
    changed.object.front().second = Parse(R"("24h")");
    Q4T_CHECK(!agent_detail::ValidSubagentCacheTtls(changed, claims));
    changed.object.front().first = "unclaimed";
    changed.object.front().second = ttls.object.front().second;
    Q4T_CHECK(!agent_detail::ValidSubagentCacheTtls(changed, claims));
    std::erase_if(old.value.object, [](const auto& field) {
      return field.first == "agent_claim_cache_ttls";
    });
    agent_detail::SubagentStepEvents legacy;
    Q4T_CHECK(Ok(agent_detail::IndexSubagentEvents(created.value, old.value, &legacy)) &&
              legacy.claims.size() == 1);
    const auto& claimed = legacy.claims.begin()->second.front();
    const auto* original = claimed.Find("turn")->Find("prompt_cache_options");
    Q4T_CHECK(original && original->IsNull());

    inspect_claim = {};
  }
  const auto base = "/v1/agents/sessions/" + id + "/subagents";
  // Reopen the journal for every reader and for the following inference.
  ObjectStore reopened(fixture.options);
  const auto read = [&](const std::string& path, std::string scope = "client:prompt-a",
                        ItemViewOptions options = {}) {
    return agent_detail::ReadSessionSubagents(reopened, ParseAgentSessionRoute(path), options, Access(scope));
  };
  auto list = read(base);
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.size() == 1);
  const auto child = list.value.GetString("first_id");
  const auto resource = base + "/" + child;
  auto item = read(resource);
  Q4T_CHECK(Ok(item) && item.value.GetString("status") == "active" &&
            item.value.Find("closed_at")->IsNull() &&
            item.value.GetString("parent_agent_id") == parent);
  ChatPlanError error;
  Q4T_CHECK(ValidateAgentSession(item.value, AgentSessionShape::kSubagent, &error));
  auto turns = read(resource+"/turns");
  Q4T_CHECK(Ok(turns) && turns.value.GetArray("data")->array.size() == 1);
  const auto turn = turns.value.GetString("first_id");
  auto detail = read(resource+"/turns/"+turn);
  Q4T_CHECK(Ok(detail) && detail.value.GetString("status") == "completed" &&
            detail.value.Find("prompt_cache_options") &&
            detail.value.Find("prompt_cache_options")->GetString("ttl") == "12h" &&
            detail.value.GetInt("started_at") >= now &&
            detail.value.GetInt("completed_at") >= detail.value.GetInt("started_at") &&
            ValidateAgentSession(detail.value, AgentSessionShape::kTurn, &error));
  Q4T_CHECK(drain(reopened, from_create, &early_events, true));
  for (const auto& event : early_events.array) {
    const auto* row = event.Find("turn");
    if (!row || row->GetString("id") != turn) continue;
    const auto* selection = row->Find("prompt_cache_options");
    Q4T_CHECK(selection && (row->GetString("status") == "queued"
                                ? selection->IsNull()
                                : selection->GetString("ttl") == "12h"));
  }
  Json late_events = Parse("[]");
  Q4T_CHECK(drain(reopened, late, &late_events, true));
  const auto verify_stream = [&](const Json& events, bool subscribed_late) {
    std::vector<std::string> edges;
    std::set<std::string> ids;
    std::string child_text;
    for (const auto& e : events.array) {
      if (!ids.insert(e.GetString("event_id")).second) return false;
      if (e.GetString("type") == "agent.session.subagent.created" &&
          e.Find("subagent")->GetString("id") == child) edges.emplace_back("created_child");
      if (e.GetString("turn_id") != turn) continue;
      const auto kind = e.GetString("type").substr(std::string("agent.session.turn.").size());
      if (kind == "created" || kind == "in_progress" || kind == "completed") edges.push_back(kind);
      if (e.Has("output_index") && e.GetInt("output_index", -1) != 0) return false;
      if (kind == "output_text.delta") child_text += e.GetString("delta");
      if (kind == "completed" && OutputJson(*e.Find("turn")) != OutputJson(detail.value)) return false;
    }
    return child_text == private_answer &&
        edges == (subscribed_late ? std::vector<std::string>{"completed"}
                                  : std::vector<std::string>{"created_child", "created", "in_progress", "completed"});
  };
  Q4T_CHECK(verify_stream(early_events, false) && verify_stream(late_events, true));
  auto items = read(resource+"/turns/"+turn+"/items");
  Q4T_CHECK(Ok(items) && items.value.GetArray("data")->array.size() == 2 &&
            read(resource+"/items").value.GetString("first_id") == items.value.GetString("first_id"));
  Q4T_CHECK(read(base, "client:other").http_status == 404 &&
            read(resource+"/items","client:other").http_status == 404 &&
            read(resource+"/turns/turn_unknown").http_status == 404);
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(reopened, id, "", Access(), &view, true)));
  bool saw_call = false;
  for (const auto& row : view.items.array) {
    Q4T_CHECK(row.GetString("type") != "multi_agent_call" &&
              OutputJson(row).find(private_answer) == std::string::npos);
    if (row.GetString("type") == "create_subagent_call") {
      saw_call = true;
      Q4T_CHECK(row.GetString("agent_id") == item.value.GetString("parent_agent_id"));
    }
  }
  Q4T_CHECK(saw_call);
  ResponsesExecution next(reopened);
  const auto event = Parse(R"({"events":[{"type":"agent.session.input.message","input":[{"role":"user","content":[{"type":"input_text","text":"Ask the same reader."}]}]}]})");
  bool replay = false;
  Q4T_CHECK(Ok(PrepareAgentSessionEvents(reopened, id, event, "follow-child", config,
                                         Access(), next, &replay)) && !replay);
  Q4T_CHECK(begin(next) && dispatch(next, true) && end(next));
  ItemViewOptions page;
  page.descending = false;
  page.limit = 1;
  turns = read(resource+"/turns", "client:prompt-a", page);
  Q4T_CHECK(Ok(turns) && turns.value.GetBool("has_more") && turns.value.GetString("first_id") == turn);
  page.after = turn;
  turns = read(resource+"/turns", "client:prompt-a", page);
  Q4T_CHECK(Ok(turns) && !turns.value.GetBool("has_more") && turns.value.GetString("first_id") != turn);
  const auto second = turns.value.GetString("first_id");
  page.descending = true;
  page.after.clear();
  turns = read(resource + "/turns", "client:prompt-a", page);
  Q4T_CHECK(Ok(turns) && turns.value.GetBool("has_more") &&
            turns.value.GetString("first_id") == second);
  page.after = second;
  turns = read(resource + "/turns", "client:prompt-a", page);
  Q4T_CHECK(Ok(turns) && !turns.value.GetBool("has_more") &&
            turns.value.GetString("first_id") == turn);
  const auto original = read(resource + "/turns/" + turn);
  Q4T_CHECK(Ok(original) && OutputJson(original.value) == OutputJson(detail.value));
  page.after = "msg_not_owned";
  Q4T_CHECK(read(resource + "/items", "client:prompt-a", page).http_status == 400);
  page.after = items.value.GetString("last_id");
  Q4T_CHECK(read(resource + "/turns/" + second + "/items", "client:prompt-a", page).http_status == 400);
  for (const bool close : {true, false}) {
    AgentEventCursor live;
    Q4T_CHECK(Ok(OpenAgentEventSubscription(reopened, id, Access(), &live)));
    ResponsesExecution action(reopened);
    const std::string operation = close ? "close_subagent" : "resume_subagent";
    Q4T_CHECK(Ok(PrepareAgentSessionEvents(reopened, id, event, operation, config,
                                           Access(), action, &replay)) && !replay);
    const auto& tools = action.Generation().generation_request.GetArray("tools")->array;
    Q4T_CHECK(std::any_of(tools.begin(), tools.end(), [&](const Json& t) {
      return t.Find("function")->GetString("name") == "multi_agent_" + operation;
    }));
    Q4T_CHECK(begin(action));
    ResponseDelta delta;
    delta.kind = ResponseDelta::Kind::kTool;
    delta.call = {0, "call_" + operation, "multi_agent_" + operation, R"({"target":"root/reader"})"};
    Q4T_CHECK(action.Append(delta, {}, &wire));
    const auto unexpected = [](const ResponsesAgentTree::Turn&, bool, Json*, bool*) -> ObjectReply {
      throw std::runtime_error("Closing or reopening scheduled unsolicited child generation");
    };
    Q4T_CHECK(Ok(action.RunAgents(1, unexpected, {})) && end(action));
    auto current = read(resource);
    Q4T_CHECK(Ok(current) && current.value.GetInt("opened_at") == item.value.GetInt("opened_at") &&
              current.value.GetString("status") == (close ? "closed" : "active") &&
              current.value.Find("closed_at")->IsNull() != close);
    Q4T_CHECK(Ok(read(resource + "/turns/" + turn + "/items")) &&
              read(resource, "client:other").http_status == 404);
    Json flow = Parse("[]");
    Q4T_CHECK(drain(reopened, live, &flow, true));
    size_t transitions = 0, calls = 0;
    for (const auto& e : flow.array) {
      if (const auto* sub = e.Find("subagent")) {
        Q4T_CHECK(e.GetString("type") == (close ? "agent.session.subagent.closed" : "agent.session.subagent.active"));
        Q4T_CHECK(OutputJson(*sub) == OutputJson(current.value));
        ++transitions;
      }
      const auto* op = e.Find("item");
      if (!op || e.GetString("type") != "agent.session.turn.item.done" ||
          op->GetString("type") != operation + "_call") continue;
      Q4T_CHECK(op->GetString("recipient_agent_id") == child && op->GetString("sender_agent_id") == parent);
      ++calls;
    }
    Q4T_CHECK(transitions == 1 && calls == 1);
  }
  const auto off = Parse(R"({"agent":{"multi_agent":{"enabled":false}}})");
  // multi_agent belongs to Agent creation. The SDK session update contract
  // accepts model, reasoning, service tier and tools.
  Q4T_CHECK(UpdateAgentSession(reopened, id, off, config, Access()).http_status == 400);
  ResponsesExecution plain(reopened);
  auto single = Parse(R"({"agent":{"model":"cpu"},"environment":{"type":"none"},"input":"hello"})");
  Q4T_CHECK(Ok(PrepareAgentSessionExecution(reopened, single, config, Access(), now, plain)));
  const auto* controls = plain.Generation().generation_request.GetArray("tools");
  Q4T_CHECK(!controls || controls->array.empty());
  Q4T_CHECK(Ok(read(resource + "/turns/" + turn)));
  return true;
}

Q4T_TEST(assistant_registry_preserves_identity_settings_and_owner_after_reopen) {
  Fixture fixture;
  const std::string root = "/v1/assistants";
  std::string id;
  {
    ObjectStore objects(fixture.options);
    auto result = HandleAssistantRegistry(objects, "POST", root,
        R"({"model":"cpu","name":"records","reasoning_effort":"low",
            "tools":[{"type":"function","function":{"name":"records"}}]})",
        Config(), Access(), false);
    Q4T_CHECK(Ok(result) && result.http_status == 200);
    id = result.value.GetString("id");
    Q4T_CHECK(id.starts_with("asst_") && !result.value.Has("reasoning_effort"));
  }
  ObjectStore objects(fixture.options);
  auto call = [&](std::string method, std::string path, std::string body = "",
                  StateAccess access = Access()) {
    return HandleAssistantRegistry(objects, method, path, body, Config(), access, false);
  };
  auto path = root + "/" + id;
  auto saved = call("GET", path);
  Q4T_CHECK(Ok(saved) && saved.value.GetString("name") == "records");
  auto updated = call("POST", path, R"({"description":"published","temperature":0})");
  Q4T_CHECK(Ok(updated) && updated.value.GetString("id") == id &&
            updated.value.GetString("name") == "records");
  ObjectRequest read;
  read.kind = ObjectKind::kAssistant;
  read.scope = Access().scope;
  read.id = id;
  auto raw = objects.Execute(read, Access().deadline);
  Q4T_CHECK(Ok(raw) && raw.value.Find("data")->GetString("reasoning_effort") == "low");
  Q4T_CHECK(call("GET", path, "", Access("client:other")).http_status == 404);
  Q4T_CHECK(call("POST", root, R"({"model":"missing"})").http_status == 404);
  Q4T_CHECK(call("POST", path, R"({"temperature":2.1})").http_status == 400);
  Q4T_CHECK(call("POST", path, R"({"top_p":-0.1})").http_status == 400);
  Q4T_CHECK(call("POST", path, R"({"created_at":3})").http_status == 400);
  Q4T_CHECK(call("GET", root+"?limit=1.5").http_status == 400);
  Q4T_CHECK(call("GET", root+"?limit=0").http_status == 400);
  Q4T_CHECK(call("GET", path+"?order=asc").http_status == 400);
  Q4T_CHECK(Ok(call("POST",root,R"({"model":"cpu"})")));
  auto first = call("GET", root+"?order=asc&limit=1");
  Q4T_CHECK(Ok(first) && first.value.GetBool("has_more"));
  auto last = call("GET", root+"?order=asc&after="+first.value.GetString("last_id"));
  Q4T_CHECK(Ok(last) && !last.value.GetBool("has_more"));
  auto before = call("GET", root+"?order=asc&before="+last.value.GetString("first_id"));
  Q4T_CHECK(Ok(before) && before.value.GetString("last_id")==first.value.GetString("last_id"));
  Q4T_CHECK(call("DELETE",path).value.GetBool("deleted") && call("GET",path).http_status==404);
  return true;
}

Q4T_TEST(assistant_inline_vector_store_commits_with_owner_or_leaves_neither) {
  Fixture fixture;
  fixture.options.max_client_objects = 1;
  const std::string input = R"({"model":"cpu","tools":[{"type":"file_search"}],
      "tool_resources":{"file_search":{"vector_stores":[{"file_ids":[]}]}}})";
  const auto create = [&](ObjectStore& objects) {
    return HandleAssistantRegistry(objects, "POST", "/v1/assistants", input,
                                   Config(), Access(), false);
  };
  const auto list = [&](ObjectStore& objects, ObjectKind kind) {
    ObjectRequest page;
    page.scope = Access().scope;
    page.kind = kind;
    page.operation = ObjectOperation::kList;
    return objects.Execute(page, Access().deadline);
  };
  {
    ObjectStore objects(fixture.options);
    Q4T_CHECK(!create(objects).ok());
    for (auto kind : {ObjectKind::kAssistant, ObjectKind::kVectorStore}) {
      auto page = list(objects, kind);
      Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.empty());
    }
  }
  fixture.options.max_client_objects = 2;
  ObjectStore objects(fixture.options);
  auto assistant = create(objects);
  Q4T_CHECK(Ok(assistant));
  const auto* search = assistant.value.Find("tool_resources")->Find("file_search");
  Q4T_CHECK(search && !search->Has("vector_stores"));
  const auto id = search->GetArray("vector_store_ids")->array.at(0).str;
  auto page = list(objects, ObjectKind::kVectorStore);
  Q4T_CHECK(Ok(page) && page.value.GetString("first_id") == id);
  return true;
}

Q4T_TEST(assistant_empty_pages_preserve_public_cursor_types) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto access = Access();
  auto empty = [](const ObjectReply& reply) {
    return reply.ok() && reply.value.GetArray("data") &&
           reply.value.GetArray("data")->array.empty() &&
           !reply.value.GetBool("has_more") &&
           reply.value.GetString("first_id", "invalid").empty() &&
           reply.value.GetString("last_id", "invalid").empty();
  };
  Q4T_CHECK(empty(HandleAssistantRegistry(objects, "GET", "/v1/assistants", "",
                                          Config(), access, false)));
  auto thread = HandleAssistantThreads(objects, "POST", "/v1/threads", "{}",
                                       access, false);
  Q4T_CHECK(Ok(thread));
  const auto path = "/v1/threads/" + thread.value.GetString("id") + "/messages";
  Q4T_CHECK(
      empty(HandleAssistantThreads(objects, "GET", path, "", access, false)));
  auto message = HandleAssistantThreads(
      objects, "POST", path, R"({"role":"user","content":"actual message"})",
      access, false);
  Q4T_CHECK(Ok(message));
  auto id = message.value.GetString("id");
  auto first = HandleAssistantThreads(objects, "GET", path, "", access, false);
  Q4T_CHECK(Ok(first) && first.value.GetString("first_id") == id &&
            first.value.GetString("last_id") == id);
  Q4T_CHECK(empty(HandleAssistantThreads(objects, "GET", path + "?after=" + id,
                                         "", access, false)));
  auto shared = assistant_detail::PageAssistantRows(Parse("[]"), Parse("{}"));
  Q4T_CHECK(Ok(shared) && shared.value.Find("first_id")->IsNull() &&
            shared.value.Find("last_id")->IsNull());
  return true;
}

Q4T_TEST(assistant_threads_reopen_keep_order_metadata_and_message_ownership) {
  Fixture f;
  std::string path, first;
  {
    ObjectStore objects(f.options);
    auto created = HandleAssistantThreads(objects, "POST", "/v1/threads",
        R"({"messages":[{"role":"user","content":"release?"},{"role":"assistant",
            "content":[{"type":"text","text":"rev460"}]}],"metadata":{"project":"q4t"}})",
        Access(), false);
    Q4T_CHECK(Ok(created) && created.value.GetString("id").starts_with("thread_"));
    path = "/v1/threads/" + created.value.GetString("id");
    auto page = HandleAssistantThreads(objects, "GET", path + "/messages?order=asc&limit=1",
                                       "", Access(), false);
    Q4T_CHECK(Ok(page) && page.value.GetBool("has_more"));
    first = page.value.GetString("first_id");
  }
  ObjectStore objects(f.options);
  const auto call = [&](std::string method, std::string url, std::string body = "",
                        StateAccess who = Access()) {
    return HandleAssistantThreads(objects, method, url, body, who, false);
  };
  const auto msgs = path + "/messages";
  auto row = call("GET", msgs + "/" + first);
  Q4T_CHECK(Ok(row) && row.value.GetString("status") == "completed" &&
            row.value.GetArray("content")->array[0].Find("text")->GetString("value") == "release?");
  auto posted = call("POST", msgs, R"({"role":"user","content":"again"})");
  Q4T_CHECK(Ok(posted));
  const auto last = posted.value.GetString("id");
  auto before = call("GET", msgs + "?order=asc&before=" + last + "&limit=1");
  Q4T_CHECK(Ok(before) && before.value.GetBool("has_more") &&
            before.value.GetString("first_id") != first);
  auto after = call("GET", msgs + "?order=asc&after=" + first);
  Q4T_CHECK(Ok(after) && after.value.GetArray("data")->array.size() == 2 &&
            after.value.GetString("last_id") == last);
  auto filtered = call("GET", msgs + "?run_id=run_unknown");
  Q4T_CHECK(Ok(filtered) && filtered.value.GetArray("data")->array.empty());
  auto updated = call("POST", msgs + "/" + last, R"({"metadata":{"record":"460"}})");
  Q4T_CHECK(Ok(updated) && updated.value.Find("metadata")->GetString("record") == "460");
  auto thread = call("POST", path, R"({"metadata":null,"tool_resources":null})");
  Q4T_CHECK(Ok(thread) && thread.value.Find("metadata")->IsNull());
  Q4T_CHECK(call("GET", msgs + "/" + last, "", Access("client:other")).http_status == 404);
  auto empty = call("POST", "/v1/threads");
  Q4T_CHECK(Ok(empty));
  Q4T_CHECK(call("GET", "/v1/threads/" + empty.value.GetString("id") +
                            "/messages/" + last).http_status == 404);
  Q4T_CHECK(call("GET", msgs + "?limit=0").http_status == 400);
  Q4T_CHECK(call("GET", msgs + "?after=" + first + "&before=" + last).http_status == 400);
  Q4T_CHECK(call("POST", msgs, R"({"role":"user","content":[]})").http_status == 400);
  Q4T_CHECK(call("POST", msgs, R"({"role":"user","content":"x","attachments":[{}]})").http_status == 400);
  Q4T_CHECK(call("POST", msgs + "/" + last, R"({"thread_id":"thread_else"})").http_status == 400);
  Q4T_CHECK(Ok(call("DELETE", msgs + "/" + last)));
  Q4T_CHECK(call("GET", msgs + "/" + last).http_status == 404);
  Q4T_CHECK(Ok(call("DELETE", path)));
  Q4T_CHECK(call("GET", msgs + "/" + first).http_status == 404);
  return true;
}

Q4T_TEST(assistant_initial_and_posted_message_nullable_fields) {
  struct Case {
    std::string name;
    std::string fields;
  };
  for (const bool seed : {false, true}) {
    for (const auto& item : std::vector<Case>{
             {"null_metadata", R"({"metadata":null})"},
             {"null_attachments", R"({"attachments":null})"},
             {"both_null", R"({"metadata":null,"attachments":null})"},
             {"explicit_values",
              R"({"metadata":{"project":"研发"},"attachments":[]})"},
             {"bad_metadata", R"({"metadata":37})"},
             {"bad_attachments", R"({"attachments":{}})"}}) {
      Fixture f;
      auto input = Parse(item.fields);
      Set(&input, "role", Parse(R"("user")"));
      Set(&input, "content", Parse(R"("record")"));
      const auto body = OutputJson(input);
      std::string path;
      std::string message_id;
      std::string created;
      {
        ObjectStore store(f.options);
        const auto make = [&](const std::string& route,
                              const std::string& payload) {
          return HandleAssistantThreads(store, "POST", route, payload, Access(),
                                        false);
        };
        ObjectReply result;
        if (seed) {
          result = make("/v1/threads", R"({"messages":[)" + body + "]}");
          if (result.ok()) path = "/v1/threads/" + result.value.GetString("id");
        } else {
          auto thread = make("/v1/threads", "{}");
          Q4T_CHECK(Ok(thread));
          path = "/v1/threads/" + thread.value.GetString("id");
          result = make(path + "/messages", body);
        }
        if (seed && result.ok()) {
          const auto page = HandleAssistantThreads(
              store, "GET", path + "/messages", "", Access(), false);
          Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 1);
          result.value = page.value.GetArray("data")->array.front();
        }
        auto row = Parse("{}");
        Set(&row, "case", Parse("\"" + item.name + "\""));
        Set(&row, "entry", Parse(seed ? "\"seed\"" : "\"post\""));
        Set(&row, "status", Parse(std::to_string(result.http_status)));
        Set(&row, "result", result.value);
        Record(row, "assistant-message-fields.jsonl");
        if (item.name.starts_with("bad_")) {
          Q4T_CHECK(!result.ok() && result.http_status == 400);
          const auto param = (seed ? "messages[0]." : "") + item.name.substr(4);
          Q4T_CHECK(result.value.GetString("param") == param);
          if (!seed) {
            auto page = HandleAssistantThreads(store, "GET", path + "/messages",
                                               "", Access(), false);
            Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.empty());
          }
          continue;
        }
        Q4T_CHECK(Ok(result));
        created = OutputJson(result.value);
        message_id = result.value.GetString("id");
        Q4T_CHECK(!message_id.empty());
      }
      ObjectStore reopened(f.options);
      const auto read = HandleAssistantThreads(reopened, "GET",
                                               path + "/messages/" + message_id,
                                               "", Access(), false);
      Q4T_CHECK(Ok(read) && OutputJson(read.value) == created);
      for (const auto* key : {"metadata", "attachments"}) {
        const auto* actual = read.value.Find(key);
        Q4T_CHECK(actual);
        if (const auto* expected = input.Find(key)) {
          Q4T_CHECK(OutputJson(*actual) == OutputJson(*expected));
        } else {
          Q4T_CHECK(OutputJson(*actual) ==
                    (std::string_view(key) == "metadata" ? "{}" : "[]"));
        }
      }
    }
  }
  return true;
}

Q4T_TEST(assistant_thread_vector_attachment_rolls_back_message_and_membership) {
  Fixture f;
  ObjectStore objects(f.options);
  const auto who = Access();
  const BinaryAccess binary{who.scope, who.deadline, {}};
  FileUpload upload(objects, binary, "multipart/form-data; boundary=f");
  Q4T_CHECK(Ok(upload.Feed(
      "--f\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nassistants\r\n"
      "--f\r\nContent-Disposition: form-data; name=\"file\"; filename=\"release.txt\"\r\n\r\n"
      "rev460\r\n--f--\r\n", binary.deadline)));
  auto file = upload.Finish();
  Q4T_CHECK(Ok(file));
  const auto id = file.value.GetString("id");
  VectorStores stores(objects);
  auto store = stores.Create(binary, Parse("{}"));
  Q4T_CHECK(Ok(store));
  auto vs = store.value.GetString("id");
  auto created = HandleAssistantThreads(objects, "POST", "/v1/threads",
      R"({"tool_resources":{"file_search":{"vector_store_ids":[")" + vs +
      R"("]}}})", who, true);
  Q4T_CHECK(Ok(created));
  const auto thread = created.value.GetString("id"), msgs = "/v1/threads/" + thread + "/messages";
  ObjectRequest stale;
  stale.kind = ObjectKind::kThread;
  stale.operation = ObjectOperation::kPut;
  stale.scope = who.scope;
  stale.id = thread;
  stale.expected_revision = 0;
  stale.data = Parse("{}");
  Q4T_CHECK(stores.AttachForThread(binary, vs, {id}, stale).http_status == 409);
  Q4T_CHECK(stores.RetrieveFile(binary, vs, id).http_status == 404);
  const std::string body = R"({"role":"user","content":"release","attachments":[{"file_id":")" +
      id + R"(","tools":[{"type":"file_search"},{"type":"code_interpreter"}]}]})";
  Q4T_CHECK(HandleAssistantThreads(objects, "POST", msgs, body, who, false).http_status == 503);
  auto rows = HandleAssistantThreads(objects, "GET", msgs, "", who, true);
  Q4T_CHECK(Ok(rows) && rows.value.GetArray("data")->array.empty());
  Q4T_CHECK(Ok(HandleAssistantThreads(objects, "POST", msgs, body, who, true)));
  Q4T_CHECK(Ok(HandleAssistantThreads(objects, "POST", msgs, body, who, true)));
  auto members = stores.ListFiles(binary, vs, Parse("{}"));
  Q4T_CHECK(Ok(members) && members.value.GetArray("data")->array.size() == 1);
  auto saved = HandleAssistantThreads(objects, "GET", "/v1/threads/" + thread, "", who, true);
  Q4T_CHECK(Ok(saved) && saved.value.Find("tool_resources")->Find("code_interpreter")
                ->GetArray("file_ids")->array.size() == 1);
  return true;
}

Q4T_TEST(assistant_run_settings_restore_history_and_normalize_overrides) {
  using namespace q4t::server::assistant_detail;
  Fixture f;
  ObjectStore objects(f.options);
  auto config = Config();
  auto asst = HandleAssistantRegistry(
      objects, "POST", "/v1/assistants",
      R"({"model":"cpu","instructions":"Find records","reasoning_effort":"low","tools":[{"type":"function","function":{"name":"project_record","parameters":{"type":"object","properties":{}}}}]})",
      config, Access(), false);
  Q4T_CHECK(Ok(asst));
  ObjectRequest lookup;
  lookup.kind = ObjectKind::kAssistant;
  lookup.scope = Access().scope;
  lookup.id = asst.value.GetString("id");
  auto record = objects.Execute(lookup, Access().deadline);
  Q4T_CHECK(Ok(record));
  auto thread = HandleAssistantThreads(
      objects, "POST", "/v1/threads",
      R"({"messages":[{"role":"user","content":"old"},{"role":"user","content":"new"}]})",
      Access(), false);
  Q4T_CHECK(Ok(thread));
  ObjectRequest draft;
  Q4T_CHECK(Ok(LoadThreadDraft(objects, Access(), thread.value.GetString("id"),
                               &draft)));
  auto req = Parse(
      R"({"additional_instructions":"Use tools","truncation_strategy":{"type":"last_messages","last_messages":1},"tool_choice":{"type":"function","function":{"name":"project_record"}},"max_completion_tokens":256})");
  Set(&req, "assistant_id", *asst.value.Find("id"));
  Json settings, native;
  Q4T_CHECK(
      Ok(PrepareRunSettings(record.value, draft.data, req, config, "run_cpu",
                            std::time(nullptr), &settings, &native)));
  Q4T_CHECK(settings.GetString("instructions") == "Find records\n\nUse tools");
  Q4T_CHECK(native.Find("reasoning")->GetString("effort") == "low" &&
            native.GetInt("max_output_tokens") == 256);
  Q4T_CHECK(native.Find("tool_choice")->GetString("name") == "project_record");
  Q4T_CHECK(native.GetArray("tools")->array.front().GetString("name") ==
            "project_record");
  const auto* strict = native.GetArray("tools")->array.front().Find("strict");
  Q4T_CHECK(strict && strict->IsBool() && !strict->boolean);
  const auto* history = native.GetArray("input");
  Q4T_CHECK(history->array.size() == 1 &&
            history->array[0].GetArray("content")->array[0].GetString("text") ==
                "new");
  ChatPlanError error;
  Q4T_CHECK(ValidateAssistant(req, AssistantShape::kRunCreate, &error));
  Set(&req, "max_completion_tokens", Parse("256.25"));
  Q4T_CHECK(!ValidateAssistant(req, AssistantShape::kRunCreate, &error));
  Set(&req, "max_completion_tokens", Parse("255"));
  Q4T_CHECK(!ValidateAssistant(req, AssistantShape::kRunCreate, &error));
  const auto route = ParseAssistantRunRoute(
      "/v1/threads/thread_test/runs/run_test/steps/step_x?include[]=x");
  Q4T_CHECK(route.kind == AssistantRunRouteKind::kStep &&
            route.thread == "thread_test" && route.run == "run_test");
  Q4T_CHECK(!AssistantRunMethodAllowed(
      "POST", "/v1/threads/thread_test/runs/run_test/steps"));
  return true;
}

Q4T_TEST(assistant_next_run_keeps_refusals_in_thread_history) {
  using namespace q4t::server::assistant_detail;
  using namespace q4t::server::responses_detail;
  Fixture f;
  const auto config = Config();
  Json assistant;
  std::string thread_id;
  {
    ObjectStore store(f.options);
    auto bot = HandleAssistantRegistry(
        store, "POST", "/v1/assistants", R"({"model":"cpu"})", config,
        Access(), false);
    Q4T_CHECK(Ok(bot));
    ObjectRequest lookup;
    lookup.kind = ObjectKind::kAssistant;
    lookup.scope = Access().scope;
    lookup.id = bot.value.GetString("id");
    auto record = store.Execute(lookup, Access().deadline);
    Q4T_CHECK(Ok(record));
    assistant = std::move(record.value);
    auto thread = HandleAssistantThreads(
        store, "POST", "/v1/threads",
        R"({"messages":[{"role":"assistant","content":"old"},)"
        R"({"role":"user","content":"Read the last receipt."}]})",
        Access(), false);
    Q4T_CHECK(Ok(thread));
    ObjectRequest write;
    thread_id = thread.value.GetString("id");
    Q4T_CHECK(Ok(LoadThreadDraft(store, Access(), thread_id, &write)));
    auto& message = Field(write.data, "messages").array.front();
    ::Set(&message, "status", String("incomplete"));
    ::Set(&message, "incomplete_details",
          Parse(R"({"reason":"run_cancelled"})"));
    ::Set(&message, "content", Parse(R"([
      {"type":"text","text":{"value":"first","annotations":[]}},
      {"type":"refusal","refusal":"\nI cannot fulfill"},
      {"type":"text","text":{"value":"last","annotations":[]}}])"));
    write.operation = ObjectOperation::kPut;
    Q4T_CHECK(Ok(store.Execute(write, Access().deadline)));
  }

  ObjectStore reopened(f.options);
  ObjectRequest saved;
  Q4T_CHECK(Ok(LoadThreadDraft(reopened, Access(), thread_id, &saved)));
  Json run, native;
  Q4T_CHECK(Ok(PrepareRunSettings(assistant, saved.data, Parse("{}"), config,
                                  "run_next", std::time(nullptr), &run,
                                  &native)));
  ResponsesExecution next(reopened);
  Q4T_CHECK(Ok(next.Prepare(native, config, Access(), std::time(nullptr),
                            true)));
  const auto& first = native.GetArray("input")->array.front();
  const auto& stored = saved.data.GetArray("messages")->array.front();
  Q4T_CHECK(first.GetString("type") == "message" &&
            first.GetString("id") == stored.GetString("id") &&
            first.GetString("status") == "incomplete");
  const auto& parts = first.GetArray("content")->array;
  Q4T_CHECK(parts.size() == 3 && parts[0].GetString("type") == "output_text" &&
            parts[0].GetArray("annotations") &&
            parts[1].GetString("type") == "refusal" &&
            parts[2].GetString("type") == "output_text");
  const auto& user = native.GetArray("input")->array.back();
  Q4T_CHECK(user.GetArray("content")->array[0].GetString("type") ==
            "input_text");
  auto malformed = native;
  ::Set(&malformed, "input", Parse(R"([{"role":"assistant","content":[
    {"type":"refusal","refusal":"unavailable"}]}])"));
  ResponsesExecution invalid(reopened);
  const auto rejected =
      invalid.Prepare(malformed, config, Access(), std::time(nullptr), true);
  Q4T_CHECK(rejected.http_status == 400 &&
            rejected.value.GetString("param") == "input[0].content[0].type");
  ResponsesInputPlan input;
  ChatPlanError error;
  Q4T_CHECK(NormalizeResponsesInput(native, &input, &error));
  Record(Object({{"input", *native.Find("input")},
                 {"messages", input.messages}}),
         "assistant-history.jsonl");
  const auto expected = Parse(R"([
    {"role":"developer","content":""},
    {"role":"assistant","content":[{"type":"text","text":"first"},
      {"type":"refusal","refusal":"\nI cannot fulfill"},
      {"type":"text","text":"last"}]},
    {"role":"user","content":[
      {"type":"text","text":"Read the last receipt."}]}])");
  Q4T_CHECK(OutputJson(input.messages) == OutputJson(expected));
  auto req = Parse(
      R"({"truncation_strategy":{"type":"last_messages","last_messages":1}})");
  Q4T_CHECK(Ok(PrepareRunSettings(assistant, saved.data, req, config,
                                  "run_short", std::time(nullptr), &run,
                                  &native)));
  Q4T_CHECK(NormalizeResponsesInput(native, &input, &error));
  Q4T_CHECK(input.messages.array.size() == 2 &&
            OutputJson(input.messages.array.back()) ==
                OutputJson(expected.array.back()));
  return true;
}

Q4T_TEST(assistant_thread_recovers_only_exact_file_search_citation_ranges) {
  using namespace q4t::server::assistant_detail;
  using namespace q4t::server::responses_detail;
  Fixture fixture;
  ObjectStore store(fixture.options);
  auto thread = HandleAssistantThreads(
      store, "POST", "/v1/threads",
      R"({"messages":[{"role":"assistant","content":"证😀[file:a]、[file:a]"}]})",
      Access(), false);
  Q4T_CHECK(Ok(thread));
  const auto id = thread.value.GetString("id");
  ObjectRequest draft;
  Q4T_CHECK(Ok(LoadThreadDraft(store, Access(), id, &draft)));
  auto& message = Field(draft.data, "messages").array.front();
  ::Set(&message, "run_id", String("run_old"));
  auto& part = Field(Field(message, "content").array.front(), "text");
  auto citation = [](std::string file, int64_t at) {
    return Object({{"type", String("file_citation")},
                   {"file_citation", Object({{"file_id", String(file)}})},
                   {"start_index", Number(at)},
                   {"end_index", Number(at)},
                   {"text", String("")}});
  };
  // Materialized by an older writer. The last two markers do not match.
  ::Set(&part, "annotations",
        Array({citation("a", 19), citation("a", 10), citation("b", 10),
               citation("a", 6)}));
  const auto message_id = message.GetString("id");
  draft.operation = ObjectOperation::kPut;
  Q4T_CHECK(Ok(store.Execute(draft, Access().deadline)));
  const auto path = "/v1/threads/" + id + "/messages";
  auto single = HandleAssistantThreads(store, "GET", path + "/" + message_id,
                                       "", Access(), false);
  auto page = HandleAssistantThreads(store, "GET", path + "?run_id=run_old", "",
                                     Access(), false);
  Q4T_CHECK(Ok(single) && Ok(page) &&
            OutputJson(single.value) ==
                OutputJson(page.value.GetArray("data")->array.at(0)));
  const auto& refs = single.value.GetArray("content")
                         ->array.front()
                         .Find("text")
                         ->GetArray("annotations")
                         ->array;
  Q4T_CHECK(refs.size() == 4);
  Q4T_CHECK(refs[0].GetString("text") == "[file:a]" &&
            refs[0].GetInt("start_index") == 11 &&
            refs[0].GetInt("end_index") == 19);
  Q4T_CHECK(refs[1].GetString("text") == "[file:a]" &&
            refs[1].GetInt("start_index") == 2 &&
            refs[1].GetInt("end_index") == 10);
  Q4T_CHECK(OutputJson(refs[2]) == OutputJson(citation("b", 10)) &&
            OutputJson(refs[3]) == OutputJson(citation("a", 6)));
  return HandleAssistantThreads(store, "GET", path + "/" + message_id, "",
                                Access("client:other"), false)
             .http_status == 404;
}

Q4T_TEST(
    assistant_run_projects_recorded_search_citation_in_message_and_stream) {
  using namespace q4t::server::assistant_detail;
  using namespace q4t::server::responses_detail;
  const auto input =
      std::filesystem::path(__FILE__).parent_path().parent_path() /
      "docs/evidence/serve-file-search-business-20261112/hidden.sdk.json";
  std::ifstream file(input);
  Q4T_CHECK(file);
  const auto capture =
      Parse(std::string(std::istreambuf_iterator<char>(file), {}));
  const auto& response = *capture.Find("result");
  const auto& events = *capture.GetArray("chunks");
  const auto& native_part = response.GetArray("output")
                                ->array.back()
                                .GetArray("content")
                                ->array.front();
  const auto& source = native_part.GetArray("annotations")->array.at(0);
  const auto file_id = source.GetString("file_id");
  const auto marker = "[file:" + file_id + "]";
  const auto now = response.GetInt("created_at");
  const auto response_id = response.GetString("id");
  const auto message_id =
      response.GetArray("output")->array.back().GetString("id");
  Fixture fixture;
  Json initial;
  std::string path;
  {
    ObjectStore store(fixture.options);
    auto assistant = HandleAssistantRegistry(
        store, "POST", "/v1/assistants",
        R"({"model":"cpu","tools":[{"type":"file_search"}]})", Config(),
        Access(), false);
    Q4T_CHECK(Ok(assistant));
    ObjectRequest lookup;
    lookup.kind = ObjectKind::kAssistant;
    lookup.id = assistant.value.GetString("id");
    lookup.scope = Access().scope;
    auto owned = store.Execute(lookup, Access().deadline);
    ObjectRequest draft;
    Q4T_CHECK(Ok(owned) && Ok(LoadThreadDraft(store, Access(), "", &draft)));
    Json native;
    Q4T_CHECK(Ok(PrepareRunSettings(
        owned.value, draft.data, Object({{"assistant_id", String(lookup.id)}}),
        Config(), "run_citation", now, &initial, &native)));
    const auto entry = Object({{"run", initial},
                               {"response_ids", Array({String(response_id)})},
                               {"submitted", Object()}});
    ::Set(&draft.data, "runs", Array({entry}));
    draft.operation = ObjectOperation::kPut;
    Q4T_CHECK(Ok(store.Execute(draft, Access().deadline)));
    path = "/v1/threads/" + draft.id + "/messages/" + message_id;
    ObjectRequest record;
    record.kind = ObjectKind::kResponse;
    record.scope = Access().scope;
    record.operation = ObjectOperation::kPut;
    record.id = response_id;
    record.data =
        Object({{"response", response},
                {"events", events},
                {"history", Array()},
                {"assistant_thread_id", String(draft.id)},
                {"assistant_run_id", String("run_citation")},
                {"assistant_started_at", Number(now)},
                {"assistant_finished_at", *response.Find("completed_at")}});
    Q4T_CHECK(Ok(store.Execute(record, Access().deadline)));
  }
  ObjectStore reopened(fixture.options);
  auto loaded =
      HandleAssistantThreads(reopened, "GET", path, "", Access(), false);
  Q4T_CHECK(Ok(loaded));
  Q4T_CHECK(HandleAssistantThreads(reopened, "GET", path, "",
                                   Access("client:other"), false)
                .http_status == 404);
  int sockets[2];
  Q4T_CHECK(::socketpair(AF_UNIX, SOCK_STREAM, 0, sockets) == 0);
  std::string wire;
  std::jthread reader([&] {
    char buffer[8192];
    ssize_t n;
    while ((n = ::read(sockets[1], buffer, sizeof(buffer))) > 0)
      wire.append(buffer, static_cast<size_t>(n));
  });
  {
    detail::HttpResponseContext http(sockets[0]);
    StreamAssistantRun(sockets[0], reopened, Access(), initial,
                       AssistantRunRouteKind::kRuns, response_id, false);
  }
  ::close(sockets[0]);
  reader.join();
  ::close(sockets[1]);
  if (const auto* dir = std::getenv("Q4T_TEST_OUTPUT_DIR")) {
    const std::filesystem::path out(dir);
    std::ofstream(out / "assistant-search.sse", std::ios::binary) << wire;
    std::ofstream(out / "assistant-search-message.json")
        << OutputJson(loaded.value);
  }
  Q4T_CHECK(wire.starts_with("HTTP/1.1 200 ") &&
            wire.ends_with("data: [DONE]\r\n\r\n"));
  const auto& text =
      *loaded.value.GetArray("content")->array.at(0).Find("text");
  const auto& refs = text.GetArray("annotations")->array;
  Q4T_CHECK(refs.size() == 1 &&
            text.GetString("value") == native_part.GetString("text"));
  const auto& ref = refs.front();
  auto expected_delta = ref;
  ::Set(&expected_delta, "index", Number(0));
  size_t matched = 0, searches = 0;
  std::istringstream stream(wire);
  std::string line;
  while (std::getline(stream, line)) {
    if (line == "event: thread.run.step.delta\r") {
      Q4T_CHECK(std::getline(stream, line) && line.starts_with("data: "));
      const auto delta = Parse(line.substr(6));
      const auto& calls = delta.Find("delta")
                              ->Find("step_details")
                              ->GetArray("tool_calls")
                              ->array;
      Q4T_CHECK(
          calls.size() == 1 && calls[0].GetInt("index") == 0 &&
          calls[0].GetString("id") ==
              response.GetArray("output")->array.front().GetString("id") &&
          calls[0].GetString("type") == "file_search" &&
          OutputJson(*calls[0].Find("file_search")) == "{}");
      ++searches;
    }
    if (line != "event: thread.message.delta\r") continue;
    Q4T_CHECK(std::getline(stream, line) && line.starts_with("data: "));
    const auto delta = Parse(line.substr(6));
    const auto& block = delta.Find("delta")->GetArray("content")->array.at(0);
    const auto* annotations = block.Find("text")->GetArray("annotations");
    if (!annotations) continue;
    Q4T_CHECK(annotations->array.size() == 1 && block.GetInt("index") == 0 &&
              OutputJson(annotations->array.front()) ==
                  OutputJson(expected_delta));
    ++matched;
  }
  Q4T_CHECK(searches == 1 && matched == 1 && ref.GetString("text") == marker &&
            ref.Find("file_citation")->GetString("file_id") == file_id);
  return ref.GetInt("end_index") == source.GetInt("index") &&
         ref.GetInt("start_index") ==
             source.GetInt("index") - static_cast<int64_t>(marker.size());
}

Q4T_TEST(assistant_run_queues_thread_atomically_and_projects_real_tool_state) {
  using namespace q4t::server::assistant_detail;
  using q4t::server::responses_detail::Array;
  using q4t::server::responses_detail::Object;
  using q4t::server::responses_detail::String;
  Fixture f;
  ObjectStore objects(f.options);
  const auto config = Config();
  auto asst = HandleAssistantRegistry(
      objects, "POST", "/v1/assistants",
      R"({"model":"cpu","tools":[{"type":"function","function":{"name":"project_record","parameters":{"type":"object","properties":{}}}}]})",
      config, Access(), false);
  Q4T_CHECK(Ok(asst));
  ObjectRequest lookup;
  lookup.scope = Access().scope;
  lookup.kind = ObjectKind::kAssistant;
  lookup.id = asst.value.GetString("id");
  auto record = objects.Execute(lookup, Access().deadline);
  auto t = HandleAssistantThreads(
      objects, "POST", "/v1/threads",
      R"({"messages":[{"role":"user","content":"Lookup"}]})", Access(), false);
  Q4T_CHECK(Ok(record) && Ok(t));
  const auto thread_id = t.value.GetString("id");
  ObjectRequest draft;
  Q4T_CHECK(Ok(LoadThreadDraft(objects, Access(), thread_id, &draft)));
  Json run, native;
  const auto now = std::time(nullptr);
  Q4T_CHECK(
      Ok(PrepareRunSettings(record.value, draft.data,
                            Object({{"assistant_id", *asst.value.Find("id")}}),
                            config, "run_cpu", now, &run, &native)));
  ResponsesExecution execution(objects);
  Q4T_CHECK(Ok(execution.Prepare(native, config, Access(), now, true)));
  const auto entry = Object({{"run", run},
                             {"response_ids", Array({String(execution.Id())})},
                             {"submitted", Object()}});
  Set(&draft.data, "runs", Array({entry}));
  draft.operation = ObjectOperation::kPut;
  Q4T_CHECK(Ok(execution.BindAssistantRun(thread_id, "run_cpu", {draft})));
  execution.BindBackgroundControl(
      std::make_shared<RequestControl>(execution.Id(), "", Clock::now() + 5s));
  std::string wire;
  Q4T_CHECK(Ok(execution.Begin(&wire)) && Ok(execution.StartRunning(&wire)));
  const auto path = "/v1/threads/" + thread_id;
  Q4T_CHECK(HandleAssistantThreads(objects, "POST", path + "/messages",
                                   R"({"role":"user","content":"race"})",
                                   Access(), false)
                .http_status == 409);
  ResponseDelta delta;
  delta.kind = ResponseDelta::Kind::kTool;
  delta.call = {0, "call_local", "project_record", "{}"};
  Q4T_CHECK(execution.Append(delta, {}, &wire));
  Q4T_CHECK(Ok(execution.Finish(false, 1, {260, 0, 256, 0}, now, &wire)));
  RunView view;
  Q4T_CHECK(Ok(ProjectRun(objects, Access(), entry, &view)) &&
            view.run.GetString("status") == "requires_action");
  const auto* calls = view.run.Find("required_action")
                          ->Find("submit_tool_outputs")
                          ->GetArray("tool_calls");
  Q4T_CHECK(calls->array.size() == 1 &&
            calls->array[0].GetString("id") == "call_local");
  Q4T_CHECK(view.steps.array.size() == 1 &&
            view.steps.array[0].GetString("status") == "in_progress");
  // Read past each last row through the same HTTP writer used by the service.
  const std::string runs_path = path + "/runs";
  const auto step_id = view.steps.array[0].GetString("id");
  for (const auto& target : {runs_path + "?after=run_cpu",
                             runs_path + "/run_cpu/steps?after=" + step_id}) {
    int sockets[2];
    Q4T_CHECK(::socketpair(AF_UNIX, SOCK_STREAM, 0, sockets) == 0);
    ServeAssistantRun(sockets[0], objects, nullptr, "GET", target, "", Access(),
                      config, false);
    ::close(sockets[0]);
    std::string response;
    char buffer[1024];
    ssize_t count;
    while ((count = ::read(sockets[1], buffer, sizeof(buffer))) > 0)
      response.append(buffer, static_cast<size_t>(count));
    ::close(sockets[1]);
    Q4T_CHECK(count == 0 && response.starts_with("HTTP/1.1 200 "));
    const auto boundary = response.find("\r\n\r\n");
    Q4T_CHECK(boundary != response.npos);
    const auto page = Parse(response.substr(boundary + 4));
    Q4T_CHECK(page.GetArray("data") && page.GetArray("data")->array.empty() &&
              !page.GetBool("has_more") &&
              page.GetString("first_id", "invalid").empty() &&
              page.GetString("last_id", "invalid").empty());
  }
  for (const auto& [key, used] : {std::pair{"max_prompt_tokens", 260},
                                  std::pair{"max_completion_tokens", 256}}) {
    auto capped = entry;
    auto capped_run = *capped.Find("run");
    Set(&capped_run, key, q4t::server::responses_detail::Number(used));
    Set(&capped, "run", capped_run);
    Q4T_CHECK(Ok(ProjectRun(objects, Access(), capped, &view)));
    Q4T_CHECK(view.run.GetString("status") == "incomplete");
    Q4T_CHECK(view.run.Find("incomplete_details")->GetString("reason") == key);
    Q4T_CHECK(view.steps.array.front().GetString("status") == "cancelled");
  }
  Q4T_CHECK(
      ProjectRun(objects, Access("client:other"), entry, &view).http_status ==
      404);
  Q4T_CHECK(HandleAssistantThreads(objects, "DELETE", path, "", Access(), false)
                .http_status == 409);
  auto stopped = entry;
  Set(&stopped, "cancelled_at", q4t::server::responses_detail::Number(now));
  Q4T_CHECK(Ok(ProjectRun(objects, Access(), stopped, &view)) &&
            view.run.GetString("status") == "cancelled");
  Q4T_CHECK(view.steps.array.front().GetString("status") == "cancelled" &&
            view.run.Find("usage")->GetInt("total_tokens") == 516);
  return true;
}

Q4T_TEST(
    assistant_run_prompt_budget_survives_queue_reopen_and_counts_only_work_done) {
  using namespace q4t::server::assistant_detail;
  using namespace q4t::server::responses_detail;
  Fixture f;
  const auto config = Config();
  const auto now = std::time(nullptr);
  std::string response_id;
  Json entry;
  {
    ObjectStore objects(f.options);
    auto assistant =
        HandleAssistantRegistry(objects, "POST", "/v1/assistants",
                                R"({"model":"cpu"})", config, Access(), false);
    Q4T_CHECK(Ok(assistant));
    ObjectRequest lookup;
    lookup.scope = Access().scope;
    lookup.kind = ObjectKind::kAssistant;
    lookup.id = assistant.value.GetString("id");
    auto record = objects.Execute(lookup, Access().deadline);
    auto thread = HandleAssistantThreads(
        objects, "POST", "/v1/threads",
        R"({"messages":[{"role":"user","content":"Read the release record"}]})",
        Access(), false);
    Q4T_CHECK(Ok(record) && Ok(thread));
    const auto thread_id = thread.value.GetString("id");
    ObjectRequest draft;
    Q4T_CHECK(Ok(LoadThreadDraft(objects, Access(), thread_id, &draft)));
    Json run, native;
    auto request = Object({{"assistant_id", String(lookup.id)},
                           {"max_prompt_tokens", Number(256)}});
    Q4T_CHECK(Ok(PrepareRunSettings(record.value, draft.data, request, config,
                                    "run_capped", now, &run, &native)));
    ResponsesExecution queued(objects);
    Q4T_CHECK(Ok(queued.Prepare(native, config, Access(), now, true)));
    response_id = queued.Id();
    entry = Object({{"run", run},
                    {"response_ids", Array({String(response_id)})},
                    {"submitted", Object()}});
    ::Set(&draft.data, "runs", Array({entry}));
    draft.operation = ObjectOperation::kPut;
    Q4T_CHECK(Ok(queued.BindAssistantRun(thread_id, "run_capped", {draft})));
    std::string wire;
    Q4T_CHECK(Ok(queued.Begin(&wire)));
  }
  ObjectStore objects(f.options);
  ResponsesExecution restored(objects);
  Q4T_CHECK(Ok(restored.RestoreQueued(response_id, config, Access())));
  restored.BindBackgroundControl(
      std::make_shared<RequestControl>(response_id, "", Clock::now() + 5s));
  std::string wire;
  Q4T_CHECK(Ok(restored.StartRunning(&wire)));
  Q4T_CHECK(restored.AdmitAssistantPrompt(100, 156));
  Q4T_CHECK(!restored.AdmitAssistantPrompt(100, 157));
  Q4T_CHECK(!restored.AdmitAssistantPrompt(UINT64_MAX, 2));
  Q4T_CHECK(Ok(restored.Finish(true, 0, {}, now, &wire)));
  const auto record = ResponsesState(objects).ReadRecord(response_id, Access());
  Q4T_CHECK(Ok(record) && record.value.GetBool("assistant_prompt_exhausted"));
  const auto& snapshot = restored.Output().Snapshot();
  Q4T_CHECK(snapshot.GetString("status") == "incomplete");
  const auto* details = snapshot.Find("incomplete_details");
  Q4T_CHECK(details && details->IsObject() && !details->Has("reason"));
  RunView view;
  Q4T_CHECK(Ok(ProjectRun(objects, Access(), entry, &view)));
  Q4T_CHECK(view.run.GetString("status") == "incomplete" &&
            view.run.Find("incomplete_details")->GetString("reason") ==
                "max_prompt_tokens");
  Q4T_CHECK(view.prompt_tokens == 0 &&
            view.run.Find("usage")->GetInt("total_tokens") == 0 &&
            view.steps.array.empty() && view.messages.array.empty());
  return true;
}

Q4T_TEST(
    container_reopens_private_file_after_source_deletion_and_pins_download) {
  Fixture f;
  auto access = [] { return Access(); };
  auto binary = [&] {
    auto a = access();
    return BinaryAccess{a.scope, a.deadline, a.cancelled};
  };
  std::string path, file_id;
  const std::string bytes("revision\0receipt", 16);
  {
    ObjectStore objects(f.options);
    FileUpload upload(objects, binary(),
                      "multipart/form-data; boundary=fixture");
    const std::string form =
        "--fixture\r\nContent-Disposition: form-data; "
        "name=\"purpose\"\r\n\r\nassistants\r\n"
        "--fixture\r\nContent-Disposition: form-data; name=\"file\"; "
        "filename=\"release.dat\"\r\n\r\n" +
        bytes + "\r\n--fixture--\r\n";
    Q4T_CHECK(Ok(upload.Feed(form, access().deadline)));
    auto stored = upload.Finish();
    Q4T_CHECK(Ok(stored));
    file_id = stored.value.GetString("id");
    auto body = Parse(
        R"({"name":"release","file_ids":[],"memory_limit":"4g","expires_after":{"minutes":5,"anchor":"last_active_at"},"network_policy":{"type":"allowlist","allowed_domains":["records.example"],"domain_secrets":[{"domain":"records.example","name":"token","value":"test-container-opaque-7813"}]}})");
    auto files = *body.Find("file_ids");
    files.array.push_back(q4t::server::responses_detail::String(file_id));
    Set(&body, "file_ids", files);
    auto created = HandleContainers(objects, access(), "POST", "/v1/containers",
                                    OutputJson(body));
    Q4T_CHECK(Ok(created));
    path = "/v1/containers/" + created.value.GetString("id");
    Q4T_CHECK(created.value.GetString("memory_limit") == "4g" &&
              !created.value.Find("network_policy")->Has("domain_secrets"));
    auto wrong = HandleContainers(objects, Access("client:other"), "POST",
                                  "/v1/containers", OutputJson(body));
    Q4T_CHECK(wrong.http_status == 404);
    auto entries = HandleContainers(objects, Access("client:other"), "GET",
                                    "/v1/containers", "");
    Q4T_CHECK(Ok(entries) && entries.value.GetArray("data")->array.empty());
    Q4T_CHECK(Ok(Files(objects).Erase(binary(), file_id)));
  }
  ObjectStore objects(f.options);
  auto entries = HandleContainers(objects, access(), "GET",
                                  "/v1/containers?name=release&limit=1", "");
  Q4T_CHECK(Ok(entries) && entries.value.GetArray("data")->array.size() == 1 &&
            !entries.value.GetBool("has_more"));
  Q4T_CHECK(HandleContainers(objects, Access("client:other"), "GET", path, "")
                .http_status == 404);
  auto files = HandleContainers(objects, access(), "GET", path + "/files", "");
  Q4T_CHECK(Ok(files) && files.value.GetArray("data")->array.size() == 1);
  auto entry = files.value.GetArray("data")->array[0];
  Q4T_CHECK(entry.GetString("path") == "/mnt/data/release.dat" &&
            entry.GetInt("bytes") == 16);
  auto url = path + "/files/" + entry.GetString("id");
  BinaryRead pin;
  Q4T_CHECK(Ok(
      HandleContainers(objects, access(), "GET", url + "/content", "", &pin)));
  Q4T_CHECK(Ok(HandleContainers(objects, access(), "DELETE", url, "")));
  Q4T_CHECK(HandleContainers(objects, access(), "GET", url, "").http_status ==
            404);
  BinaryStore store(objects);
  std::string returned;
  Q4T_CHECK(Ok(store.Read(binary(), pin, 0, &returned)) && returned == bytes);
  Q4T_CHECK(Ok(store.Close(binary(), &pin)));
  auto missing = HandleContainers(objects, access(), "GET",
                                  "/v1/containers?name=other", "");
  Q4T_CHECK(Ok(missing) && missing.value.GetArray("data")->array.empty());
  ObjectRequest workspace;
  workspace.kind = ObjectKind::kToolRun;
  workspace.scope = access().scope;
  workspace.id = "workspace_" + entry.GetString("container_id");
  auto saved = objects.Execute(workspace, access().deadline);
  Q4T_CHECK(Ok(saved) &&
            OutputJson(saved.value).find("test-container-opaque-7813") ==
                std::string::npos);
  Q4T_CHECK(!saved.value.Find("data")->GetString("execution_options").empty());
  Q4T_CHECK(Ok(HandleContainers(objects, access(), "DELETE", path, "")));
  Q4T_CHECK(HandleContainers(objects, access(), "GET", path, "").http_status ==
            404);
  return true;
}

Q4T_TEST(container_creation_checks_exact_minutes_before_loading_files) {
  Fixture f;
  f.options.max_ttl_seconds = 179;
  ObjectStore objects(f.options);
  const auto create = [&](std::string token, bool missing_file) {
    const auto body =
        R"({"name":"expiry","expires_after":{"anchor":"last_active_at",)"
        R"("minutes":)" +
        token + "}" + (missing_file ? R"(,"file_ids":["file_missing"]})" : "}");
    return HandleContainers(objects, Access(), "POST", "/v1/containers", body);
  };
  for (const auto* token :
       {"0.99999999999999999", "1.00000000000000001", "199999999999999999e-17",
        "3", "9007199254740993"}) {
    for (const bool missing : {false, true}) {
      const auto result = create(token, missing);
      Q4T_CHECK(result.http_status == 400 && result.code == "invalid_request" &&
                result.value.GetString("param") == "expires_after.minutes");
      const std::string_view text = token;
      const bool over = text == "3" || text == "9007199254740993";
      Q4T_CHECK(result.message == (over ? "Maximum idle time in minutes is 2"
                                        : "Expected positive whole minutes"));
    }
  }
  Q4T_CHECK(create("2", true).http_status == 404);
  const auto list =
      HandleContainers(objects, Access(), "GET", "/v1/containers", "");
  Q4T_CHECK(Ok(list) && list.value.GetArray("data") &&
            list.value.GetArray("data")->array.empty());
  for (const auto* token : {"2", "2.0", "20e-1"}) {
    auto result = create(token, false);
    Q4T_CHECK(Ok(result));
    ObjectRequest work;
    work.kind = ObjectKind::kToolRun;
    work.scope = Access().scope;
    work.id = "workspace_" + result.value.GetString("id");
    const auto row = objects.Execute(work, Access().deadline);
    Q4T_CHECK(Ok(row) && row.value.GetInt("expires_at") ==
                             result.value.GetInt("last_active_at") + 120);
  }
  return true;
}

Q4T_TEST(
    container_idle_expiration_retains_only_metadata_and_never_reopens_data) {
  using q4t::server::responses_detail::Number;
  Fixture f;
  ObjectStore objects(f.options);
  const auto call = [&](std::string method, std::string url,
                        std::string body = "") {
    return HandleContainers(objects, Access(), method, url, body);
  };
  auto created = call(
      "POST", "/v1/containers",
      R"({"name":"expiry","expires_after":{"anchor":"last_active_at","minutes":1}})");
  Q4T_CHECK(Ok(created));
  Q4T_CHECK(
      call(
          "POST", "/v1/containers",
          R"({"name":"x","expires_after":{"anchor":"last_active_at","minutes":1.5}})")
          .http_status == 400);
  const auto id = created.value.GetString("id");
  const auto url = "/v1/containers/" + id;
  ObjectRequest metadata, workspace;
  metadata.kind = ObjectKind::kContainer;
  metadata.id = id;
  metadata.scope = Access().scope;
  workspace.kind = ObjectKind::kToolRun;
  workspace.id = "workspace_" + id;
  workspace.scope = Access().scope;
  auto row = objects.Execute(metadata, Access().deadline);
  auto work = objects.Execute(workspace, Access().deadline);
  Q4T_CHECK(Ok(row) && Ok(work));
  // Install a separately named fixture whose last activity was a minute ago.
  const auto now = std::time(nullptr);
  const auto near = NewObjectId(ObjectKind::kContainer);
  metadata.id = near;
  metadata.operation = ObjectOperation::kPut;
  metadata.ttl_seconds = 0;
  metadata.created_at = now - 60;
  metadata.data = *row.value.Find("data");
  auto info = *metadata.data.Find("resource");
  Set(&info, "id", q4t::server::responses_detail::String(near));
  Set(&info, "created_at", Number(now - 60));
  Set(&info, "last_active_at", Number(now - 59));
  Set(&metadata.data, "resource", info);
  Set(&metadata.data, "workspace_expires_at", Number(now + 1));
  workspace.id = "workspace_" + near;
  workspace.operation = ObjectOperation::kPut;
  workspace.ttl_seconds = 0;
  workspace.created_at = now - 60;
  workspace.expires_at = now + 1;
  workspace.data = *work.value.Find("data");
  Set(&workspace.data, "container_id",
      q4t::server::responses_detail::String(near));
  std::array changes{metadata, workspace};
  Q4T_CHECK(Ok(objects.ExecuteBatch(changes, Access().deadline)));
  std::this_thread::sleep_until(
      std::chrono::system_clock::from_time_t(now + 1) + 50ms);
  const auto expired = "/v1/containers/" + near;
  auto snapshot = call("GET", expired);
  Q4T_CHECK(Ok(snapshot) && snapshot.value.GetString("status") == "expired" &&
            snapshot.value.GetInt("last_active_at") == now - 59);
  Q4T_CHECK(call("GET", expired + "/files").code == "container_expired");
  workspace.operation = ObjectOperation::kGet;
  Q4T_CHECK(objects.Execute(workspace, Access().deadline).http_status == 404);
  Q4T_CHECK(Ok(call("DELETE", expired)) && Ok(call("DELETE", url)));
  return true;
}

Q4T_TEST(hosted_python_workspace_keeps_file_identity_and_isolates_clients) {
  Fixture f;
  std::string id, file;
  {
    ObjectStore objects(f.options);
    auto created = HandleContainers(objects, Access(), "POST", "/v1/containers",
                                    R"({"name":"monthly-report"})");
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    auto first = ExecuteContainerPython(
        objects, Access(), id,
        "from pathlib import Path\nPath('answer.txt').write_text(str(17 + "
        "25))");
    Q4T_CHECK(Ok(first));
    const auto& files = first.value.GetArray("files")->array;
    Q4T_CHECK(files.size() == 1 && files[0].GetString("source") == "assistant");
    file = files[0].GetString("id");
    const auto& ref = first.value.GetArray("generated_files")->array[0];
    Q4T_CHECK(
        Ok(ExportAssistantOutputFile(objects, Access(), "msg_report", ref)));
    Q4T_CHECK(ExportAssistantOutputFile(objects, Access("client:other"),
                                        "msg_report", ref)
                  .http_status == 404);
    Q4T_CHECK(
        ExecuteContainerPython(objects, Access("client:other"), id, "print(42)")
            .http_status == 404);
  }
  ObjectStore objects(f.options);
  auto next = ExecuteContainerPython(
      objects, Access(), id,
      "from pathlib import Path\np=Path('/mnt/data/answer.txt')\n"
      "print(p.read_text())\np.write_text('43')");
  Q4T_CHECK(Ok(next));
  Q4T_CHECK(next.value.GetString("logs") == "42\n" &&
            next.value.GetArray("files")->array[0].GetString("id") == file);
  auto third = ExecuteContainerPython(
      objects, Access(), id,
      "from pathlib import "
      "Path\np=Path('answer.txt')\nprint(p.read_text())\np.unlink()");
  Q4T_CHECK(Ok(third) && third.value.GetString("logs") == "43\n");
  auto page = HandleContainers(objects, Access(), "GET",
                               "/v1/containers/" + id + "/files", "");
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.empty());
  const auto copy = AssistantOutputFileId("msg_report", file);
  BinaryAccess owner{Access().scope, Access().deadline, {}};
  BinaryRead pin;
  Files exported(objects);
  auto source = exported.Open(owner, copy, &pin);
  Q4T_CHECK(Ok(source) &&
            source.value.GetString("purpose") == "assistants_output");
  BinaryStore binary(objects);
  std::string result;
  Q4T_CHECK(Ok(binary.Read(owner, pin, 0, &result)) && result == "42");
  Q4T_CHECK(Ok(binary.Close(owner, &pin)));
  return true;
}
