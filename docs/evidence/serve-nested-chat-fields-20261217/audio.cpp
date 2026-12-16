// CPU fixture only. No synthesis or model request.
#include <chrono>
#include <ctime>
#include <iostream>
#include <string>
#include <vector>

#include "q4t/server/chat_audio_history.h"
#include "q4t/server/chat_plan.h"
#include "q4t/server/chat_prompt.h"
#include "q4t/server/http_response.h"
#include "src/server/object_protocol.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  using namespace q4t::server::object_detail;
  using namespace std::chrono_literals;
  const int worker = MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  if (argc != 2) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  options.restart_backoff_ms = 0;
  auto access = [](std::string owner) {
    return BinaryAccess{std::move(owner), std::chrono::steady_clock::now() + 5s,
                        {}};
  };
  const auto owner = "client:audio";
  const std::string transcript = "Meeting at three.";
  {
    ObjectStore store(options);
    const auto saved = PublishChatAudioHistory(
        store, access(owner), "audio_1", std::time(nullptr), transcript,
        SpeechFormat::kWav, {1920, 1920, 4, Digest("test"), {}});
    if (!saved.ok()) {
      std::cerr << saved.code << " " << saved.message << "\n";
      return 3;
    }
  }
  ObjectStore store(options);
  std::string line;
  while (std::getline(std::cin, line)) {
    Json body;
    if (!q4t::io::ParseJson(line, &body, true)) return 4;
    const Json* request = &body;
    ChatPlanError error;
    if (body.Has("request")) {
      if (!ValidatePreflightEnvelope(body, &error)) return 5;
      request = body.Find("request");
    }
    ChatRequestPlan plan;
    ChatPlanConfig config;
    config.model = "qwen3.8-flash-next";
    config.structured = true;
    if (!PlanChatRequest(*request, config, &plan, &error)) return 6;
    const auto& original = plan.Request(*request);
    Json resolved;
    const auto loaded = ResolveChatAudioHistory(&store, access(owner), original,
                                                &resolved);
    if (!loaded.ok()) {
      std::cerr << loaded.code << " " << loaded.message << "\n";
      return 7;
    }
    if (!HasChatAudioHistory(original) || HasChatAudioHistory(resolved))
      return 8;
    const auto snapshot = OutputJson(resolved);
    const auto denied = ResolveChatAudioHistory(
        &store, access("client:other"), original, &resolved);
    if (denied.http_status != 404 || denied.code != "audio_not_found" ||
        OutputJson(resolved) != snapshot)
      return 9;
    std::string prompt, param;
    std::vector<VisionItem> media;
    if (!PrepareChatPrompt(resolved, plan.constraints, &prompt, &media, &param))
      return 10;
    if (!media.empty() || prompt.find(transcript) == prompt.npos) return 11;
    std::cout << OutputJson(Object({{"normalized", resolved},
                                    {"http_status", Number(denied.http_status)},
                                    {"code", String(denied.code)},
                                    {"prompt", String(prompt)}}))
              << "\n";
  }
}
