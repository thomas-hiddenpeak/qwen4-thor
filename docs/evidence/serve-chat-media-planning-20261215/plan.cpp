// Exercise the native planning path up to the ASR or tokenizer boundary.
#include <chrono>
#include <ctime>
#include <format>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

#include "q4t/server/chat_audio_history.h"
#include "q4t/server/chat_audio_inputs.h"
#include "q4t/server/chat_file_inputs.h"
#include "q4t/server/chat_plan.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/chat_response_parser.h"
#include "q4t/server/chat_storage.h"
#include "q4t/server/chat_web_search.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#include "q4t/server/files.h"
#include "src/server/object_protocol.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;

BinaryAccess Access(std::string scope = "client:project") {
  return {std::move(scope), std::chrono::steady_clock::now() + 5s, {}};
}

Json Real(double value) {
  Json result;
  result.type = Json::Type::kNumber;
  result.number = value;
  result.str = std::format("{:.17g}", value);
  return result;
}

Json Failure(const ObjectReply& reply) {
  return Object({{"http", Number(reply.http_status)},
                 {"code", String(std::string(reply.ClientCode()))},
                 {"param", String(reply.value.GetString("param"))}});
}

Json Observe(ObjectStore* objects, const Json& original) {
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.token_vocab = 300000;
  config.structured = true;
  config.allow_media = true;
  config.preparing_audio_inputs = true;
  config.native_asr_enabled = true;
  ChatRequestPlan plan;
  auto access = Access();
  ChatFileInputs files(objects);
  auto prepared = files.Prepare(original, config, access, &plan);
  if (!prepared.ok()) return Failure(prepared);
  const auto& sampling = plan.sampling;
  Json output = Object({{"http", Number(200)},
                        {"max_output", Number(ChatOutputLimit(original, config))},
                        {"choices", Number(sampling.choices)},
                        {"seeded", Boolean(sampling.seed.has_value())},
                        {"temperature", Real(sampling.temperature)},
                        {"top_p", Real(sampling.top_p)},
                        {"logprobs", Boolean(sampling.logprobs)},
                        {"presence", Real(sampling.presence_penalty)},
                        {"frequency", Real(sampling.frequency_penalty)},
                        {"biases", Number(sampling.logit_bias.size())},
                        {"stops", Number(plan.stops.size())},
                        {"moderation", Boolean(plan.moderation.enabled)},
                        {"speech", Boolean(plan.audio_output.enabled)},
                        {"expanded_file", Boolean(plan.prepared_source_data)}});
  if (files.Usage() && files.Usage()->pages) {
    Set(&output, "pages", Number(files.Usage()->pages));
    Set(&output, "bytes", Number(files.Usage()->source_bytes));
    const auto& part = original.GetArray("messages")->array.at(0)
                           .GetArray("content")->array.at(1);
    if (part.Find("file")->Has("file_id")) {
      ChatRequestPlan other;
      ChatFileInputs foreign(objects);
      auto denied = foreign.Prepare(original, config, Access("client:other"),
                                    &other);
      Set(&output, "foreign", Failure(denied));
    }
  }
  if (HasChatAudioInputs(original)) {
    ChatAudioInputs audio;
    prepared = audio.Prepare(original, access);
    ChatAudioBudget budget;
    if (prepared.ok())
      prepared = PlanChatAudioBudget(original, config, audio, &budget);
    if (!prepared.ok()) return Failure(prepared);
    Set(&output, "audio", ChatAudioPreflight(original, config, audio, budget));
    return output;
  }
  ChatWebSearch web;
  prepared = web.Prepare(objects, original, config, access, &plan);
  if (!prepared.ok()) return Failure(prepared);
  if (HasChatAudioHistory(plan.Request(original))) {
    Json rendered;
    auto denied = ResolveChatAudioHistory(objects, Access("client:other"),
                                          plan.Request(original), &rendered);
    Set(&output, "foreign", Failure(denied));
    prepared = ResolveChatAudioHistory(objects, access, plan.Request(original),
                                       &rendered);
    if (!prepared.ok()) return Failure(prepared);
    plan.normalized_request = std::move(rendered);
  }
  const auto& request = plan.Request(original);
  ChatStorageOptions storage;
  std::string prompt, param, code;
  std::vector<VisionItem> media;
  auto status = ParseChatStorageOptions(request, &storage, &param);
  if (status)
    status = PrepareChatPrompt(
        request, plan.constraints, &prompt, &media, &param, &code, nullptr,
        false, plan.async_tool_call_ids, plan.responses_tool_media,
        plan.HeaderTools(), plan.tool_call_formats, plan.prepared_source_data,
        plan.compress_images);
  if (status) {
    ChatResponseParser parser;
    status = parser.Init(request, prompt, "preflight", true, plan.legacy_output);
  }
  if (!status) {
    return Object({{"http", Number(400)}, {"code", String(code)},
                   {"param", String(param)}, {"reason", String(status.message())}});
  }
  Set(&output, "prompt", String(prompt));
  Set(&output, "store", Boolean(storage.store));
  Set(&output, "stream", Boolean(request.GetBool("stream", false)));
  Set(&output, "media", Number(media.size()));
  if (media.size() == 1 && media.front().frames.size() == 1)
    Set(&output, "frame", String(Digest(media.front().frames.front())));
  return output;
}
}  // namespace

int main(int argc, char** argv) {
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  const int document = MaybeRunFileDocumentWorker(argc, argv);
  if (document >= 0) return document;
  const int pdf = MaybeRunFilePdfWorker(argc, argv);
  if (pdf >= 0) return pdf;
  if (argc != 3) return 1;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  ObjectStore objects(options);
  const auto published = PublishChatAudioHistory(
      objects, Access(), "audio_history_01", std::time(nullptr),
      "Project transcript.", SpeechFormat::kMp3, {1920, 1920, 4, Digest("test"), {}});
  if (!published.ok()) {
    std::cerr << published.ClientMessage() << '\n';
    return 2;
  }
  std::ifstream source(argv[2], std::ios::binary);
  const std::string bytes{std::istreambuf_iterator<char>(source), {}};
  if (!bytes.starts_with("%PDF-") || bytes.size() > 16384) return 6;
  FileUpload upload(objects, Access(), "multipart/form-data; boundary=chat");
  const auto sent = upload.Feed(
      "--chat\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\n"
      "user_data\r\n--chat\r\nContent-Disposition: form-data; name=\"file\";"
      " filename=\"page.pdf\"\r\nContent-Type: application/pdf\r\n\r\n" +
          bytes + "\r\n--chat--\r\n",
      Access().deadline);
  if (!sent.ok()) return 7;
  const auto stored = upload.Finish();
  if (!stored.ok() || stored.value.GetString("id").empty()) return 8;
  std::cout << stored.value.GetString("id") << std::endl;
  std::string line;
  while (std::getline(std::cin, line)) {
    Json request;
    if (!q4t::io::ParseJson(line, &request, true)) return 3;
    const auto before = OutputJson(request);
    std::cout << OutputJson(Observe(&objects, request)) << '\n';
    if (OutputJson(request) != before) return 4;
  }
  return std::cin.eof() ? 0 : 5;
}
