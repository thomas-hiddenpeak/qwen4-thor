// Thor CPU observation of the production input count path and the issued BPE.
#include <chrono>
#include <cstdio>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>

#include "object_protocol.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/containers.h"
#include "q4t/server/responses_execution.h"
#include "q4t/server/responses_tokens.h"
#include "q4t/text/tokenizer.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using q4t::io::Json;

void Require(bool ok, const std::string& message) {
  if (!ok) throw std::runtime_error(message);
}
Json Container(ObjectStore& objects, const StateAccess& access,
               const char* method, const std::string& path,
               const std::string& body = "") {
  auto result = HandleContainers(objects, access, method, path, body);
  Require(result.ok(), result.code + " " + result.message);
  return result.value;
}
Json Measure(const Json& tool, const ChatPlanConfig& config,
             ObjectStore& objects, const StateAccess& access,
             q4t::text::Tokenizer& tokenizer) {
  auto request = Object({{"input", String("Read the project notes.")}});
  if (!tool.IsNull()) Set(&request, "tools", Array({tool}));
  ResponsesGenerationPlan plan;
  ResponsesEnvelope envelope;
  auto prepared = PrepareResponsesTokenCount(request, config, objects, access,
                                             &envelope, &plan);
  if (!prepared.ok())
    return Object({{"status", Number(prepared.http_status)},
                   {"code", String(prepared.code)},
                   {"param", String(prepared.value.GetString("param"))}});
  const auto& args = plan.chat.Request(plan.generation_request);
  std::vector<VisionItem> media;
  std::string prompt;
  ChatPlanError error;
  auto status = PrepareChatPrompt(
      args, plan.chat.constraints, &prompt, &media, &error.param, &error.code,
      nullptr, true, plan.chat.async_tool_call_ids,
      plan.chat.responses_tool_media, plan.chat.HeaderTools(),
      plan.chat.tool_call_formats, plan.chat.prepared_source_data,
      plan.chat.compress_images);
  Require(status.ok() && media.empty(), status.message());
  std::vector<uint32_t> tokens;
  ChatPromptBudget budget;
  status = EncodeChatPrompt(
      args, config, prompt,
      [&](std::string_view text, std::vector<uint32_t>* out) {
        return tokenizer.Encode(text, out);
      },
      &tokens, &budget, &error);
  Require(status.ok(), status.message());
  return Object({{"status", Number(200)},
                 {"response", ResponsesTokenCountJson(tokens.size())},
                 {"prompt", String(prompt)},
                 {"prompt_sha256", String(Digest(prompt))}});
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 3) return 2;
  try {
    std::unique_ptr<q4t::text::Tokenizer> tokenizer;
    auto loaded = q4t::text::Tokenizer::Load(argv[1], {}, &tokenizer);
    Require(loaded.ok(), loaded.message());
    ObjectStoreOptions settings;
    settings.directory = argv[2];
    ObjectStore objects(settings);
    const auto deadline =
        std::chrono::steady_clock::now() + std::chrono::seconds(40);
    StateAccess owner{"client:shell-count-a", deadline, {}};
    StateAccess other{"client:shell-count-b", deadline, {}};
    auto created = Container(objects, owner, "POST", "/v1/containers",
                             R"({"name":"count-sentinel"})");
    const auto path = "/v1/containers/" + created.GetString("id");
    const auto before = Container(objects, owner, "GET", "/v1/containers");
    const auto owned = Container(objects, owner, "GET", path);
    const auto empty = Container(objects, other, "GET", "/v1/containers");
    auto tool = [](Json env) {
      return Object(
          {{"type", String("shell")}, {"environment", std::move(env)}});
    };
    const auto reference =
        tool(Object({{"type", String("container_reference")},
                     {"container_id", *created.Find("id")}}));
    ChatPlanConfig config;
    config.count_input_only = true;
    config.structured = true;
    config.model = "qwen4_exp";
    auto cases = Object();
    auto count = [&](const char* name, Json spec, const StateAccess& access) {
      Set(&cases, name, Measure(spec, config, objects, access, *tokenizer));
    };
    count("plain", {}, owner);
    count("omitted", Object({{"type", String("shell")}}), owner);
    count("null", tool({}), owner);
    count("auto", tool(Object({{"type", String("container_auto")}})), owner);
    count("owned_reference", reference, owner);
    count("foreign_reference", reference, other);
    count("unknown_reference",
          tool(Object({{"type", String("container_reference")},
                       {"container_id", String("cntr_does_not_exist")}})),
          other);
    count("local", tool(Object({{"type", String("local")}})), owner);
    count("invalid", tool(Object({{"type", String("container_reference")}})),
          owner);
    const auto foreign = HandleContainers(objects, other, "GET", path, "");
    auto out = Object(
        {{"cases", std::move(cases)},
         {"foreign_workspace_status", Number(foreign.http_status)},
         {"owner_before", before},
         {"owner_after", Container(objects, owner, "GET", "/v1/containers")},
         {"resource_before", owned},
         {"resource_after", Container(objects, owner, "GET", path)},
         {"foreign_before", empty},
         {"foreign_after",
          Container(objects, other, "GET", "/v1/containers")}});
    std::cout << OutputJson(out) << '\n';
  } catch (const std::exception& e) {
    std::fprintf(stderr, "%s\n", e.what());
    return 1;
  }
  return 0;
}
