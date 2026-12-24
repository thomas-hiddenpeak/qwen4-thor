#include "q4t/server/skill_worker.h"

#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <thread>

#include "q4t/server/files_http.h"

#include "../src/server/agent_environment_internal.h"
#include "../src/server/agent_session_tool.h"
#include "../src/server/object_protocol.h"
#include "q4t/io/base64.h"
#include "q4t/server/agent_environment.h"
#include "q4t/server/agent_environment_preparer.h"
#include "q4t/server/agent_session.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/files.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/containers.h"
#include "q4t/server/skills.h"
#include "q4t/server/state_cipher.h"

#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace std::chrono_literals;
BinaryAccess Access() {
  return {"client:skill", std::chrono::steady_clock::now() + 15s, {}};
}
SkillPackage Directory(std::string markdown) {
  SkillPackage request;
  request.files = {{"release-check/sKiLl.Md", std::move(markdown)},
                   {"release-check/材料.txt", std::string("log\0data", 8)}};
  return request;
}
const char* kManifest =
    "---\r\nname: release-check\r\ndescription: >-\r\n"
    "  Read the publication.\r\n  核对版本。\r\n"
    "metadata:\r\n  owner: operations\r\n---\r\n# Check\nRun the read-only "
    "query.\n";
bool Ok(const ObjectReply& reply) {
  if (!reply.ok())
    std::fprintf(stderr, "%s: %s\n", reply.code.c_str(), reply.message.c_str());
  return reply.ok();
}
}  // namespace

Q4T_TEST(
    skill_directory_zip_roundtrip_validates_folded_yaml_and_exact_file_bytes) {
  const auto source = Directory(kManifest);
  SkillPackage zipped;
  Q4T_CHECK(Ok(ProcessSkillPackage(source, false, Access(), &zipped)));
  Q4T_CHECK(zipped.name == "release-check" &&
            zipped.description == "Read the publication. 核对版本。");
  Q4T_CHECK(zipped.files.empty() && zipped.archive.starts_with("PK"));
  SkillPackage expanded;
  Q4T_CHECK(Ok(ProcessSkillPackage(zipped, true, Access(), &expanded)));
  Q4T_CHECK(expanded.name == zipped.name && expanded.archive == zipped.archive);
  Q4T_CHECK(expanded.files.size() == source.files.size());
  for (size_t i = 0; i < source.files.size(); ++i) {
    Q4T_CHECK(source.files[i].name == expanded.files[i].name);
    Q4T_CHECK(source.files[i].bytes == expanded.files[i].bytes);
  }
  return true;
}

Q4T_TEST(skill_manifest_preserves_text_tags_and_scalar_aliases_in_worker) {
  const std::pair<std::string, std::string> accepted[] = {
      {"name: release-check\ndescription: &d !!str yes # text\n"
       "metadata: {from: *d, empty: , other: 42, flag: false}\nlicense: *d",
       "yes"},
      {R"({"name":"release-check", "description":"A\n\u4e2d\U0001f642"})",
       "A\n中🙂"},
      {"? name\n: release-check\n? description\n: 'don''t\n  split this'",
       "don't split this"},
      {"name: release-check\ndescription: |2-\n  one\n  ---\n  two\n\n"
       "metadata:\n  '键': value\n  empty:\n",
       "one\n---\ntwo"},
      {"name: release-check\ndescription: >+\n  A\n\n  B\n    code\n  C\n",
       "A\nB\n  code\nC\n\n"},
      {"%YAML 1.2\n%TAG !q! tag:yaml.org,2002:\n--- # header\n"
       "name: release-check\ndescription: !q!str 123\n...",
       "123"},
      {"name: release-check\ndescription: &desc?hi\nlicense: *desc", "?hi"},
      {"? |-\n  name\n: release-check\ndescription: yes\nmetadata:\n"
       "  &a owner: *a\n  other: *a\n  ? abc\n    def\n  : value",
       "yes"},
      {"name: release-check\ndescription: ok\n  \t# comment\nmetadata: !!map\n"
       "  !!str first: one\n  ? |\n    second\n  : two",
       "ok"},
      {"name: release-check\ndescription: ok\n  \t\nlicense: MIT", "ok"},
      {"name: release-check\ndescription: yes\nmetadata:\n  x: &a\n"
       "  !!str y: *a\n  z: !!str\n  &b other: *b",
       "yes"},
      {"name: release-check\ndescription: " + std::string(1024, 'a'),
       std::string(1024, 'a')}};
  for (const auto& [header, description] : accepted) {
    SkillPackage result;
    Q4T_CHECK(Ok(ProcessSkillPackage(
        Directory("\xef\xbb\xbf---\n" + header + "\n---\n# Title\n"), false,
        Access(), &result)));
    Q4T_CHECK(result.name == "release-check" &&
              result.description == description);
  }
  return true;
}

Q4T_TEST(skill_manifest_rejects_non_strings_bad_aliases_and_extra_documents) {
  const std::string invalid[] = {
      "!!int 123", "!unknown use", "\"\\udfff\"", "\"\\U00110000\"",
      "x\x01y", "x\nmetadata: {a: b, 'a': c}", "x\nmetadata: {k: !!bool true}",
      "x\nmetadata: {k: [a]}", "x\nmetadata: {k: {n: value}}",
      "x\nmetadata: {k\n : value}", "x\nmetadata: {key:, v}",
      "x\nmetadata: &loop {self: *loop}", "*later\nlicense: &later hi",
      "&a x\nlicense: &a y", "&x *x", "yes\n--- # extra\nfoo: bar",
      "x\n... \nname: other", "x\nunknown: true", "x\n  bad: nested",
      "ok\nmetadata:\n  !!int 1: x", "ok\nmetadata:\n  !custom owner: x",
      "|3-\n   block\n  \t# comment",
      "x\nmetadata: {k: x}\nmetadata: {}", std::string(1025, 'a')};
  SkillPackage previous;
  previous.description = "unchanged";
  for (const auto& text : invalid) {
    auto request = Directory("---\nname: release-check\ndescription: " + text +
                             "\n---\n");
    const auto reply =
        ProcessSkillPackage(std::move(request), false, Access(), &previous);
    Q4T_CHECK(reply.http_status == 400 &&
              reply.code == "invalid_skill_manifest" &&
              previous.description == "unchanged" && previous.archive.empty());
  }
  return true;
}

Q4T_TEST(skill_manifest_and_member_conflicts_leave_previous_result_untouched) {
  SkillPackage result;
  result.name = "previous";
  for (
      const auto* bad :
      {"---\nname: other\ndescription: use\n---\n",
       "---\nname: release-check\nname: release-check\ndescription: use\n---\n",
       "---\nname: release-check\ndescription: [one,two]\n---\n",
       "---\nname: release-check\ndescription: use\nmetadata: [text]\n---\n"}) {
    auto fail = ProcessSkillPackage(Directory(bad), true, Access(), &result);
    Q4T_CHECK(fail.http_status == 400 &&
              fail.code == "invalid_skill_manifest" &&
              result.name == "previous");
  }
  for (const auto path :
       {"release-check/nested/SKILL.md", "second-root/data",
        "release-check/材料.txt/nested", "release-check/sKiLl.Md"}) {
    auto input = Directory(kManifest);
    input.files.push_back({path, "data"});
    auto fail = ProcessSkillPackage(std::move(input), false, Access(), &result);
    Q4T_CHECK(fail.http_status == 400 && result.name == "previous");
  }
  return true;
}

Q4T_TEST(skill_worker_rejects_mixed_sources_cancelled_and_truncated_inputs) {
  auto input = Directory(kManifest);
  SkillPackage output;
  auto access = Access();
  access.cancelled = [] { return true; };
  Q4T_CHECK(ProcessSkillPackage(input, false, access, &output).http_status ==
            499);
  input.archive = "PK";
  Q4T_CHECK(ProcessSkillPackage(input, false, Access(), &output).http_status ==
            400);
  input.files.clear();
  Q4T_CHECK(ProcessSkillPackage(input, true, Access(), &output).http_status ==
            400);
  Q4T_CHECK(output.name.empty() && output.archive.empty() &&
            output.files.empty());
  return true;
}

namespace {
using namespace q4t::server::object_detail;
ObjectStoreOptions SkillStoreOptions() {
  const auto* base = std::getenv("Q4T_TEST_OUTPUT_DIR");
  auto root = std::filesystem::absolute(base ? base : ".q4t-work/skill-cpu");
  std::filesystem::create_directories(root);
  auto directory = (root / "skill-XXXXXX").string();
  if (!mkdtemp(directory.data())) throw std::runtime_error("skill fixture");
  ObjectStoreOptions options;
  options.directory = directory + "/objects";
  options.restart_backoff_ms = 0;
  return options;
}
StateAccess Owner(std::string scope = "client:skill") {
  return {std::move(scope), std::chrono::steady_clock::now() + 15s, {}};
}
ObjectReply Request(ObjectStore& store, std::string_view method,
                    std::string_view path, const std::string& body = "") {
  return HandleSkills(store, Owner(), method, path, body);
}
ObjectReply Upload(ObjectStore& store, std::string_view path, std::string note,
                   bool make_default = false) {
  auto input = Directory("---\nname: release-check\ndescription: " + note +
                         "\n---\nRead the paired receipt.\n");
  input.files.back().bytes = note;
  SkillPackage parsed;
  auto result = ProcessSkillPackage(std::move(input), false, Access(), &parsed);
  if (!result.ok()) return result;
  return HandleSkills(store, Owner(), "POST", path, "", &parsed, make_default);
}
}  // namespace

Q4T_TEST(
    skill_registry_scopes_monotonic_versions_cursors_and_default_deletion) {
  ObjectStore store(SkillStoreOptions());
  const auto skill = Upload(store, "/v1/skills", "release one");
  Q4T_CHECK(Ok(skill));
  const auto root = "/v1/skills/" + skill.value.GetString("id");
  const auto versions = root + "/versions";
  const auto second = Upload(store, versions, "release two");
  Q4T_CHECK(Ok(second) && second.value.GetString("version") == "2" &&
            second.value.GetString("id").starts_with("skillver_"));
  Q4T_CHECK(Request(store, "GET", versions + "/0").http_status == 400);
  Q4T_CHECK(Request(store, "POST", root, R"({"default_version":"abc"})")
                .http_status == 400);
  Q4T_CHECK(
      Request(store, "GET", "/v1/skills?after=skill_missing").http_status ==
      404);
  Q4T_CHECK(
      Request(store, "GET", versions + "?after=skillver_missing").http_status ==
      404);
  auto sibling = Upload(store, "/v1/skills", "sibling");
  Q4T_CHECK(Ok(sibling));
  auto sibling_versions =
      Request(store, "GET",
              "/v1/skills/" + sibling.value.GetString("id") + "/versions");
  Q4T_CHECK(Ok(sibling_versions));
  Q4T_CHECK(Request(store, "GET",
                    versions + "?after=" +
                        sibling_versions.value.GetString("first_id"))
                .http_status == 400);
  auto info = Request(store, "GET", root);
  Q4T_CHECK(Ok(info) && info.value.GetString("default_version") == "1" &&
            info.value.GetString("latest_version") == "2");
  for (const auto& path : {std::string("/v1/skills"), versions}) {
    auto page = Request(store, "GET", path + "?limit=0");
    Q4T_CHECK(Ok(page) && page.value.GetArray("data")->array.empty() &&
              page.value.Find("first_id")->IsNull() &&
              page.value.GetBool("has_more"));
    Q4T_CHECK(Request(store, "GET", path + "?limit=0.5").http_status == 400);
  }
  const auto page = Request(store, "GET", versions + "?limit=1&order=asc");
  Q4T_CHECK(Ok(page) && page.value.GetBool("has_more"));
  auto after = Request(
      store, "GET",
      versions + "?limit=1&order=asc&after=" + page.value.GetString("last_id"));
  Q4T_CHECK(Ok(after) &&
            after.value.GetString("first_id") == second.value.GetString("id") &&
            !after.value.GetBool("has_more"));
  Q4T_CHECK(Request(store, "DELETE", versions + "/1").http_status == 400);
  Q4T_CHECK(
      HandleSkills(store, Owner("client:other"), "GET", versions + "/2", "")
          .http_status == 404);
  Q4T_CHECK(Ok(Request(store, "POST", root, R"({"default_version":"2"})")));
  Q4T_CHECK(Ok(Request(store, "DELETE", versions + "/1")));
  auto third = Upload(store, versions, "release three", true);
  Q4T_CHECK(Ok(third) && third.value.GetString("version") == "3");
  Q4T_CHECK(Ok(Request(store, "POST", root, R"({"default_version":"2"})")));
  Q4T_CHECK(Ok(Request(store, "DELETE", versions + "/3")));
  Q4T_CHECK(Request(store, "GET", root).value.GetString("latest_version") ==
            "2");
  auto fourth = Upload(store, versions, "release four");
  Q4T_CHECK(Ok(fourth) && fourth.value.GetString("version") == "4");
  Q4T_CHECK(Ok(Request(store, "DELETE", versions + "/4")));
  Q4T_CHECK(Ok(Request(store, "DELETE", versions + "/2")));
  Q4T_CHECK(Request(store, "GET", root).http_status == 404);
  return true;
}

Q4T_TEST(environment_template_validates_inline_skill_before_commit) {
  ObjectStore store(SkillStoreOptions());
  SkillPackage package;
  Q4T_CHECK(Ok(ProcessSkillPackage(Directory(kManifest), false, Access(),
                                   &package)));
  std::string encoded;
  Q4T_CHECK(q4t::io::EncodeBase64(package.archive, 1 << 20, &encoded));
  const auto source = Object({{"type", String("base64")},
                              {"media_type", String("application/zip")},
                              {"data", String(encoded)}});
  const auto skill = Object({{"type", String("inline")},
                             {"name", String(package.name)},
                             {"description", String(package.description)},
                             {"source", source}});
  const auto write = [&](std::string_view path, Json item,
                         const StateAccess& access) {
    auto config = Object({{"skills", Array({std::move(item)})}});
    return HandleEnvironmentTemplate(store, "POST", path, OutputJson(config),
                                     access);
  };
  auto created = write(kEnvironmentTemplatesPath, skill, Owner());
  Q4T_CHECK(Ok(created) && created.http_status == 201);
  const auto path = std::string(kEnvironmentTemplatesPath) + "/" +
                    created.value.GetString("id");
  const auto& public_skill = created.value.GetArray("skills")->array.front();
  Q4T_CHECK(!public_skill.Has("source") &&
            public_skill.GetString("name") == package.name &&
            public_skill.GetString("description") == package.description);

  for (const auto* field : {"source", "name", "description"}) {
    auto altered = skill;
    if (std::string_view(field) == "source") {
      Set(&Field(altered, "source"), "data", String("cmVjb3Jk"));
    } else {
      Set(&altered, field, String("different"));
    }
    for (const auto target :
         {kEnvironmentTemplatesPath, std::string_view(path)}) {
      const auto bad = write(target, altered, Owner());
      const auto param = std::string("skills[0].") + field;
      Q4T_CHECK(bad.http_status == 400 &&
                bad.value.GetString("param") == param);
    }
    auto hidden = write(path, altered, Owner("client:other"));
    Q4T_CHECK(hidden.http_status == 404);
    auto saved = HandleEnvironmentTemplate(store, "GET", path, "", Owner());
    Q4T_CHECK(Ok(saved) &&
              OutputJson(saved.value) == OutputJson(created.value));
  }
  auto list = HandleEnvironmentTemplate(store, "GET", kEnvironmentTemplatesPath,
                                        "", Owner());
  Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.size() == 1);
  auto clear = HandleEnvironmentTemplate(store, "POST", path,
                                         R"({"skills":[]})", Owner());
  Q4T_CHECK(Ok(clear) && clear.value.GetArray("skills")->array.empty());
  return true;
}

Q4T_TEST(hosted_skill_snapshot_keeps_exact_bytes_and_version_after_deletion) {
  const auto options = SkillStoreOptions();
  std::string workspace;
  std::string body;
  std::string random_bytes(kBinaryChunkBytes + 16384, '\0');
  uint32_t state = 0x42b7e31u;
  for (char& byte : random_bytes) {
    state ^= state << 13;
    state ^= state >> 17;
    state ^= state << 5;
    byte = static_cast<char>(state);
  }
  const auto path = std::string(kHostedEnvironmentsPath);
  {
    ObjectStore db(options);
    const auto first = Upload(db, "/v1/skills", "read release one");
    Q4T_CHECK(Ok(first));
    const auto id = first.value.GetString("id");
    const auto skill_url = "/v1/skills/" + id;
    Q4T_CHECK(Ok(Upload(db, skill_url + "/versions", "read release two")));
    const auto ref =
        Object({{"type", String("skill_reference")}, {"skill_id", String(id)}});
    auto latest = ref;
    Set(&latest, "version", String("latest"));
    SkillPackage bundle;
    auto directory = Directory(kManifest);
    directory.files.back().bytes = random_bytes;
    Q4T_CHECK(Ok(
        ProcessSkillPackage(std::move(directory), false, Access(), &bundle)));
    Q4T_CHECK(bundle.archive.size() > kBinaryChunkBytes);
    std::string encoded;
    Q4T_CHECK(q4t::io::EncodeBase64(bundle.archive, 2 << 20, &encoded));
    const auto inlined =
        Object({{"type", String("inline")},
                {"name", String(bundle.name)},
                {"description", String(bundle.description)},
                {"source", Object({{"type", String("base64")},
                                   {"media_type", String("application/zip")},
                                   {"data", String(encoded)}})}});
    const auto environment =
        Object({{"type", String("openai_hosted")},
                {"skills", Array({inlined, ref, latest})}});
    body = OutputJson(Object({{"environment", environment}}));
    const auto created = HandleHostedEnvironment(db, "POST", path, body,
                                                 Owner(), "frozen-release");
    Q4T_CHECK(Ok(created) && created.http_status == 201);
    workspace = created.value.GetString("id");
    const auto& skills = created.value.GetArray("skills")->array;
    Q4T_CHECK(skills.size() == 3 && !skills[0].Has("source"));
    Q4T_CHECK(skills[1].GetString("version") == "1" &&
              skills[2].GetString("version") == "2");
    Q4T_CHECK(Ok(Request(db, "POST", skill_url, R"({"default_version":"2"})")));
    Q4T_CHECK(Ok(Request(db, "DELETE", skill_url)));
  }
  ObjectStore reopened(options);
  auto replay = HandleHostedEnvironment(reopened, "POST", path, body, Owner(),
                                        "frozen-release");
  Q4T_CHECK(Ok(replay) && replay.value.GetString("id") == workspace);
  const std::array<std::string, 3> expected{random_bytes, "read release one",
                                            "read release two"};
  for (size_t i = 0; i < expected.size(); ++i) {
    SkillPackage expanded;
    Q4T_CHECK(Ok(environment_detail::ReadHostedSkill(reopened, Owner(),
                                                     workspace, i, &expanded)));
    Q4T_CHECK(expanded.name == "release-check" && expanded.files.size() == 2);
    Q4T_CHECK(expanded.files[1].name == "release-check/材料.txt" &&
              expanded.files[1].bytes == expected[i]);
  }
  SkillPackage denied;
  Q4T_CHECK(environment_detail::ReadHostedSkill(reopened, Owner("client:other"),
                                                workspace, 0, &denied)
                .http_status == 404);
  Q4T_CHECK(environment_detail::ReadHostedSkill(reopened, Owner(), workspace,
                                                expected.size(), &denied)
                .http_status == 404);
  Q4T_CHECK(denied.archive.empty() && denied.files.empty());
  return true;
}

Q4T_TEST(pending_workspace_keeps_its_skill_through_preparation_and_restart) {
  const auto options = SkillStoreOptions();
  const auto root = std::string(kHostedEnvironmentsPath);
  std::string workspace;
  {
    ObjectStore db(options);
    auto skill = Upload(db, "/v1/skills", "inspect release from disk");
    Q4T_CHECK(Ok(skill));
    const auto id = skill.value.GetString("id");
    const auto ref =
        Object({{"type", String("skill_reference")}, {"skill_id", String(id)}});
    FileUpload file(db, Access(), "multipart/form-data; boundary=f");
    auto fed = file.Feed(
        "--f\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\n"
        "user_data\r\n--f\r\nContent-Disposition: form-data; name=\"file\";"
        " filename=\"release\"\r\n\r\n628\n\r\n--f--\r\n",
        Access().deadline);
    Q4T_CHECK(Ok(fed));
    auto published = file.Finish();
    Q4T_CHECK(Ok(published));
    auto item = Object({{"type", String("file_id")},
                        {"file_id", *published.value.Find("id")},
                        {"path", String("/workspace/a")}});
    auto second = item;
    Set(&second, "path", String("/workspace/b"));
    const auto env = Object({{"type", String("openai_hosted")},
                             {"skills", Array({ref})},
                             {"files", Array({item, second})}});
    const auto pending = HandleHostedEnvironment(
        db, "POST", root, OutputJson(Object({{"environment", env}})), Owner(),
        "", true);
    Q4T_CHECK(Ok(pending) && pending.value.GetString("status") == "pending");
    workspace = pending.value.GetString("id");
    Q4T_CHECK(pending.value.GetArray("skills")->array[0].GetString("version") ==
              "1");
    SkillPackage bytes;
    Q4T_CHECK(
        environment_detail::ReadHostedSkill(db, Owner(), workspace, 0, &bytes)
            .http_status == 409);
    Q4T_CHECK(Ok(Request(db, "DELETE", "/v1/skills/" + id)));
    Q4T_CHECK(Ok(Files(db).Erase(Access(), published.value.GetString("id"))));
  }
  ObjectStore reopened(options);
  Q4T_CHECK(Ok(CompleteEnvironmentPreparation(reopened, Owner(), workspace)));
  const auto current = HandleHostedEnvironment(
      reopened, "GET", root + "/" + workspace, "", Owner(), "");
  Q4T_CHECK(Ok(current) && current.value.GetString("status") == "ready");
  Q4T_CHECK(current.value.GetArray("files")->array.size() == 2);
  SkillPackage bytes;
  Q4T_CHECK(Ok(environment_detail::ReadHostedSkill(reopened, Owner(), workspace,
                                                   0, &bytes)));
  Q4T_CHECK(bytes.description == "inspect release from disk" &&
            bytes.files.back().bytes == bytes.description);
  return true;
}

Q4T_TEST(hosted_skill_reader_dispatch_uses_workspace_bytes_and_shared_budget) {
  ObjectStore db(SkillStoreOptions());
  auto first = Upload(db, "/v1/skills", "release revision 628");
  Q4T_CHECK(Ok(first));
  SkillPackage bundle;
  Q4T_CHECK(
      Ok(ProcessSkillPackage(Directory(kManifest), false, Access(), &bundle)));
  std::string encoded;
  Q4T_CHECK(q4t::io::EncodeBase64(bundle.archive, 1 << 20, &encoded));
  auto skill =
      Object({{"type", String("inline")},
              {"name", String(bundle.name)},
              {"description", String(bundle.description)},
              {"source", Object({{"type", String("base64")},
                                 {"media_type", String("application/zip")},
                                 {"data", String(encoded)}})}});
  auto ref = Object({{"type", String("skill_reference")},
                     {"skill_id", *first.value.Find("id")}});
  auto external = Object(
      {{"type", String("function")},
       {"name", String("read_skill_file")},
       {"description", String("Client-owned release workflow")},
       {"parameters",
        Object({{"type", String("object")}, {"properties", Object()}})}});
  auto request = Object(
      {{"agent",
        Object({{"model", String("cpu")}, {"tools", Array({external})}})},
       {"environment", Object({{"type", String("openai_hosted")},
                               {"skills", Array({ref, skill})}})},
       {"input", String("Read the release record from the installed skill.")}});
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  ResponsesExecution run(db);
  auto now = std::time(nullptr);
  auto start =
      PrepareAgentSessionExecution(db, request, config, Owner(), now, run);
  Q4T_CHECK(Ok(start) && run.HasNativeTools());
  const auto session = start.value.GetString("id");
  const auto& tools =
      run.Generation().generation_request.GetArray("tools")->array;
  Q4T_CHECK(tools.size() == 2);
  Q4T_CHECK(tools[0].Find("function")->GetString("name") == "read_skill_file");
  const auto& reader = *tools[1].Find("function");
  const auto name = reader.GetString("name");
  Q4T_CHECK(name == "read_skill_file_2" &&
            reader.GetString("description").find("release-check") !=
                std::string::npos);
  run.BindBackgroundControl(
      std::make_shared<RequestControl>(run.Id(), "", Owner().deadline));
  std::string wire;
  Q4T_CHECK(Ok(run.Begin(&wire)) && Ok(run.StartRunning(&wire)));
  Q4T_CHECK(
      Ok(Request(db, "DELETE", "/v1/skills/" + first.value.GetString("id"))));
  ResponseDelta call;
  call.kind = ResponseDelta::Kind::kTool;
  call.call = {0, "call_read", name, R"({"skill":0,"path":"材料.txt"})"};
  Q4T_CHECK(run.Append(call, "null", &wire) && run.PendingSessionTools() &&
            !run.PendingAutomations() && wire.empty());
  const auto private_like =
      Object({{"type", String("function_call")},
              {"id", String("agentskill_example")},
              {"name", String("read_skill_file_backup")}});
  Q4T_CHECK(!agent_detail::IsManagedSessionToolItem(private_like));
  int wakeups = 0;
  bool output = false;
  auto executed = run.RunSessionTools(
      1, config, false, [&] { ++wakeups; },
      [&](const std::string& event) {
        output = event.find("function_call_output") != std::string::npos;
        return true;
      });
  Q4T_CHECK(Ok(executed) && output && wakeups == 0 &&
            !run.PendingSessionTools());
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(2, config, {}, &next)));
  Q4T_CHECK(OutputJson(next.generation_request).find("release revision 628") !=
            std::string::npos);
  // The actual continuation still sees the skill result. Separately exercise
  // the normal exhausted-budget planner with both names present.
  auto declared = reader;
  Set(&declared, "type", String("function"));
  const auto selected = Object({{"model", String("cpu")},
                                {"input", String("Check release")},
                                {"tools", Array({external, declared})}});
  ChatPlanError error;
  ResponsesEnvelope envelope;
  Q4T_CHECK(ParseResponsesEnvelope(selected, config, &envelope, &error));
  envelope.session_skill_reader = 2;
  envelope.native_tools_exhausted = true;
  ResponsesGenerationPlan exhausted;
  Q4T_CHECK(PrepareResponsesGeneration(envelope, *selected.Find("input"),
                                       config, &exhausted, &error));
  const auto& available = exhausted.generation_request.GetArray("tools")->array;
  Q4T_CHECK(available.size() == 1 &&
            available.front().Find("function")->GetString("name") ==
                "read_skill_file");
  ResponseDelta answer;
  answer.kind = ResponseDelta::Kind::kContent;
  answer.text = "628";
  Q4T_CHECK(run.Append(answer, "null", &wire));
  Q4T_CHECK(Ok(run.Finish(false, 0, {8, 0, 3, 0}, now, &wire)));
  AgentSessionView view;
  Q4T_CHECK(Ok(ReadAgentSessionTurn(db, session, "", Owner(), &view)));
  Q4T_CHECK(view.session.GetString("status") == "idle" &&
            view.items.array.size() == 4);
  Json result;
  Q4T_CHECK(q4t::io::ParseJson(view.items.array[2].GetString("output"), &result,
                               true));
  Q4T_CHECK(result.GetString("content") == "release revision 628" &&
            result.GetString("encoding") == "utf-8");
  const auto read = [&](Json args) {
    return agent_detail::ReadSkillFile(db, Owner(), session, args);
  };
  const auto list = read(Object({{"skill", Number(1)},
                                 {"action", String("list")},
                                 {"limit", Number(1)}}));
  Q4T_CHECK(Ok(list) && list.value.GetInt("next_offset") == 1);
  const auto manifest = read(Object({{"skill", Number(1)}}));
  Q4T_CHECK(Ok(manifest) && manifest.value.GetString("content") == kManifest);
  auto bytes = Object({{"skill", Number(1)}, {"path", String("材料.txt")}});
  const auto binary = read(bytes);
  Q4T_CHECK(Ok(binary) && binary.value.GetString("encoding") == "base64" &&
            binary.value.GetString("content") == "bG9nAGRhdGE=");
  Set(&bytes, "offset", Number(4));
  Set(&bytes, "limit", Number(2));
  const auto page = read(bytes);
  Q4T_CHECK(Ok(page) && page.value.GetString("content") == "da" &&
            page.value.GetInt("next_offset") == 6);
  Set(&bytes, "offset", Number(99));
  Q4T_CHECK(read(bytes).http_status == 400);
  Set(&bytes, "offset", Number(0));
  Set(&bytes, "path", String("../unrelated"));
  Q4T_CHECK(read(bytes).http_status == 404);
  Q4T_CHECK(
      agent_detail::ReadSkillFile(db, Owner("client:other"), session, bytes)
          .http_status == 404);
  AgentEventCursor cursor;
  Json events;
  bool settled = false;
  Q4T_CHECK(Ok(ReplayAgentSessionEvents(db, session, Owner(), &cursor, &events,
                                        &settled)) &&
            settled);
  size_t calls = 0, outputs = 0;
  for (const auto& event : events.array) {
    const auto* item = event.Find("item");
    if (!item || item->GetString("call_id") != "call_read") continue;
    if (item->GetString("type") == "function_call") ++calls;
    if (item->GetString("type") == "function_call_output") ++outputs;
  }
  Q4T_CHECK(calls == 1 && outputs == 1);
  return true;
}

Q4T_TEST(container_skill_mount_survives_source_deletion_and_owner_restart) {
  const auto options = SkillStoreOptions();
  std::string container;
  {
    ObjectStore store(options);
    auto first = Upload(store, "/v1/skills", "production receipt one");
    Q4T_CHECK(Ok(first));
    const auto skill = first.value.GetString("id");
    const auto url = "/v1/skills/" + skill;
    Q4T_CHECK(Ok(Upload(store, url + "/versions", "production receipt two")));
    auto ref = Object(
        {{"type", String("skill_reference")}, {"skill_id", String(skill)}});
    auto latest = ref;
    Set(&latest, "version", String("latest"));
    SkillPackage bundle;
    Q4T_CHECK(Ok(
        ProcessSkillPackage(Directory(kManifest), false, Access(), &bundle)));
    std::string encoded;
    Q4T_CHECK(q4t::io::EncodeBase64(bundle.archive, 1 << 20, &encoded));
    const auto inlined =
        Object({{"type", String("inline")},
                {"name", String("local-check")},
                {"description", String("inline receipt")},
                {"source", Object({{"type", String("base64")},
                                   {"media_type", String("application/zip")},
                                   {"data", String(encoded)}})}});
    auto spec = Object({{"name", String("versioned-receipts")},
                        {"skills", Array({ref, latest, inlined})}});
    auto denied = HandleContainers(store, Owner("client:other"), "POST",
                                   "/v1/containers", OutputJson(spec));
    Q4T_CHECK(denied.http_status == 404);
    auto bad = ref;
    Set(&bad, "skill_id", String("skill_missing"));
    auto partial = spec;
    Set(&partial, "skills", Array({inlined, bad}));
    Q4T_CHECK(HandleContainers(store, Owner(), "POST", "/v1/containers",
                               OutputJson(partial))
                  .http_status == 404);
    auto list = HandleContainers(store, Owner(), "GET", "/v1/containers", "");
    Q4T_CHECK(Ok(list) && list.value.GetArray("data")->array.empty());
    auto made = HandleContainers(store, Owner(), "POST", "/v1/containers",
                                 OutputJson(spec));
    Q4T_CHECK(Ok(made));
    container = made.value.GetString("id");
    Q4T_CHECK(Ok(Request(store, "DELETE", url)));
  }
  ObjectStore store(options);
  std::vector<FilePackageEntry> files;
  Q4T_CHECK(
      ReadContainerSkillFiles(store, Owner("client:other"), container, &files)
          .http_status == 404);
  Q4T_CHECK(Ok(ReadContainerSkillFiles(store, Owner(), container, &files)));
  Q4T_CHECK(files.size() == 6 && files[1].bytes == "production receipt one" &&
            files[3].bytes == "production receipt two" &&
            files[5].bytes == std::string("log\0data", 8));
  Q4T_CHECK(files[1].name != files[3].name && files[3].name != files[5].name);
  Q4T_CHECK(Ok(HandleContainers(store, Owner(), "DELETE",
                                "/v1/containers/" + container, "")));
  Q4T_CHECK(
      ReadContainerSkillFiles(store, Owner(), container, &files).http_status ==
      404);
  return true;
}

Q4T_TEST(skill_content_http_serves_zip_and_base64_across_binary_chunks) {
  ObjectStore store(SkillStoreOptions());
  BinaryStore binary(store);
  BinaryStage stage;
  Q4T_CHECK(Ok(binary.Begin(Access(), kBinaryChunkBytes + 9, 3600, &stage)));
  const std::vector<std::string> pieces = {
      std::string(kBinaryChunkBytes, '\xfa'), "X", "Y", "ABCD"};
  std::string bytes;
  for (const auto& piece : pieces) {
    Q4T_CHECK(Ok(binary.Append(Access(), &stage, piece)));
    bytes += piece;
  }
  ObjectRequest file;
  file.kind = ObjectKind::kFile;
  file.operation = ObjectOperation::kPut;
  file.id = NewObjectId(file.kind);
  file.scope = Access().scope;
  file.ttl_seconds = 0;
  file.data = Object({{"format", String("q4t.file.v1")},
                      {"file", Object({{"id", String(file.id)}})}});
  Q4T_CHECK(Ok(binary.Publish(Access(), &stage, file)));
  std::string base64;
  Q4T_CHECK(q4t::io::EncodeBase64(bytes, 2 * kBinaryChunkBytes, &base64));
  for (const auto* mime : {"application/zip", "application/json"}) {
    BinaryRead read;
    Q4T_CHECK(Ok(binary.Open(Access(), file.kind, file.id, 3600, &read)));
    std::array<int, 2> fds{};
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, fds.data()) ==
              0);
    std::jthread writer([&] {
      SendPinnedBinary(fds[0], binary, Access(), read, mime);
      shutdown(fds[0], SHUT_WR);
    });
    std::string received;
    std::array<char, 65536> buf{};
    for (;;) {
      const auto count = recv(fds[1], buf.data(), buf.size(), 0);
      if (count <= 0) break;
      received.append(buf.data(), count);
    }
    writer.join();
    close(fds[0]);
    close(fds[1]);
    const auto end = received.find("\r\n\r\n");
    const std::string expected = std::string_view(mime) == "application/json"
                                     ? '"' + base64 + '"'
                                     : bytes;
    Q4T_CHECK(read.closed && end != received.npos &&
              received.starts_with("HTTP/1.1 200"));
    Q4T_CHECK(received.find("Content-Type: " + std::string(mime) + "\r\n") <
              end);
    Q4T_CHECK(received.find("Content-Length: " +
                            std::to_string(expected.size()) + "\r\n") < end);
    Q4T_CHECK(received.substr(end + 4) == expected);
  }
  return true;
}

Q4T_TEST(container_legacy_skill_options_bind_once_and_preserve_domain_secrets) {
  ObjectStore store(SkillStoreOptions());
  auto skill = Upload(store, "/v1/skills", "record before migration");
  Q4T_CHECK(Ok(skill));
  const auto skill_id = skill.value.GetString("id");
  auto made = HandleContainers(store, Owner(), "POST", "/v1/containers",
                               R"({"name":"existing"})");
  Q4T_CHECK(Ok(made));
  const auto id = made.value.GetString("id");
  ObjectRequest workspace;
  workspace.kind = ObjectKind::kToolRun;
  workspace.scope = Owner().scope;
  workspace.id = "workspace_" + id;
  auto current = store.Execute(workspace, Owner().deadline);
  Q4T_CHECK(Ok(current));
  auto old =
      Object({{"skills", Array({Object({{"type", String("skill_reference")},
                                        {"skill_id", String(skill_id)}})})},
              {"domain_secrets",
               Array({Object({{"value", String("opaque-legacy-fixture")}})})}});
  StateCipher cipher(store);
  const StateCipherBinding binding{"q4t-containers", id, "execution-options",
                                   id};
  std::string sealed;
  Q4T_CHECK(Ok(cipher.Seal(OutputJson(old), binding, Owner(), &sealed)));
  workspace.operation = ObjectOperation::kPut;
  workspace.data = *current.value.Find("data");
  std::erase_if(workspace.data.object, [](const auto& field) {
    return field.first == "mounted_skills";
  });
  Set(&workspace.data, "execution_options", String(sealed));
  workspace.expected_revision = current.value.GetInt("revision");
  workspace.created_at = current.value.GetInt("created_at");
  workspace.expires_at = current.value.GetInt("expires_at");
  Q4T_CHECK(Ok(store.Execute(workspace, Owner().deadline)));
  std::vector<FilePackageEntry> files;
  Q4T_CHECK(Ok(ReadContainerSkillFiles(store, Owner(), id, &files)));
  Q4T_CHECK(files.size() == 2 &&
            files.back().bytes == "record before migration");
  Q4T_CHECK(Ok(Request(store, "DELETE", "/v1/skills/" + skill_id)));
  files.clear();
  Q4T_CHECK(Ok(ReadContainerSkillFiles(store, Owner(), id, &files)) &&
            files.size() == 2);
  workspace.operation = ObjectOperation::kGet;
  auto migrated = store.Execute(workspace, Owner().deadline);
  Q4T_CHECK(Ok(migrated));
  const auto* data = migrated.value.Find("data");
  Q4T_CHECK(data->GetArray("mounted_skills")->array.size() == 1);
  Q4T_CHECK(OutputJson(*data).find("opaque-legacy-fixture") ==
            std::string::npos);
  std::string retained;
  Q4T_CHECK(Ok(cipher.Open(data->GetString("execution_options"), binding,
                           Owner(), &retained)));
  Q4T_CHECK(retained == OutputJson(Object({{"domain_secrets",
                                            *old.Find("domain_secrets")}})));
  return true;
}
