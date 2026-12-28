#include "q4t/server/conversation_state.h"

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <thread>

#include "../src/server/responses_json.h"
#include "q4t/server/auxiliary_resources.h"
#include "q4t/server/conversation_api.h"
#include "q4t/server/responses_web_search.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/http_response.h"
#include "q4t/server/grammar_process.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/responses_item_shape.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
namespace fs = std::filesystem;
Json Parse(const std::string& text) {
  Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("fixture JSON");
  return value;
}
Json String(std::string text) {
  Json value;
  value.type = Json::Type::kString;
  value.str = std::move(text);
  return value;
}
void Set(Json* value, std::string name, Json item) {
  for (auto& [key, current] : value->object) {
    if (key == name) {
      current = std::move(item);
      return;
    }
  }
  value->object.emplace_back(std::move(name), std::move(item));
}
Json Items(std::initializer_list<std::string> ids) {
  auto items = Parse("[]");
  for (const auto& id : ids) {
    auto item = Parse(R"({"type":"message","role":"user","status":"completed",
                          "content":[{"type":"input_text","text":"hello"}]})");
    Set(&item, "id", String(id));
    items.array.push_back(std::move(item));
  }
  return items;
}
StateAccess Access(std::string scope = "client:a") {
  return {std::move(scope), Clock::now() + 5s, {}};
}
bool Ok(const ObjectReply& reply) {
  if (!reply.ok())
    std::fprintf(stderr, "%s: %s\n", reply.code.c_str(), reply.message.c_str());
  return reply.ok();
}
struct Fixture {
  fs::path directory;
  ObjectStoreOptions options;
  Fixture() {
    const auto* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    const auto root =
        fs::absolute(output ? output : ".q4t-work/conversations-host");
    fs::create_directories(root);
    auto name = (root / "conversation-XXXXXX").string();
    if (!mkdtemp(name.data())) throw std::runtime_error("fixture directory");
    directory = name;
    options.directory = (directory / "store").string();
    options.restart_backoff_ms = 0;
  }
};
ObjectReply ItemRecord(ObjectStore& store, std::string id) {
  ObjectRequest request;
  request.kind = ObjectKind::kConversationItem;
  request.scope = "client:a";
  request.id = std::move(id);
  return store.Execute(request, Clock::now() + 5s);
}
}  // namespace

namespace {
bool LostCreationReceipt(bool keyed) {
  ObjectWorkerEntryForTesting("--q4t-object-worker-commit-pause");
  ScopeExit reset([] { ObjectWorkerEntryForTesting({}); });
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  const auto journal = fs::path(f.options.directory) / ".q4t-transaction";
  auto interrupted = Access();
  bool journal_seen = false;
  interrupted.cancelled = [&] {
    journal_seen = fs::exists(journal);
    return journal_seen;
  };
  // The worker pauses after publishing its transaction. Cancel only once that
  // decision exists, without imposing a tiny I/O timeout on later recovery.
  const auto created = keyed
      ? HandleConversationRequest(objects, "POST", "/v1/conversations", "{}",
                                  interrupted, nullptr, nullptr, false,
                                  "lost-before-ack")
      : states.Create(Json(), Parse("[]"), interrupted);
  const auto cleanup_deadline = Clock::now() + 2s;
  while (Clock::now() < cleanup_deadline) {
    detail::PollIsolatedWorkers(IsolatedWorkerDomain::kObjects);
    const auto health = objects.Health();
    if (!health.pending && health.workers_reaped == health.workers_started)
      break;
    std::this_thread::sleep_for(1ms);
  }
  const auto interrupted_health = objects.Health();
  Q4T_CHECK(!interrupted_health.pending &&
            interrupted_health.workers_started == 1 &&
            interrupted_health.workers_reaped == 1);
  Q4T_CHECK(journal_seen && created.code == "object_cancelled" &&
            created.commit_unknown);
  const auto id = created.value.GetString("id");
  Q4T_CHECK(!id.empty());
  const auto error = Parse(detail::ErrorJson(
      created.http_status, created.ClientMessage(), created.ClientCode()));
  Q4T_CHECK(error.Find("error")->GetString("code") == "object_commit_unknown");
  Q4T_CHECK(error.Find("error")->GetString("message").find(id) !=
            std::string::npos);
  const auto confirmed = states.Retrieve(id, Access());
  Q4T_CHECK(Ok(confirmed) && confirmed.value.GetString("id") == id);
  if (keyed) {
    const auto retry = HandleConversationRequest(
        objects, "POST", "/v1/conversations", "{}", Access(), nullptr,
        nullptr, true, "lost-before-ack");
    Q4T_CHECK(Ok(retry) &&
              OutputJson(retry.value) == OutputJson(confirmed.value));
  }
  Q4T_CHECK(!fs::exists(journal) && objects.Health().workers_started == 2);
  return true;
}
}  // namespace

Q4T_TEST(conversation_state_unknown_create_exposes_retrievable_identity) {
  return LostCreationReceipt(false);
}

Q4T_TEST(conversation_keyed_create_recovers_after_journal_commit_interruption) {
  return LostCreationReceipt(true);
}

Q4T_TEST(conversation_state_crud_restart_and_item_retention) {
  Fixture f;
  std::string id;
  {
    ObjectStore objects(f.options);
    ConversationState states(objects);
    auto created = states.Create(Parse(R"({"topic":"project"})"),
                                 Items({"msg_1", "msg_2"}), Access());
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    Q4T_CHECK(created.value.GetString("object") == "conversation");
    Q4T_CHECK(Ok(states.Update(id, Parse(R"({"topic":"updated"})"), Access())));
    Q4T_CHECK(ItemRecord(objects, "msg_1").value.GetInt("expires_at", -1) == 0);
  }
  ObjectStore objects(f.options);
  ConversationState states(objects);
  auto restored = states.Retrieve(id, Access());
  Q4T_CHECK(Ok(restored));
  Q4T_CHECK(restored.value.Find("metadata")->GetString("topic") == "updated");
  auto page = states.ListItems(id, {}, Access());
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 2);
  Q4T_CHECK(page.value.GetString("first_id") == "msg_2");
  Q4T_CHECK(Ok(states.Update(id, Json(), Access())));
  Q4T_CHECK(
      states.Retrieve(id, Access()).value.Find("metadata")->object.empty());
  auto erased = states.Erase(id, Access());
  Q4T_CHECK(Ok(erased) && erased.value.GetBool("deleted"));
  Q4T_CHECK(erased.value.GetString("object") == "conversation.deleted");
  Q4T_CHECK(states.Retrieve(id, Access()).http_status == 404);
  Q4T_CHECK(Ok(ItemRecord(objects, "msg_1")));
  Q4T_CHECK(Ok(ItemRecord(objects, "msg_2")));
  return true;
}

Q4T_TEST(conversation_state_item_identity_ignores_json_object_field_order) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState state(objects);
  auto items = Items({"msg_shared"});
  const auto original = state.Create(Json(), items, Access());
  Q4T_CHECK(Ok(original));
  auto reordered = Parse(R"([{"content":[{"text":"hello","type":"input_text"}],
    "status":"completed","id":"msg_shared","role":"user","type":"message"}])");
  const auto shared = state.Create(Json(), reordered, Access());
  Q4T_CHECK(Ok(shared));
  Q4T_CHECK(shared.value.GetString("id") != original.value.GetString("id"));
  const auto saved = ItemRecord(objects, "msg_shared");
  Q4T_CHECK(Ok(saved) && saved.value.GetInt("revision") == 2);
  Set(&reordered.array[0], "role", String("assistant"));
  Q4T_CHECK(state.Create(Json(), reordered, Access()).code ==
            "item_identity_conflict");
  Q4T_CHECK(ItemRecord(objects, "msg_shared").value.GetInt("revision") == 2);
  return true;
}

Q4T_TEST(conversation_state_pending_tool_and_later_result) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  auto call = Parse(R"([{"type":"function_call","id":"fc_query",
    "call_id":"call_query","name":"lookup","arguments":"{",
    "status":"in_progress"}])");
  auto created = states.Create(Json(), call, Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  auto result = Parse(R"([{"type":"function_call_output","id":"fco_query",
    "call_id":"call_query","output":"source","status":"completed"}])");
  auto appended = states.Append(id, result, {}, Access());
  Q4T_CHECK(Ok(appended) &&
            appended.value.GetString("first_id") == "fco_query");
  Q4T_CHECK(!appended.value.GetBool("has_more"));
  ItemViewOptions options;
  options.descending = false;
  auto page = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 2);
  Q4T_CHECK(page.value.GetArray("data")->array[0].GetString("arguments") ==
            "{");
  Q4T_CHECK(page.value.GetArray("data")->array[1].GetString("output") ==
            "source");
  // State storage does not pretend that incomplete arguments are executable.
  return true;
}

Q4T_TEST(conversation_state_client_and_membership_isolation) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  auto first = states.Create(Json(), Items({"msg_1"}), Access());
  auto second = states.Create(Json(), Items({"msg_2"}), Access());
  Q4T_CHECK(Ok(first) && Ok(second));
  const auto id = first.value.GetString("id");
  Q4T_CHECK(states.Retrieve(id, Access("client:b")).http_status == 404);
  Q4T_CHECK(states.Update(id, Json(), Access("client:b")).http_status == 404);
  Q4T_CHECK(states.Erase(id, Access("client:b")).http_status == 404);
  Q4T_CHECK(states.ListItems(id, {}, Access("client:b")).http_status == 404);
  Q4T_CHECK(
      states.Append(id, Items({"msg_3"}), {}, Access("client:b")).http_status ==
      404);
  Q4T_CHECK(states.RetrieveItem(id, "msg_2", {}, Access()).http_status == 404);
  Q4T_CHECK(states.EraseItem(id, "msg_2", Access()).http_status == 404);
  ItemViewOptions options;
  options.after = "msg_2";
  Q4T_CHECK(states.ListItems(id, options, Access()).http_status == 400);
  Q4T_CHECK(ItemRecord(objects, "msg_3").http_status == 404);
  return true;
}

Q4T_TEST(conversation_state_ordered_pagination_and_membership_delete) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  auto created =
      states.Create(Json(), Items({"msg_z", "msg_a", "msg_m"}), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  ItemViewOptions options;
  options.limit = 2;
  auto page = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(page) && page.value.GetString("first_id") == "msg_m");
  Q4T_CHECK(page.value.GetString("last_id") == "msg_a" &&
            page.value.GetBool("has_more"));
  options.after = "msg_a";
  page = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(page) && page.value.GetString("first_id") == "msg_z");
  Q4T_CHECK(!page.value.GetBool("has_more"));
  options.descending = false;
  options.after = "msg_z";
  page = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(page) && page.value.GetString("first_id") == "msg_a");
  Q4T_CHECK(page.value.GetString("last_id") == "msg_m");
  options.after = "msg_m";
  page = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.empty());
  Q4T_CHECK(page.value.GetString("first_id").empty() &&
            !page.value.GetBool("has_more"));
  auto removed = states.EraseItem(id, "msg_a", Access());
  Q4T_CHECK(Ok(removed) && removed.value.GetString("object") == "conversation");
  Q4T_CHECK(states.RetrieveItem(id, "msg_a", {}, Access()).http_status == 404);
  Q4T_CHECK(Ok(ItemRecord(objects, "msg_a")));
  Q4T_CHECK(
      states.ListItems(id, {}, Access()).value.GetArray("data")->array.size() ==
      2);
  return true;
}

Q4T_TEST(conversation_state_invalid_and_conflicting_items_are_atomic) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  auto created = states.Create(Json(), Items({"msg_1"}), Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  auto invalid = Items({"msg_2", "msg_3"});
  Set(&invalid.array[1], "extra", String("invalid"));
  Q4T_CHECK(states.Append(id, invalid, {}, Access()).http_status == 400);
  Q4T_CHECK(ItemRecord(objects, "msg_2").http_status == 404);
  Q4T_CHECK(states.Append(id, Items({"msg_1"}), {}, Access()).http_status ==
            409);
  auto conflict = Items({"msg_1"});
  Set(&conflict.array[0], "role", String("developer"));
  Q4T_CHECK(states.Create(Json(), conflict, Access()).http_status == 409);
  Q4T_CHECK(
      states.ListItems(id, {}, Access()).value.GetArray("data")->array.size() ==
      1);
  auto too_many = Items({});
  for (int i = 0; i < 21; ++i)
    too_many.array.push_back(Items({"msg_" + std::to_string(i)}).array[0]);
  Q4T_CHECK(states.Append(id, too_many, {}, Access()).http_status == 400);
  return true;
}

Q4T_TEST(conversation_state_quota_cannot_publish_partial_conversation) {
  Fixture f;
  f.options.max_client_objects = 2;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  Q4T_CHECK(states.Create(Json(), Items({"msg_1", "msg_2"}), Access()).code ==
            "object_quota_exceeded");
  Q4T_CHECK(ItemRecord(objects, "msg_1").http_status == 404);
  ObjectRequest list;
  list.operation = ObjectOperation::kList;
  list.kind = ObjectKind::kConversation;
  list.scope = "client:a";
  auto existing = objects.Execute(list, Clock::now() + 5s);
  Q4T_CHECK(Ok(existing) && existing.value.GetArray("data")->array.empty());
  Q4T_CHECK(Ok(states.Create(Json(), Items({"msg_1"}), Access())));
  return true;
}

Q4T_TEST(conversation_approval_target_projects_legacy_and_checks_conflicts) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  const auto legacy = Parse(R"([{"type":"mcp_approval_response","id":"decision1",
    "approval_request_id":"approval1","approve":false}])");
  auto created = states.Create(Json(), legacy, Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  auto read = states.RetrieveItem(id, "decision1", {}, Access());
  Q4T_CHECK(Ok(read) && read.value.GetString("request_id") == "approval1" &&
            read.value.GetString("approval_request_id") == "approval1" &&
            !read.value.GetBool("approve", true));
  Q4T_CHECK(Ok(CompareStoredItem(legacy.array[0], read.value)));
  Q4T_CHECK(Ok(CompareStoredItem(read.value, legacy.array[0])));
  auto changed = read.value;
  Set(&changed, "approve", Parse("true"));
  Q4T_CHECK(!CompareStoredItem(legacy.array[0], changed).ok());
  changed = read.value;
  Set(&changed, "request_id", String("other"));
  Q4T_CHECK(!CompareStoredItem(legacy.array[0], changed).ok());
  const auto stored = ItemRecord(objects, "decision1");
  Q4T_CHECK(Ok(stored) &&
            !stored.value.Find("data")->Find("item")->Has("request_id"));

  auto explicit_target = Parse(R"([{"type":"mcp_approval_response",
    "id":"decision2","approval_request_id":"approval2","request_id":"approval2",
    "approve":true}])");
  auto added = states.Append(id, explicit_target, {}, Access());
  Q4T_CHECK(Ok(added));
  auto mismatch = Parse(R"([{"type":"mcp_approval_response","id":"decision3",
    "approval_request_id":"approval3","request_id":"other","approve":true}])");
  auto rejected = states.Append(id, mismatch, {}, Access());
  Q4T_CHECK(rejected.http_status == 400 &&
            rejected.value.GetString("param") == "items[0].request_id");
  auto invalid = Parse(R"({"type":"mcp_approval_response","request_id":"solo",
    "approve":true})");
  ChatPlanError error;
  Q4T_CHECK(!ValidateResponsesItemShape(invalid, ResponsesItemShape::kInput,
                                        &error, "input[0]"));
  Q4T_CHECK(states.ListItems(id, {}, Access()).value.GetArray("data")
                ->array.size() == 2);
  Q4T_CHECK(states.RetrieveItem(id, "decision1", {}, Access("client:b"))
                .http_status == 404);
  return true;
}

Q4T_TEST(conversation_state_include_projection_preserves_full_history) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  auto items = Parse(R"([{"type":"reasoning","id":"rs_1","summary":[],
    "encrypted_content":"opaque"},{"type":"message","id":"msg_1",
    "role":"user","status":"completed","content":[{"type":"input_image",
    "detail":"auto","image_url":"data:image/png;base64,AQ=="}]}])");
  auto created = states.Create(Json(), items, Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  auto projected = states.RetrieveItem(id, "rs_1", {}, Access());
  Q4T_CHECK(Ok(projected) &&
            projected.value.Find("encrypted_content")->IsNull());
  projected = states.RetrieveItem(id, "msg_1", {}, Access());
  Q4T_CHECK(Ok(projected) && projected.value.GetArray("content")
                                 ->array[0]
                                 .Find("image_url")
                                 ->IsNull());
  ItemViewOptions options;
  options.include = {"reasoning.encrypted_content",
                     "message.input_image.image_url"};
  Q4T_CHECK(states.RetrieveItem(id, "rs_1", options, Access())
                .value.GetString("encrypted_content") == "opaque");
  Q4T_CHECK(ItemRecord(objects, "msg_1")
                .value.Find("data")
                ->Find("item")
                ->GetArray("content")
                ->array[0]
                .GetString("image_url") == "data:image/png;base64,AQ==");
  ResponsesEnvelope envelope;
  envelope.request = Parse("{}");
  envelope.conversation_id = id;
  ResponseStatePlan plan;
  ResponsesState responses(objects);
  Q4T_CHECK(Ok(responses.Resolve(envelope, Access(), &plan)));
  Q4T_CHECK(plan.history.array[0].GetString("encrypted_content") == "opaque");
  return true;
}

Q4T_TEST(conversation_state_omitted_page_matches_explicit_defaults) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  ConversationState states(objects);
  auto items = Items({});
  for (int i = 0; i < 20; ++i)
    items.array.push_back(Items({"msg_" + std::to_string(i)}).array.front());
  const auto conversation = states.Create(Json(), items, Access());
  Q4T_CHECK(Ok(conversation));
  const auto id = conversation.value.GetString("id");
  Q4T_CHECK(Ok(states.Append(id, Items({"msg_20"}), {}, Access())));
  ItemViewOptions options;
  ChatPlanError error;
  Q4T_CHECK(ParseItemViewOptions(Parse("{}"), &options, &error));
  const auto omitted = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(omitted) && omitted.value.GetBool("has_more"));
  Q4T_CHECK(omitted.value.GetArray("data")->array.size() == 20);
  Q4T_CHECK(omitted.value.GetString("first_id") == "msg_20");
  Q4T_CHECK(ParseItemViewOptions(Parse(R"({"limit":20,"order":"desc"})"),
                                 &options, &error));
  const auto explicit_page = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(explicit_page));
  Q4T_CHECK(OutputJson(omitted.value) == OutputJson(explicit_page.value));
  Q4T_CHECK(ParseItemViewOptions(Parse(R"({"limit":1,"order":"asc"})"),
                                 &options, &error));
  const auto first = states.ListItems(id, options, Access());
  Q4T_CHECK(Ok(first) && first.value.GetString("first_id") == "msg_0");
  return true;
}

Q4T_TEST(conversation_state_metadata_and_query_contract) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState states(objects);
  auto metadata = Parse("{}");
  std::string key, value;
  for (int i = 0; i < 64; ++i) key += "键";
  for (int i = 0; i < 512; ++i) value += "值";
  Set(&metadata, key, String(value));
  Q4T_CHECK(Ok(states.Create(metadata, Items({}), Access())));
  Set(&metadata, key, String(value + "值"));
  Q4T_CHECK(states.Create(metadata, Items({}), Access()).http_status == 400);
  Q4T_CHECK(
      states.Create(Parse(R"({"a":1})"), Items({}), Access()).http_status ==
      400);
  ItemViewOptions options;
  ChatPlanError error;
  Q4T_CHECK(ParseItemViewOptions(
      Parse(
          R"({"limit":2,"order":"asc","include":["file_search_call.results"]})"),
      &options, &error));
  Q4T_CHECK(options.limit == 2 && !options.descending &&
            options.include.size() == 1);
  Q4T_CHECK(
      ParseItemViewOptions(Parse(R"({"include":["reasoning.encrypted_content",
                           "reasoning.encrypted_content"]})"),
                           &options, &error));
  Q4T_CHECK(options.include.size() == 1 &&
            options.include[0] == "reasoning.encrypted_content");
  for (const auto* text :
       {R"({"limit":0})", R"({"limit":101})", R"({"limit":2.5})",
        R"({"limit":"2"})", R"({"order":"wrong"})", R"({"after":"../x"})",
        R"({"include":["wrong"]})",
        R"({"include":["reasoning.encrypted_content",null]})",
        R"({"before":"msg_1"})"})
    Q4T_CHECK(!ParseItemViewOptions(Parse(text), &options, &error));
  Q4T_CHECK(
      !ParseItemViewOptions(Parse(R"({"limit":2})"), &options, &error, false));
  return true;
}

Q4T_TEST(conversation_state_resolves_all_declared_input_variants) {
  Fixture f;
  const auto path = fs::path(__FILE__).parent_path() /
                    "fixtures/responses_items/sdk_vectors.json";
  std::ifstream source(path);
  Q4T_CHECK(source.good());
  auto fixture = Parse(std::string{std::istreambuf_iterator<char>(source), {}});
  size_t resolved = 0, conversation_shapes = 0;
  for (const auto& vector : fixture.GetArray("vectors")->array) {
    if (vector.GetString("shape") != "input_item" ||
        !vector.GetBool("positive"))
      continue;
    const auto& input = *vector.Find("input");
    if (input.GetString("type") == "item_reference" ||
        (!input.Has("role") && input.GetString("type").empty()))
      continue;
    ObjectStore objects(f.options);
    ResponsesState responses(objects);
    auto items = Parse("[]");
    items.array.push_back(input);
    if (input.GetString("type") == "compaction") {
      // The SDK vector's arbitrary string proves shape only. Runtime state
      // also requires our opaque identity envelope; cryptographic validation
      // remains in generation, not this shape-resolution test.
      Q4T_CHECK(responses.ResolveItems(items, Access()).code ==
                "invalid_encrypted_content");
      Set(&items.array[0], "encrypted_content",
          String("q4tc1:item_compaction_fixture:q4t1:shape-only"));
    }
    if (input.GetString("type") == "computer_call_output") {
      // The SDK allows a projected screenshot without its source. Submitting
      // it as new input requires a URL or file ID.
      const auto missing = responses.ResolveItems(items, Access());
      Q4T_CHECK(missing.http_status == 400 &&
                missing.code == "invalid_request" &&
                missing.value.GetString("param") == "input[0].output");
      auto screenshot = *input.Find("output");
      Set(&screenshot, "image_url",
          String("data:image/png;base64,"
                 "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nG"
                 "NgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC"));
      Set(&items.array[0], "output", std::move(screenshot));
    }
    auto canonical = responses.ResolveItems(items, Access());
    Q4T_CHECK(Ok(canonical) && canonical.value.array.size() == 1);
    // Explicit computer actions and projected results resolve their stored
    // identities in the caller's scope.
    const auto type = input.GetString("type");
    const auto* outputs = input.Find("outputs");
    const bool lookup =
        !input.GetString("id").empty() &&
        (type == "computer_call" || type == "local_shell_call_output" ||
         (type == "function_call_output" && !input.Has("call_id")) ||
         (type == "code_interpreter_call" && (!outputs || outputs->IsNull())));
    Q4T_CHECK(objects.Health().workers_started == (lookup ? 1u : 0u));
    ++resolved;
    const auto& item = canonical.value.array.front();
    Q4T_CHECK(!item.GetString("id").empty());
    // This is an executor command, not a ConversationItem. The generation
    // integration must execute compaction before publishing its resulting item.
    if (item.GetString("type") == "compaction_trigger") continue;
    ChatPlanError error;
    const auto projected =
        ProjectStoredItem(item, {}, StoredItemView::kConversation);
    const bool custom = item.GetString("type") == "custom_tool_call" ||
                        item.GetString("type") == "custom_tool_call_output";
    // Stored custom Item variants retain status; Conversation uses the SDK's
    // base variant. Check both contracts instead of treating the private
    // lifecycle as an extra public field.
    if (custom) {
      Q4T_CHECK(item.GetString("status") == "completed");
      Q4T_CHECK(!projected.Has("status") && !projected.Has("created_by"));
      Q4T_CHECK(ProjectStoredItem(item, {}, StoredItemView::kInputList)
                    .GetString("status") == "completed");
    }
    const auto status = ValidateResponsesItemShape(
        custom ? projected : item, ResponsesItemShape::kConversation, &error);
    if (!status)
      std::fprintf(stderr, "%s: %s %s\n", vector.GetString("name").c_str(),
                   error.param.c_str(), status.message().c_str());
    Q4T_CHECK(status);
    Q4T_CHECK(ValidateResponsesItemShape(
        projected, ResponsesItemShape::kConversation, &error));
    ++conversation_shapes;
  }
  Q4T_CHECK(resolved == 32 && conversation_shapes == 31);
  return true;
}

Q4T_TEST(conversation_state_resolves_python_logs_only_for_the_item_owner) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesState responses(objects);
  ConversationState conversations(objects);
  auto full = Parse(R"json([{"type":"code_interpreter_call","id":"external_item",
    "container_id":"cntr_project","code":"print(7)","status":"completed",
    "outputs":[{"type":"logs","logs":"7"}]}])json");

  // A complete explicit input needs no stored item or worker.
  const auto complete = responses.ResolveItems(full, Access());
  Q4T_CHECK(Ok(complete) && objects.Health().workers_started == 0);
  Q4T_CHECK(Ok(conversations.Create(Json(), full, Access())));

  auto projected = full;
  Set(&projected.array[0], "outputs", Json());
  const auto owner = responses.ResolveItems(projected, Access());
  Q4T_CHECK(Ok(owner) && OutputJson(owner.value) == OutputJson(complete.value));

  const auto foreign = responses.ResolveItems(projected, Access("client:b"));
  Q4T_CHECK(Ok(foreign) && foreign.value.array.size() == 1);
  Q4T_CHECK(foreign.value.array[0].Find("outputs") &&
            foreign.value.array[0].Find("outputs")->IsNull());

  Set(&projected.array[0], "code", String("print(8)"));
  Q4T_CHECK(responses.ResolveItems(projected, Access()).code ==
            "item_identity_conflict");
  return true;
}

Q4T_TEST(conversation_state_optional_reference_discriminator_and_scope) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState conversations(objects);
  ResponsesState responses(objects);
  Q4T_CHECK(Ok(conversations.Create(Json(), Items({"msg_1"}), Access())));
  for (const auto* text :
       {R"([{"id":"msg_1"}])", R"([{"id":"msg_1","type":null}])",
        R"([{"id":"msg_1","type":"item_reference"}])"}) {
    auto result = responses.ResolveItems(Parse(text), Access());
    Q4T_CHECK(Ok(result) &&
              result.value.array[0].GetString("type") == "message");
    Q4T_CHECK(
        responses.ResolveItems(Parse(text), Access("client:b")).http_status ==
        404);
  }
  auto call = responses.ResolveItems(Parse(R"([{"type":"function_call_output",
    "id":null,"call_id":"call_1","output":"{}"}])"),
                                     Access());
  Q4T_CHECK(Ok(call) && !call.value.array[0].GetString("id").empty());
  Q4T_CHECK(call.value.array[0].GetString("status") == "completed");
  return true;
}

Q4T_TEST(conversation_state_rejects_bad_input_before_reference_io) {
  Fixture f;
  f.options.directory = "/unconfigured/not-opened";
  ObjectStore objects(f.options);
  ResponsesState responses(objects);
  auto bad = Parse(R"([{"id":"msg_1"},{"type":"function_call",
    "call_id":"call_1","arguments":"{}"}])");
  auto result = responses.ResolveItems(bad, Access());
  Q4T_CHECK(result.http_status == 400);
  Q4T_CHECK(objects.Health().workers_started == 0);
  auto triggers = Parse(R"([{"type":"compaction_trigger"},
    {"role":"user","content":"next"}])");
  Q4T_CHECK(responses.ResolveItems(triggers, Access()).http_status == 400);
  Q4T_CHECK(objects.Health().workers_started == 0);
  return true;
}

Q4T_TEST(conversation_state_response_cannot_duplicate_membership) {
  Fixture f;
  ObjectStore objects(f.options);
  ConversationState conversations(objects);
  ResponsesState responses(objects);
  auto created = conversations.Create(Json(), Items({"msg_1"}), Access());
  Q4T_CHECK(Ok(created));
  ResponsesEnvelope envelope;
  envelope.request = Parse(R"({"input":[{"id":"msg_1"}]})");
  envelope.conversation_id = created.value.GetString("id");
  ResponseStatePlan plan;
  Q4T_CHECK(Ok(responses.Resolve(envelope, Access(), &plan)));
  auto snapshot = Parse(R"({"status":"in_progress","output":[]})");
  Set(&snapshot, "id", String(plan.id));
  Q4T_CHECK(Ok(responses.Begin(snapshot, Access(), &plan)));
  Set(&snapshot, "status", String("completed"));
  Q4T_CHECK(
      responses.Finish(snapshot, Parse("[]"), Access(), &plan).http_status ==
      409);
  Q4T_CHECK(responses.Retrieve(plan.id, Access()).value.GetString("status") ==
            "in_progress");
  Q4T_CHECK(conversations.ListItems(envelope.conversation_id, {}, Access())
                .value.GetArray("data")
                ->array.size() == 1);
  Set(&snapshot, "status", String("failed"));
  Q4T_CHECK(Ok(responses.Finish(snapshot, Parse("[]"), Access(), &plan)));
  return true;
}

Q4T_TEST(conversation_state_screenshot_absence_and_include_contract) {
  Fixture f;
  ObjectStore objects(f.options);
  ResponsesState responses(objects);
  ConversationState conversations(objects);
  const auto input =
      Parse(R"([{"type":"computer_call_output","call_id":"call_1",
    "id":null,"acknowledged_safety_checks":null,"output":{
    "type":"computer_screenshot","image_url":"data:image/png;base64,AQ=="}}])");
  auto resolved = responses.ResolveItems(input, Access());
  Q4T_CHECK(Ok(resolved));
  const auto& item = resolved.value.array[0];
  Q4T_CHECK(!item.Has("acknowledged_safety_checks"));
  Q4T_CHECK(!item.Find("output")->Has("file_id"));
  Q4T_CHECK(!item.Find("output")->Has("detail"));
  auto created = conversations.Create(Json(), resolved.value, Access());
  Q4T_CHECK(Ok(created));
  const auto id = created.value.GetString("id");
  auto hidden =
      conversations.RetrieveItem(id, item.GetString("id"), {}, Access());
  Q4T_CHECK(Ok(hidden) && !hidden.value.Find("output")->Has("image_url"));
  ChatPlanError error;
  Q4T_CHECK(ValidateResponsesItemShape(
      hidden.value, ResponsesItemShape::kConversation, &error));
  ItemViewOptions options;
  options.include = {"computer_call_output.output.image_url"};
  auto full =
      conversations.RetrieveItem(id, item.GetString("id"), options, Access());
  Q4T_CHECK(Ok(full) && full.value.Find("output")->GetString("image_url") ==
                            "data:image/png;base64,AQ==");
  return true;
}

Q4T_TEST(conversation_state_large_item_survives_membership_shift_and_restart) {
  Fixture fixture;
  const std::string bytes(17ULL << 20, 'A');
  auto items = Items({"msg_small", "msg_large"});
  auto content = Parse(R"([{"type":"input_file","filename":"original.txt",
                            "file_data":""}])");
  Set(&content.array[0], "file_data", String(bytes));
  Set(&items.array[1], "content", content);
  std::string id;
  {
    ObjectStore objects(fixture.options);
    ConversationState states(objects);
    auto access = Access();
    access.deadline = Clock::now() + 30s;
    const auto created = states.Create(Json(), items, access);
    Q4T_CHECK(Ok(created));
    id = created.value.GetString("id");
    Q4T_CHECK(Ok(states.EraseItem(id, "msg_small", access)));
    Q4T_CHECK(Ok(states.Update(id, Parse(R"({"phase":"shifted"})"), access)));
  }
  ObjectStore objects(fixture.options);
  ConversationState states(objects);
  auto access = Access();
  access.deadline = Clock::now() + 30s;
  const auto page = states.ListItems(id, {}, access);
  Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.size() == 1);
  const auto& item = page.value.GetArray("data")->array[0];
  Q4T_CHECK(item.GetString("id") == "msg_large" &&
            item.GetArray("content")->array[0].GetString("file_data") == bytes);
  Q4T_CHECK(OutputJson(page.value).find("_q4t_application_payload") ==
            std::string::npos);
  Q4T_CHECK(Ok(states.Erase(id, access)));
  // Independently stored item remains usable by Responses after its parent
  // conversation has gone; membership deletion does not rewrite history.
  ResponsesState responses(objects);
  const auto resolved = responses.ResolveItems(
      Parse(R"([{"type":"item_reference","id":"msg_large"}])"), access);
  Q4T_CHECK(Ok(resolved) && resolved.value.array.size() == 1 &&
            resolved.value.array[0].GetArray("content")->array[0].GetString(
                "file_data") == bytes);
  return true;
}

Q4T_TEST(conversation_item_reads_keep_the_claim_until_the_http_owner_exits) {
  Fixture f;
  ObjectStore store(f.options);
  auto items = Items({"msg_a", "msg_b", "msg_c"});
  auto parts = Parse("[]");
  parts.array.assign(175, Parse(R"({"type":"input_text","text":"x"})"));
  Set(&items.array[1], "content", std::move(parts));
  auto created = ConversationState(store).Create(Json(), items, Access());
  Q4T_CHECK(Ok(created));
  const auto path =
      "/v1/conversations/" + created.value.GetString("id") + "/items";
  static thread_local uint64_t available;
  available = 0;
  OptionalMemoryBudget budget(
      [](uint64_t bytes) { return bytes <= available; });
  auto read = [&](const std::string& suffix, OptionalMemoryLease& lease,
                  StateAccess access = Access()) {
    return HandleConversationRequest(store, "GET", path + suffix, "", access,
                                     nullptr, &lease);
  };
  OptionalMemoryLease denied(budget);
  auto small = read("?limit=1", denied);
  Q4T_CHECK(Ok(small) && small.value.GetString("last_id") == "msg_c" &&
            small.value.GetBool("has_more"));
  Q4T_CHECK(read("?after=missing", denied).http_status == 400);
  Q4T_CHECK(read("/missing", denied).http_status == 404);
  Q4T_CHECK(read("/msg_b", denied, Access("client:b")).http_status == 404);
  Q4T_CHECK(read("", denied, Access("client:b")).http_status == 404);
  for (const auto* suffix : {"/msg_b", "?order=asc&after=msg_a&limit=1",
                             "?after=msg_c&limit=1", ""}) {
    auto result = read(suffix, denied);
    Q4T_CHECK(result.http_status == 503 && result.value.IsNull() &&
              !result.commit_unknown && !budget.Used() &&
              result.code == "conversation_read_memory_exhausted");
  }
  std::string wire;
  {
    available = 1ULL << 30;
    OptionalMemoryLease active(budget);
    const auto held = read("/msg_b", active);
    Q4T_CHECK(Ok(held) && budget.Used() > 65536);
    const auto reserved = budget.Used();
    wire = OutputJson(held.value);
    Q4T_CHECK(wire.size() < 65536);
    available = OptionalMemoryBudget::kMargin + reserved;
    Q4T_CHECK(read("/msg_b", denied).http_status == 503);
    Q4T_CHECK(Ok(read("?limit=1&order=asc", denied)));
    Q4T_CHECK(budget.Used() == reserved);
  }
  Q4T_CHECK(!budget.Used());
  {
    OptionalMemoryLease retry(budget);
    auto result = read("/msg_b", retry);
    Q4T_CHECK(Ok(result) && OutputJson(result.value) == wire && budget.Used());
  }
  Q4T_CHECK(!budget.Used());
  return true;
}

Q4T_TEST(conversation_page_charges_the_combined_selected_items) {
  Fixture f;
  ObjectStore store(f.options);
  ConversationState states(store);
  auto items = Items({"msg_first", "msg_last"});
  for (auto& item : items.array) {
    auto parts = Parse("[]");
    parts.array.assign(90, Parse(R"({"type":"input_text","text":"a"})"));
    Set(&item, "content", std::move(parts));
  }
  auto created = states.Create(Json(), items, Access());
  Q4T_CHECK(Ok(created));
  auto id = created.value.GetString("id");
  OptionalMemoryBudget budget([](uint64_t) { return false; });
  OptionalMemoryLease denied(budget);
  for (bool descending : {false, true}) {
    ItemViewOptions view;
    view.descending = descending;
    auto page = [&] { return states.ListItems(id, view, Access(), &denied); };
    Q4T_CHECK(page().code == "conversation_read_memory_exhausted");
    view.limit = 1;
    auto first = page();
    Q4T_CHECK(Ok(first) && first.value.GetBool("has_more"));
    view.after = first.value.GetString("last_id");
    auto last = page();
    Q4T_CHECK(Ok(last) && !last.value.GetBool("has_more") &&
              last.value.GetString("last_id") != view.after);
    view.after = last.value.GetString("last_id");
    auto empty = page();
    Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty() &&
              !budget.Used());
  }
  return true;
}

Q4T_TEST(conversation_reads_charge_web_image_expansion_only_when_selected) {
  using responses_detail::Field;
  Fixture f;
  ObjectStore store(f.options);
  ConversationState states(store);
  auto items = Parse(R"([{"type":"web_search_call","id":"ws_test",
       "status":"completed","action":{"type":"search","query":"test"}}])");
  auto created = states.Create(Json(), items, Access());
  Q4T_CHECK(Ok(created));
  auto id = created.value.GetString("id");
  ObjectRequest request;
  request.kind = ObjectKind::kConversation;
  request.scope = Access().scope;
  request.id = id;
  auto row = store.Execute(request, Clock::now() + 5s);
  Q4T_CHECK(Ok(row));
  request.operation = ObjectOperation::kPut;
  request.expected_revision = row.value.GetInt("revision");
  request.data = *row.value.Find("data");
  WebExecutionResult web;
  auto& source = web.sources.emplace_back();
  source.url = "https://example.invalid/" + std::string(1200, 'x');
  source.source_sha256 = std::string(64, 'a');
  web.context = Parse(R"({"results":[{"images":[]}]})");
  auto& result = Field(web.context, "results").array.front();
  Field(result, "url") = String(source.url);
  Field(result, "source_sha256") = String(source.source_sha256);
  Field(result, "images")
      .array.assign(60, Parse(R"({"url":"https://example.invalid/image"})"));
  Q4T_CHECK(Ok(BindWebContext(items.array[0], web,
                              &Field(request.data, "web_content"))));
  Q4T_CHECK(OutputJson(request.data).size() < 65536);
  Q4T_CHECK(Ok(store.Execute(request, Clock::now() + 5s)));
  OptionalMemoryBudget budget([](uint64_t) { return false; });
  OptionalMemoryLease denied(budget);
  ItemViewOptions view;
  auto get = [&] {
    return states.RetrieveItem(id, "ws_test", view, Access(), &denied);
  };
  Q4T_CHECK(Ok(get()) && Ok(states.ListItems(id, view, Access(), &denied)));
  view.include.emplace_back("web_search_call.results");
  Q4T_CHECK(get().code == "conversation_read_memory_exhausted");
  Q4T_CHECK(states.ListItems(id, view, Access(), &denied).http_status == 503);
  auto shown = states.RetrieveItem(id, "ws_test", view, Access());
  Q4T_CHECK(Ok(shown) && OutputJson(shown.value).size() > 65536);

  // Importing the item into a different conversation discovers the image
  // context only after resolving its independently stored bindings.
  ObjectRequest imported;
  imported.kind = ObjectKind::kConversationItem;
  imported.scope = Access().scope;
  imported.id = "ws_test";
  auto saved = store.Execute(imported, Access().deadline);
  Q4T_CHECK(Ok(saved));
  imported.operation = ObjectOperation::kPut;
  imported.expected_revision = saved.value.GetInt("revision");
  imported.data = *saved.value.Find("data");
  Field(imported.data, "web_content") = *request.data.Find("web_content");
  Q4T_CHECK(Ok(store.Execute(imported, Access().deadline)));
  ConversationState guarded(store, &denied);
  auto other = guarded.Create(Json(), Parse("[]"), Access());
  Q4T_CHECK(Ok(other));
  const auto to = other.value.GetString("id");
  auto refusal = guarded.Append(to, items, view, Access());
  Q4T_CHECK(refusal.code == "conversation_write_memory_exhausted" &&
            !budget.Used());
  auto empty = states.ListItems(to, {}, Access());
  Q4T_CHECK(Ok(empty) && empty.value.GetArray("data")->array.empty());
  auto recovered = states.Append(to, items, view, Access());
  Q4T_CHECK(Ok(recovered) && OutputJson(recovered.value).size() > 65536);
  return true;
}
