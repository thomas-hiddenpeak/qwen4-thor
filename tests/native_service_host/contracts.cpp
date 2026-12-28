#include "native_access.h"
#include "native_approval.h"
#include "native_managed_model.h"
#include "native_package_format.h"
#include "native_limits.h"
#include "native_selection.h"
#include "native_state.h"
#include "native_usage.h"
#include "q4t/server/client_policy_admin.h"
#include "q4t/server/client_rate_state.h"

#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/inotify.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sysexits.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <filesystem>
#include <fstream>
#include <iostream>

#include "q4t/service/guardian_journal.h"
#include "q4t/service/service_cli.h"

namespace {
namespace fs = std::filesystem;
using namespace q4t::service;
using namespace q4t::service::native;

void ProfileInputs(const fs::path& dir) {
  for (auto child : {dir, dir / "engine", dir / "bin"}) {
    fs::create_directory(child);
    fs::permissions(child, fs::perms::owner_all);
  }
  const auto file = dir / "manifest.json";
  auto reject = [&](const std::string& digest, std::string_view reason) {
    try {
      VerifyProfiles(dir, digest, dir);
    } catch (const std::runtime_error& e) {
      Check(e.what() == reason, "unexpected recovery verification failure");
      return;
    }
    throw std::runtime_error("invalid recovery input accepted");
  };
  auto put = [&](const std::string& raw) {
    std::ofstream(file) << raw;
    fs::permissions(file, fs::perms::owner_read | fs::perms::owner_write);
    return Digest(raw);
  };
  const auto empty = put("{}");
  reject("", "supply an approved manifest SHA-256");
  reject(Digest("{}\n"), "recovery file differs from approved digest");
  reject(put(R"({"x":{"a":1,"\u0061":2}})"), "invalid recovery JSON");
  fs::permissions(file, fs::perms::group_write, fs::perm_options::add);
  reject(empty, "invalid recovery package input");
  put("{}");
  fs::resize_file(file, (2U << 20) + 1);
  reject(empty, "invalid recovery package input");
  fs::remove(file);
  fs::create_symlink(dir / "engine", file);
  reject(empty, "invalid recovery package input");
  fs::remove(file);
  Check(mkfifo(file.c_str(), 0600) == 0, "cannot create profile fixture");
  reject(empty, "invalid recovery package input");
  fs::remove(file);
  const auto policy = put(
      R"({"version":28,"profile":"q4t-service-recovery-v28",)"
      R"("ingress_mode":"native","files":{},"recovery_profiles":{},)"
      R"("recovery_profile_policy":{"version":1,"degrade_below_mib":8192,)"
      R"("recover_above_mib":8192,"pressure_seconds":30,)"
      R"("recovery_seconds":120,"minimum_light_seconds":300,)"
      R"("cooldown_seconds":300,"switches_per_hour":2,"switches_per_day":4}})");
  reject(policy, "invalid recovery policy");
  Check(Hash(file) == policy, "profile verification wrote package input");
  Check(QuoteLedgerString("a\\\n中😀") == R"("a\\\n\u4e2d\ud83d\ude00")",
        "qualified ledger escape mismatch");
  std::cout << "PASS pinned recovery input, bounds, aliases and policy\n";
}

void RejectPackagedEntry(const fs::path& root) {
  const auto guardian = root.parent_path() / "q4t-guardian";
  const auto config = root / "legacy.json";
  std::ofstream(config) << "{}";
  OwnedFd notify(inotify_init1(IN_CLOEXEC | IN_NONBLOCK));
  Check(notify.Get() >= 0 &&
            inotify_add_watch(notify.Get(), config.c_str(), IN_OPEN) >= 0,
        "cannot watch legacy config");
  for (const auto* mode : {"--activate", "--resume"}) {
    const pid_t child = fork();
    Check(child >= 0, "entry fork failed");
    if (child == 0) {
      execl(guardian.c_str(), guardian.c_str(), "--config", config.c_str(),
            mode, static_cast<char*>(nullptr));
      _exit(127);
    }
    int status = 0;
    Check(waitpid(child, &status, 0) == child && WIFEXITED(status) &&
              WEXITSTATUS(status) == 2,
          "packaged command accepted");
  }
  char events[4096];
  Check(read(notify.Get(), events, sizeof(events)) == -1 && errno == EAGAIN,
        "native Guardian opened legacy config");
  auto reject = [&](const char* interpreter, const char* script,
                    JournalDomain domain, bool native) {
    JournalClient client;
    const auto result =
        client.Start(interpreter, script, root, SystemId("uuid"), Now(),
                     1'000'000'000, domain, false, native);
    Check(!result.ok() && client.State() == JournalState::kFrozen &&
              result.message() ==
                  "native Guardian requires the internal core journal",
          "native journal accepted an incompatible launch");
  };
  reject("", "", JournalDomain::kCore, false);
  reject("", "", JournalDomain::kVersion, true);
  reject("/unused", "", JournalDomain::kCore, true);
  reject("", "/unused", JournalDomain::kCore, true);
  reject("/unused", "/unused", JournalDomain::kCore, false);
  std::cout << "PASS packaged config and external journal refused\n";
}

OwnedFd Listen(int port) {
  OwnedFd sock(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0));
  const int reuse = 1;
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = htons(port);
  Check(sock.Get() >= 0 &&
            setsockopt(sock.Get(), SOL_SOCKET, SO_REUSEADDR, &reuse,
                       sizeof(reuse)) == 0 &&
            bind(sock.Get(), reinterpret_cast<sockaddr*>(&address),
                 sizeof(address)) == 0 &&
            listen(sock.Get(), 4) == 0,
        "fixture bind failure");
  return sock;
}
constexpr auto kCapacity = R"({"version":2,"max_len":12288,"max_seq":2,
  "max_prefill":1536,"max_tokens":96,"mtp_enabled":false,
  "max_inflight_requests":6,"max_queued_requests":3,
  "min_available_memory_mib":1536,"memory_recovery_margin_mib":256,
  "startup_memory_headroom_mib":3072,"request_deadline_ms":90000})";
constexpr auto kObserved = R"({
  "max_context_tokens":{"effective":12288},"max_sequences":{"effective":2},
  "slots":{"capacities":[12288,12288],"policy":"uniform_context_clip"},
  "prefill_chunk_tokens":{"effective":1536},"default_output_tokens":{"effective":96},
  "max_inflight_requests":{"effective":6},"max_queued_requests":{"effective":3},
  "request_deadline_ms":{"effective":90000},
  "runtime":{"memory_budget_enabled":true,"media_enabled":false,
             "structured_backend":true,"mtp_enabled":false,"mtp_k":null},
  "memory_admission":{"enabled":true,"min_available_mib":{"effective":1536},
    "recovery_margin_mib":{"effective":256},"recovery_threshold_mib":1792},
  "startup_memory":{"enabled":true,"headroom_mib":{"effective":3072}},
  "cuda_allocation_quota":{"requested_mib":"auto","enabled":true,
                           "effective_limit_bytes":123456789},
  "cuda_async_pool":{"requested_mib":0,"effective_limit_bytes":0}})";

Json Parse(const std::string& text) {
  Json parsed;
  Check(w::Parse(text, &parsed).ok(), "invalid fixture");
  return parsed;
}

constexpr auto kObjects = R"({"profile":"q4t-objects-v1","directory":"",
 "max_object_mib":4,"max_client_mib":12,"max_total_mib":33,
 "max_client_objects":14,"max_total_objects":42,"io_timeout_ms":750})";
constexpr auto kObservedObjects = R"({"profile":"q4t-objects-v1",
 "directory_source":"explicit","directory_redacted":true,"isolated_io":true,
 "max_object_mib":4,"max_client_mib":12,"max_total_mib":33,
 "max_client_objects":14,"max_total_objects":42,"io_timeout_ms":750,
 "live_recordings":false,"core_readiness_dependency":false})";

void ObjectContracts() {
  auto modify = [](std::string text, const std::string& key,
                   const std::string& replacement) {
    const auto start = text.find("\"" + key + "\":");
    Check(start != text.npos, "unknown object option");
    const auto pos = start + key.size() + 3;
    return text.replace(pos, text.find_first_of(",}", pos) - pos, replacement);
  };
  auto normalize = [&](const std::string& text) {
    return NormalizeApplication(Parse(text), "/state");
  };
  const auto valid = normalize(kObjects);
  Check(Text(valid, "directory") == "/state/application-objects" &&
            !valid.GetBool("live_recordings", true) &&
            Encode(normalize(Encode(valid))) == Encode(valid),
        "application defaults");
  const auto external =
      modify(kObjects, "directory", R"("/private data/store")");
  auto custom = normalize(external.substr(0, external.size() - 1) +
                          R"(,"live_recordings":true})");
  std::vector<std::string> args;
  AppendApplication(custom, &args);
  Check(args.size() == 15 && args[0] == "--object-store-dir" &&
            args[1] == "/private data/store" && args[2] == "--live-recordings",
        "explicit object directory or opt-in recordings lost");
  auto reject = [&](const std::string& text) {
    bool refused = false;
    try {
      normalize(text);
    } catch (const std::runtime_error&) {
      refused = true;
    }
    Check(refused, "invalid application settings accepted");
  };
  for (auto value : {"false", "null", "1", R"("relative")", R"("/a/../b")",
                     R"("/a/.")", R"("/a/\u0000b")", R"("///")"})
    reject(modify(kObjects, "directory", value));
  reject(modify(kObjects, "directory", "\"/" + std::string(4096, 'a') + "\""));
  for (auto text : {R"("live_recordings":0)", R"("extra":false)",
                    R"("directory":"duplicate")"})
    reject(std::string("{") + text + "," + (kObjects + 1));
  for (auto value : {"-1", "0", "33", "4.0", "null", "true", R"("4")"})
    reject(modify(kObjects, "max_object_mib", value));
  reject(modify(kObjects, "profile", R"("q4t-objects-v2")"));
  reject(modify(kObjects, "max_client_mib", "3"));
  reject(modify(kObjects, "max_total_mib", "11"));
  reject(modify(kObjects, "max_total_mib", "1048577"));
  reject(modify(kObjects, "max_client_objects", "0"));
  reject(modify(kObjects, "max_total_objects", "13"));
  reject(modify(kObjects, "max_total_objects", "100001"));
  reject(modify(kObjects, "io_timeout_ms", "0"));
  reject(modify(kObjects, "io_timeout_ms", "30001"));
  std::cout
      << "PASS object limits, path, recordings and typed profile validation\n";
  auto matches = [&](const std::string& observed) {
    return MatchesApplication(
        valid, w::Object({{"application_state", Parse(observed)}}));
  };
  Check(matches(kObservedObjects) && !MatchesApplication(valid, Parse("{}")),
        "application observation missing");
  for (auto name :
       {"profile", "directory_source", "directory_redacted", "isolated_io",
        "live_recordings", "core_readiness_dependency", "max_object_mib",
        "max_client_mib", "max_total_mib", "max_client_objects",
        "max_total_objects", "io_timeout_ms"})
    Check(!matches(modify(kObservedObjects, name, "0")), "accepted drift");
  Check(!matches(
            modify(kObservedObjects, "directory_source", R"("environment")")) &&
            !matches(modify(kObservedObjects, "core_readiness_dependency",
                            "true")) &&
            !matches(modify(kObservedObjects, "live_recordings", "true")),
        "unsafe application policy");
  std::cout << "PASS explicit isolated object policy and observed drift\n";
}

constexpr auto kModelProfile = R"({"version":1,
 "model_names":{"name":"thor","aliases":["助手","service-v1"]},
 "native_embedding":{"directory":"/absent/vector data"}})";
constexpr auto kAudioProfile = R"({"version":1,
 "native_asr":{"directory":"/absent/asr",
   "alignment":{"directory":"/absent/aligner"},
   "vad":{"directory":"/absent/vad","limits":{"max_chunks":75}},
   "speaker":{"directory":"/absent/speaker"},
   "separator":{"directory":"/absent/separator"}},
 "native_tts":{"directory":"/absent/custom"},
 "native_tts_base":{"directory":"/absent/base"},
 "native_tts_design":{"directory":"/absent/design"}})";

Json ModelHealth(bool embedding, bool audio) {
  auto out = Parse(R"({"model":"thor","model_aliases":["助手","service-v1"]})");
  auto health = [&](const char* key, const char* model, bool enabled) {
    auto value =
        w::Object({{"model", w::String(model)},
                   {"state", w::String(enabled ? "degraded" : "disabled")},
                   {"core_readiness_dependency", w::Boolean(false)}});
    if (std::string_view(key) == "voice")
      value.object.emplace_back("reference_encoder", w::Boolean(true));
    out.object.emplace_back(std::string("native_") + key + "_health", value);
  };
  health("embedding", "qwen3-embedding-0.6b", embedding);
  health("asr", "qwen3-asr-0.6b", audio);
  health("alignment", "qwen3-forced-aligner-0.6b", audio);
  health("vad", "silero-vad-16k", audio);
  health("speaker", "speechbrain-ecapa-voxceleb", audio);
  health("separator", "speechbrain-sepformer-wsj02mix", audio);
  health("tts", "qwen3-tts-12hz-1.7b-customvoice", audio);
  health("tts_base", "qwen3-tts-12hz-1.7b-base", audio);
  health("tts_design", "qwen3-tts-12hz-1.7b-voicedesign", audio);
  health("voice", "qwen3-tts-12hz-1.7b-base-reference", audio);
  auto embed = Parse(R"({"profile":"q4t-native-embedding-v1",
    "model":"qwen3-embedding-0.6b","available":true,
    "revision":"97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
    "weight_sha256":"0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd"})");
  embed.object.emplace_back("enabled", w::Boolean(embedding));
  out.object.emplace_back("native_embedding", embed);
  if (audio) {
    auto limits = Parse(R"({
        "native_asr_limits":{"max_audio_seconds":30,"max_context_tokens":4096,
             "max_output_tokens":1024,"workspace_mib":1024},
        "native_alignment_limits":{"max_audio_seconds":30,
            "max_context_tokens":4096,"max_words":512,"workspace_mib":1024},
        "native_vad_max_chunks":75,
        "native_speaker_limits":{"window_ms":3000,"step_ms":750,
            "max_windows":256,"max_speakers":16,"workspace_mib":128},
        "native_separator_limits":{"max_audio_seconds":30,"workspace_mib":2048},
        "native_tts_limits":{"max_frames":4096,"max_text_tokens":16384,
            "max_prefill_tokens":8192,"max_output_mib":64,"workspace_mib":8192}
      })");
    for (const auto& item : limits.object) out.object.push_back(item);
  }
  return out;
}

// Defaults at the smallest whole-MiB workspace accepted by the engine.
// For the short Base request the reference encoder sets the floor.
struct WorkspaceBoundary {
  const char* key;
  int first_mib;
  int rejected_mib;
  bool short_voice = false;
};
constexpr WorkspaceBoundary kWorkspaces[] = {
    {"native_asr", 285, 64},
    {"alignment", 297, 64},
    {"speaker", 93, 16},
    {"separator", 1618, 512},
    {"native_tts", 5326, 128},
    {"native_tts_base", 5332, 128},
    {"native_tts_base", 1178, 128, true}};

std::string WorkspaceProfile(const WorkspaceBoundary& row, int mib) {
  const std::string key(row.key);
  if (key.starts_with("native_tts")) {
    auto limits =
        row.short_voice
            ? R"("max_text_tokens":512,"max_prefill_tokens":512,"max_frames":200)"
            : R"("max_text_tokens":16384,"max_prefill_tokens":8192,"max_frames":4096)";
    return R"({"version":1,")" + key +
           R"(":{"directory":"/absent/audio","limits":{)" + limits +
           R"(,"max_output_mib":64,"workspace_mib":)" + std::to_string(mib) +
           "}}}";
  }
  std::string raw = Encode(NormalizeModels(Parse(kAudioProfile)));
  const std::string field = R"("workspace_mib":)";
  const auto pos = raw.find(field, raw.find("\"" + key + "\""));
  Check(pos != raw.npos, "missing workspace field");
  const auto first = pos + field.size();
  return raw.replace(first, raw.find_first_not_of("0123456789", first) - first,
                     std::to_string(mib));
}

void ModelContracts() {
  auto bad = [](const std::string& text) {
    bool refused = false;
    try {
      NormalizeModels(Parse(text));
    } catch (const std::runtime_error&) {
      refused = true;
    }
    Check(refused, "accepted invalid model profile");
  };
  for (
      auto value :
      {R"({"version":1})", R"({"version":2,"native_asr":{"directory":"/a"}})",
       R"({"version":1,"extra":true})", R"({"version":1,"native_asr":null})",
       R"({"version":1,"native_asr":{"directory":"/a","limits":{}}})",
       R"({"version":1,"native_tts_design":{"directory":"/a"}})",
       R"({"version":1,"native_embedding":{"directory":"/a","revision":"x"}})",
       R"({"version":1,"native_embedding":{"directory":"/bad/../path"}})",
       R"({"version":1,"native_tts":{"directory":"relative"}})",
       R"({"version":1,"native_asr":{"directory":"/a","vad":{"directory":"/b","limits":{"max_chunks":257}}}})",
       R"({"version":1,"native_asr":{"directory":"/a","speaker":{"directory":"/b"}}})",
       R"({"version":1,"native_asr":{"directory":"/a","separator":{"directory":"/b"}}})",
       R"({"version":1,"model_names":{"name":"x","aliases":["x"]}})",
       R"({"version":1,"model_names":{"name":"x","aliases":["a","a"]}})",
       R"({"version":1,"model_names":{"name":"x y","aliases":[]}})",
       R"({"version":1,"model_names":{"name":"x","aliases":["qwen3-asr-0.6b"]},"native_asr":{"directory":"/x"}})",
       R"({"version":1,"native_tts_base":{"directory":"/b"},"native_tts":{"directory":"/a","limits":{"max_frames":300,"max_text_tokens":512,"max_prefill_tokens":512,"workspace_mib":2048,"max_output_mib":10}}})"})
    bad(value);
  for (const auto& row : kWorkspaces) {
    bad(WorkspaceProfile(row, row.rejected_mib));
    bad(WorkspaceProfile(row, row.first_mib - 1));
    NormalizeModels(Parse(WorkspaceProfile(row, row.first_mib)));
  }
  bad(R"({"version":1,"model_names":{"name":"--name","aliases":[]}})");
  bad(R"({"version":1,"model_names":{"name":"thor","aliases":["--x"]}})");
  NormalizeModels(Parse(
      R"({"version":1,"model_names":{"name":"-name","aliases":["a--b"]}})"));
  std::cout << "PASS seven engine workspace boundaries and CLI names\n";
  auto selection = Parse(kModelProfile);
  auto audio = Parse(kAudioProfile);
  for (const auto& item : audio.object)
    if (item.first != "version") selection.object.push_back(item);
  const auto profile = NormalizeModels(selection);
  const auto encoded = Encode(profile);
  Check(
      Encode(NormalizeModels(profile)) == encoded &&
          Encode(DescribeModels(profile)).find("/absent/") == std::string::npos,
      "pinned profile normalization or redaction");
  auto replace = [](std::string text, const std::string& from,
                    const std::string& to) {
    return text.replace(text.find(from), from.size(), to);
  };
  for (const auto* key : {"revision", "weight_sha256", "codec_weight_sha256"}) {
    const auto prefix = std::string("\"") + key + "\":\"";
    auto text = encoded;
    size_t pos = 0;
    while ((pos = text.find(prefix, pos)) != text.npos) {
      pos += prefix.size();
      auto wrong = text;
      wrong[pos] = 'z';
      bad(wrong);
    }
  }
  for (auto value : {"null", "true", "1.0", "0", "-1", "9999999999"})
    bad(replace(encoded, "\"max_chunks\":75",
                std::string("\"max_chunks\":") + value));
  bad(replace(encoded, "\"max_words\":512", "\"max_words\":2048"));
  bad(replace(encoded, "\"max_audio_seconds\":30",
              "\"max_audio_seconds\":600"));
  bad(replace(encoded, "\"step_ms\":750", "\"step_ms\":3001"));
  std::cout
      << "PASS complete model pins, dependencies, aliases and typed limits\n";

  std::vector<std::string> args;
  AppendModels(profile, &args);
  for (auto name : {"embedding", "asr", "aligner", "vad", "speaker",
                    "separator", "tts", "tts-base", "tts-design"})
    Check(std::count(args.begin(), args.end(),
                     std::string("--") + name + "-model-dir") == 1,
          "missing model option");
  Check(std::count(args.begin(), args.end(), "--tts-max-frames") == 1 &&
            std::count(args.begin(), args.end(), "--model-alias") == 2,
        "shared synthesis limits or aliases");
  const auto health = ModelHealth(true, true);
  Check(MatchesModels(profile, health) &&
            !MatchesModels(profile, ModelHealth(false, true)) &&
            !MatchesModels(profile, ModelHealth(true, false)),
        "wrong optional enablement");
  const auto configuration = Encode(health);
  for (auto from :
       {"service-v1", "qwen3-embedding-0.6b", "silero-vad-16k",
        "qwen3-forced-aligner-0.6b", "speechbrain-ecapa-voxceleb",
        "speechbrain-sepformer-wsj02mix", "qwen3-asr-0.6b",
        "qwen3-tts-12hz-1.7b-customvoice", "qwen3-tts-12hz-1.7b-base",
        "qwen3-tts-12hz-1.7b-voicedesign"})
    Check(!MatchesModels(profile, Parse(replace(configuration, from, "drift"))),
          "accepted changed backend name");
  for (auto field : {"\"native_vad_max_chunks\":75", "\"max_frames\":4096",
                     "\"max_words\":512", "\"max_windows\":256",
                     "\"max_output_tokens\":1024", "\"reference_encoder\":true",
                     "\"core_readiness_dependency\":false"})
    Check(!MatchesModels(profile,
                         Parse(replace(configuration, field, "\"absent\":0"))),
          "missing model field accepted");
  std::cout
      << "PASS nine isolated backends, shared TTS flags and observed drift\n";
}

void CapacityContracts() {
  const auto normalized = NormalizeCapacity(Parse(kCapacity));
  Check(Encode(NormalizeCapacity(normalized)) == Encode(normalized),
        "capacity normalization drift");
  const auto legacy = NormalizeCapacity(Parse(R"({"version":1})"));
  Check(Integer(legacy, "max_len") == 8192 &&
            Integer(legacy, "max_prefill") == 2048 &&
            Integer(legacy, "max_seq") == 1 && legacy.GetBool("mtp_enabled") &&
            !legacy.Has("allow_media"),
        "legacy capacity drift");
  for (const auto* text :
       {R"({})", R"({"version":false})", R"({"version":2.0})",
        R"({"version":1,"allow_media":false})",
        R"({"version":2,"allow_media":true,"max_seq":2})",
        R"({"version":2,"max_len":1e2})", R"({"version":1,"max_len":0})",
        R"({"version":2,"max_seq":3,"max_prefill":2})",
        R"({"version":2,"max_inflight_requests":1})",
        R"({"version":1,"require_cuda_mps":1})",
        R"({"version":2,"owned_cuda_mps_limit_mib":1})",
        R"({"version":2,"owned_cuda_mps_next_client_limit_mib":1})",
        R"({"version":2,"cuda_allocation_limit_mib":"--no-budget"})",
        R"({"version":2,"cuda_async_pool_limit_mib":1048577})",
        R"({"version":2,"request_deadline_ms":999})",
        R"({"version":2,"mtp_k":17})",
        R"({"version":2,"max_seq":1,"max_seq":2})",
        R"({"version":2,"argv":["--no-budget"]})"}) {
    bool refused = false;
    try {
      NormalizeCapacity(Parse(text));
    } catch (const std::runtime_error&) {
      refused = true;
    }
    Check(refused, "invalid capacity accepted");
  }
  const auto observed = Parse(kObserved);
  Check(MatchesCapacity(normalized, observed), "valid observation refused");
  for (const auto* slots : {"[12288]", "[12288,8192]", R"([12288,"12288"])"}) {
    std::string partial = kObserved;
    partial.replace(partial.find("[12288,12288]"), 13, slots);
    Check(!MatchesCapacity(normalized, Parse(partial)),
          "incorrect slot layout accepted");
  }
  for (const auto& [key, value] : observed.object) {
    auto changed = observed;
    for (auto& [field, obj] : changed.object)
      if (key == field) obj = Json{};
    Check(!MatchesCapacity(normalized, changed),
          "missing capacity field accepted");
    for (const auto& [nested, v] : value.object) {
      auto bad = observed;
      for (auto& [field, obj] : bad.object)
        if (key == field)
          for (auto& [n, x] : obj.object)
            if (n == nested) x = w::String("0");
      Check(!MatchesCapacity(normalized, bad), "mis-typed capacity accepted");
    }
  }
  auto options = NormalizeCapacity(Parse(R"({"version":2,"allow_media":true,
    "cuda_allocation_limit_mib":0,"cuda_async_pool_limit_mib":32,
    "require_cuda_mps":true,"min_available_memory_mib":0})"));
  Settings settings;
  settings.capacity = options;
  const auto args = ModelArguments(settings);
  for (const auto* arg : {"--allow-media", "--require-cuda-mps", "--mtp",
                          "--cuda-async-pool-limit-mib"})
    Check(std::find(args.begin(), args.end(), arg) != args.end(),
          "omitted capacity flag");
  std::cout
      << "PASS native capacity types, bounds, flags and effective fields\n";
}

std::string Policy(int clients = 2) {
  const auto customer = R"(","max_inflight":2,"max_control_inflight":1,)"
                        R"("max_prompt_tokens":2048,"max_output_tokens":64,)"
                        R"("requests_per_minute":2,"tokens_per_minute":8192,)"
                        R"("max_body_bytes":65536,"max_file_body_bytes":8192})";
  std::string body = R"({"version":4,"revision":5,"fair_queue":true,)"
                     R"("gateway_token":")" +
                     std::string(64, 'b') + R"(","clients":[)";
  for (int i = 0; i < clients; ++i) {
    if (i) body += ",";
    body += R"({"id":"user)" + std::to_string(i) + customer;
  }
  return body + "]}";
}

int FakeModel(int argc, char** argv) {
  Check(argc >= 14 && std::string(argv[6]) == "--port" &&
            std::string(argv[5]) == "127.0.0.1",
        "unexpected model command");
  // Test controls and service state stay outside the read-only model.
  const fs::path model = fs::path(argv[3]).parent_path();
  const bool custom = fs::exists(model / "custom");
  const bool pinned = fs::exists(model / "pinned");
  int first = 8;
  OwnedFd operations;
  if (std::string(argv[8]) == "--operations-port") {
    operations = Listen(Number(argv[9], 65535));
    first += 2;
  }
  std::string policy;
  if (pinned) {
    Check(argc >= first + 10 &&
              std::string(argv[first]) == "--client-policy-file" &&
              fs::path(argv[first + 1]) == model / "policy" &&
              std::string(argv[first + 2]) == "--client-policy-sha256" &&
              Hash(argv[first + 1]) == argv[first + 3],
          "missing or wrong policy");
    policy = argv[first + 3];
    first += 4;
  }
  const bool objects = fs::exists(model / "objects");
  if (objects) {
    const std::vector<std::string> expected{
        "--object-store-dir",          model / "state" / "application-objects",
        "--object-max-object-mib",     "4",
        "--object-max-client-mib",     "12",
        "--object-max-total-mib",      "33",
        "--object-max-client-objects", "14",
        "--object-max-total-objects",  "42",
        "--object-io-timeout-ms",      "750"};
    Check(argc >= first + static_cast<int>(expected.size()) &&
              std::equal(expected.begin(), expected.end(), argv + first),
          "wrong application arguments");
    first += expected.size();
  }
  const bool models = fs::exists(model / "models");
  if (models) {
    const std::vector<std::string> expected{
        "--served-model-name",   "thor",
        "--model-alias",         "助手",
        "--model-alias",         "service-v1",
        "--embedding-model-dir", "/absent/vector data"};
    Check(argc >= first + static_cast<int>(expected.size()) &&
              std::equal(expected.begin(), expected.end(), argv + first),
          "unexpected model profile arguments");
    first += expected.size();
  }
  if (custom) {
    const std::vector<std::string> expected{"--max-seq",
                                            "2",
                                            "--max-len",
                                            "12288",
                                            "--max-prefill",
                                            "1536",
                                            "--max-tokens",
                                            "96",
                                            "--mtp-k",
                                            "3",
                                            "--max-inflight-requests",
                                            "6",
                                            "--max-queued-requests",
                                            "3",
                                            "--min-available-memory-mib",
                                            "1536",
                                            "--memory-recovery-margin-mib",
                                            "256",
                                            "--startup-memory-headroom-mib",
                                            "3072",
                                            "--request-deadline-ms",
                                            "90000",
                                            "--cuda-async-pool-limit-mib",
                                            "0",
                                            "--cuda-allocation-limit-mib",
                                            "auto",
                                            "--no-mtp"};
    Check(std::vector<std::string>(argv + first, argv + argc) == expected,
          "capacity args");
  } else
    Check(argc == first + 6, "legacy args changed");
  std::ofstream(model / "executed", std::ios::app) << "start\n";
  if (fs::exists(model / "pressure")) {
    std::string mode;
    std::ifstream(model / "pressure") >> mode;
    fs::remove(model / "pressure");
    auto env = [](const char* key) {
      const char* value = std::getenv(key);
      Check(value && *value, "missing launch identity");
      return std::string(value);
    };
    struct stat ns {};
    ProcessRecord self;
    Check(env("Q4T_MANAGED_STARTUP_STATUS") == "1" &&
              ReadProcess(getpid(), &self).ok() &&
              stat("/proc/self/ns/pid", &ns) == 0,
          "no managed startup");
    std::string frame = "Q4TMEM01";
    auto word = [&](uint64_t value) {
      for (int i = 0; i < 8; ++i) {
        frame.push_back(static_cast<char>(value & 255));
        value >>= 8;
      }
    };
    word(getpid());
    word(self.identity.start_ticks);
    word(ns.st_ino);
    word(Number(env("Q4T_CONTROLLER_GENERATION"), INT64_MAX));
    word(Number(env("Q4T_MODEL_GENERATION"), INT64_MAX) + (mode == "stale"));
    constexpr uint64_t gib = 1ULL << 30;
    word(16 * gib);
    word(3 * gib);
    word(5 * gib + 1);
    frame += SystemId("boot_id") + env("Q4T_SERVICE_ID");
    if (mode == "truncated") frame.pop_back();
    const auto fd = Number(env("Q4T_NATIVE_STARTUP_FD"), 1'000'000);
    Check(send(fd, frame.data(), frame.size(), MSG_NOSIGNAL) ==
              static_cast<ssize_t>(frame.size()),
          "cannot send startup report");
    return EX_TEMPFAIL;
  }
  if (fs::exists(model / "exit")) return 3;
  if (fs::exists(model / "hang"))
    for (;;) pause();
  // Use the real policy socket, rate leases and freeze/restore code. Only
  // the model and HTTP server are fixtures.
  namespace server = q4t::server;
  server::ClientAdmission clients;
  server::ClientPolicyStartup startup;
  std::unique_ptr<server::ClientPolicyAdmin> admin;
  server::ClientRateLease outstanding;
  if (pinned) {
    server::GatewayClientPolicy input;
    Check(server::LoadGatewayClientPolicy(model / "policy", &input).ok() &&
              clients.Configure(std::move(input)).ok(),
          "fixture policy");
    if (clients.Version() >= 3) {
      admin = server::StartClientPolicyAdmin(
          clients, 6, 3,
          [&](auto next, auto expected) {
            auto result = clients.Publish(std::move(next), expected, 6, 3);
            if (result.ok() && fs::remove(model / "delay-reply")) {
              std::ofstream(model / "published") << "installed";
              // Longer than the observer timeout, inside the stop grace.
              usleep(600'000);
            }
            return result;
          },
          startup);
      Check(admin && startup.restore_required &&
                std::getenv("Q4T_NATIVE_USAGE_HANDOFF"),
            "missing usage channel");
      while (!clients.RatesRecovered()) usleep(10'000);
      const auto id = clients.RecoveryIdentity(0);
      for (auto domain : {server::ClientRateDomain::kOnline,
                          server::ClientRateDomain::kBatch}) {
        server::ClientRateLease rate(domain);
        const auto result = rate.Reserve(clients, id, 5, 3);
        if (result == server::ClientRateResult::kAllowed) {
          rate.Start();
          rate.Completion(2);
          rate.Settle();
        } else {
          Check(result == server::ClientRateResult::kRpm, "bad rate denial");
        }
      }
      if (fs::exists(model / "busy-rate"))
        Check(outstanding.Reserve(clients, clients.RecoveryIdentity(1), 1, 2) ==
                  server::ClientRateResult::kAllowed,
              "busy rate setup");
    }
  }
  auto sock = Listen(Number(argv[7], 65535));
  for (;;) {
    pollfd sockets[] = {{sock.Get(), POLLIN, 0}, {operations.Get(), POLLIN, 0}};
    if (poll(sockets, 2, -1) <= 0) continue;
    OwnedFd client(
        accept(sockets[sockets[1].revents ? 1 : 0].fd, nullptr, nullptr));
    char input[1024];
    auto length = read(client.Get(), input, sizeof(input));
    if (length <= 0) continue;
    if (std::string_view(input, length).starts_with("GET /v1/models ")) {
      const std::string data(input, length);
      const bool authorized =
          data.find("X-Q4T-Client-Id: user0\r\n") != data.npos &&
          data.find("X-Q4T-Gateway-Token: " + std::string(64, 'b') + "\r\n") !=
              data.npos &&
          data.find(std::string(40, 'A')) == data.npos &&
          data.find("Authorization: Bearer ") == data.npos;
      const std::string body = authorized ? "authorized" : "wrong";
      const auto response =
          "HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
          std::to_string(body.size()) + "\r\n\r\n" + body;
      send(client.Get(), response.data(), response.size(), MSG_NOSIGNAL);
      continue;
    }
    if (std::string_view(input, length).starts_with("GET /v1/config ")) {
      Check(custom || pinned || objects || models, "unexpected profile query");
      std::ofstream(model / "queried", std::ios::app) << "query\n";
      if (fs::remove(model / "transient")) {
        // Complete JSON with a truncated HTTP body is not a valid observation.
        std::string bad = "HTTP/1.1 200 OK\r\nContent-Length: 32\r\n\r\n{}";
        send(client.Get(), bad.data(), bad.size(), MSG_NOSIGNAL);
        continue;
      }
      std::string body = kObserved;
      if (models) {
        auto current = ModelHealth(!fs::exists(model / "wrong-models"), false);
        std::string text = Encode(current);
        body.insert(1, text.substr(1, text.size() - 2) + ",");
      }
      if (objects) {
        std::string config = kObservedObjects;
        if (fs::exists(model / "wrong-objects"))
          config.replace(config.find("750"), 3, "751");
        body.insert(1, R"("application_state":)" + config + ",");
      }
      if (operations.Get() >= 0)
        body.insert(1, R"("protocol_source_sha256":")" + std::string(64, 'c') +
                           R"(",)");
      if (pinned) {
        if (fs::exists(model / "wrong")) policy[0] ^= 1;
        body.insert(1, R"("client_policy":{"enabled":true,)"
                       R"("profile":"q4t-gateway-clients-v1","sha256":")" +
                           policy + R"("},)");
      }
      if (fs::exists(model / "clipped"))
        body.replace(body.find("12288"), 5, "8192");
      std::string response =
          "HTTP/1.1 200 OK\r\nContent-Length: " + std::to_string(body.size()) +
          "\r\n\r\n" + body;
      send(client.Get(), response.data(), response.size(), MSG_NOSIGNAL);
      continue;
    }
    std::string response =
        "HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"
        "{\"status\":\"ready\",\"live\":true,\"ready\":true}";
    send(client.Get(), response.data(), response.size(), MSG_NOSIGNAL);
  }
}

void Ledger() {
  Settings cfg;
  cfg.id = SystemId("uuid");
  auto state = InitialState(cfg);
  std::string boot = SystemId("boot_id");
  auto now = Now();
  auto apply = [&](const std::string& op, Json args) {
    Json next = state;
    auto result =
        Apply(next,
              w::Object({{"id", w::String(SystemId("uuid"))},
                         {"operation", w::String(op)},
                         {"args", args},
                         {"expected_revision", *state.Find("revision")}}),
              now, boot);
    Validate(cfg, next);
    state = next;
    return result;
  };
  auto desired = [&](const char* value) {
    apply("desired", w::Object({{"state", w::String(value)}}));
  };
  auto authorize = [&] {
    auto proof = w::Object({{"device_usable", w::Boolean(false)},
                            {"cleanup_complete", w::Boolean(true)},
                            {"identity_valid", w::Boolean(true)},
                            {"resources_safe", w::Boolean(true)},
                            {"lease_continuous", w::Boolean(true)}});
    return apply("authorize", w::Object({{"role", w::String("controller")},
                                         {"proof", proof}}));
  };
  Check(!authorize().GetBool("allowed"), "stopped grant");
  for (int n = 1; n <= 4; ++n) {
    desired("RUNNING");
    auto result = authorize();
    Check(result.GetBool("allowed") &&
              Integer(*result.Find("grant"), "generation") ==
                  static_cast<uint64_t>(n) &&
              !authorize().GetBool("allowed"),
          "duplicate or missing authority");
    desired("STOPPED");
    apply("retired",
          w::Object({{"role", w::String("controller")},
                     {"ticket", *result.Find("grant")->Find("ticket")},
                     {"verified", w::Boolean(true)}}));
  }
  desired("RUNNING");
  Check(!authorize().GetBool("allowed"), "budget reset by stop");
  boot = SystemId("uuid");
  now += 86'400'000'000'000ULL;
  Check(!authorize().GetBool("allowed"), "budget reset by boot");
  now += 900'000'000'000ULL;
  Check(authorize().GetBool("allowed"), "expired circuit");
  std::cout << "PASS budgets, generation, clock and durable intent\n";
}
class Fixture {
 public:
  explicit Fixture(const fs::path& root, bool capacity = false,
                   bool policy = false, bool legacy_rate = false,
                   const std::string& gateway = {}, bool objects = false,
                   bool models = false)
      : root_(root), path_(root / "state") {
    fs::create_directory(root_);
    std::ofstream(root_ / "lease");
    const auto inputs = root_ / "main-model";
    fs::create_directories(inputs / "ple");
    for (const auto* name : {"config.json", "tokenizer.json",
                             "tokenizer_config.json", "weights.safetensors",
                             "ple/table.bin"})
      std::ofstream(inputs / name) << "{}";
    auto fd = Listen(0);
    sockaddr_in addr{};
    socklen_t size = sizeof(addr);
    Check(getsockname(fd.Get(), reinterpret_cast<sockaddr*>(&addr), &size) == 0,
          "no port");
    init_ = {"--model-dir",   inputs,   "--lease",
             root_ / "lease", "--port", std::to_string(ntohs(addr.sin_port))};
    if (capacity) {
      std::ofstream(root_ / "custom");
      const auto file = root_ / "limits.json";
      init_.insert(init_.end(), {"--capacity-config", file});
      std::ofstream(file) << R"({"version":2,"max_seq":3,"max_prefill":2})";
      Run("init", false, init_);
      Check(!fs::exists(path_), "bad profile created state");
      std::ofstream(file) << kCapacity;
    }
    if (policy) {
      std::ofstream(root_ / "pinned");
      const auto file = root_ / "policy";
      init_.insert(init_.end(), {"--client-policy-file", file});
      std::ofstream(file) << "{}";
      fs::permissions(file, fs::perms::owner_read | fs::perms::owner_write);
      Run("init", false, init_);
      if (capacity) {
        std::ofstream(file) << Policy(4);
        Run("init", false, init_);
      }
      std::ofstream(file) << Policy();
      fs::permissions(file, fs::perms::others_read, fs::perm_options::add);
      Run("init", false, init_);
      fs::permissions(file, fs::perms::others_read, fs::perm_options::remove);
      fs::create_hard_link(file, root_ / "second");
      Run("init", false, init_);
      fs::remove(root_ / "second");
      Check(!fs::exists(path_), "invalid policy created state");
      if (legacy_rate) {
        auto v2 = Policy();
        v2.replace(0, v2.find(R"("fair_queue")"), R"({"version":2,)");
        const std::string field = R"(,"max_file_body_bytes":8192)";
        while (v2.find(field) != v2.npos)
          v2.erase(v2.find(field), field.size());
        std::ofstream(file) << v2;
      }
    }
    if (!gateway.empty()) {
      auto operations = Listen(0), entry = Listen(0);
      auto port = [&](const OwnedFd& socket) {
        Check(getsockname(socket.Get(), reinterpret_cast<sockaddr*>(&addr),
                          &size) == 0,
              "no gateway port");
        return ntohs(addr.sin_port);
      };
      listen_ = port(entry);
      const auto file = root_ / "ingress";
      init_.insert(init_.end(), {"--ingress-config", file});
      const auto contents =
          R"({"version":1,"binary":")" + gateway + R"(","sha256":")" +
          Hash(gateway) +
          R"(","tls":null,"policy":{"version":2,)"
          R"("listen_host":"127.0.0.1","listen_port":)" +
          std::to_string(listen_) +
          R"(,"server_name":"localhost","upstream_port":)" + init_[5] +
          R"(,"upstream_operations_port":)" + std::to_string(port(operations)) +
          R"(,"allowed_client_cidrs":["127.0.0.1/32"],"per_client_inflight":2,)"
          R"("global_inflight":4,"per_client_rps":10,"burst":10,"body_bytes":65536,)"
          R"("upstream_idle_seconds":30,"clients":[{"id":"user0","api_key":")" +
          std::string(40, 'A') + R"("},{"id":"user1","api_key":")" +
          std::string(40, 'B') + R"("}]}})";
      std::ofstream(file) << contents;
      fs::permissions(file, fs::perms::owner_read | fs::perms::owner_write);
      auto reject = [&](const std::string& value,
                        const std::string& replacement) {
        auto bad = contents;
        bad.replace(bad.find(value), value.size(), replacement);
        std::ofstream(file) << bad;
        Run("init", false, init_);
        Check(!fs::exists(path_), "bad ingress created state");
      };
      reject("127.0.0.1", "0.0.0.0");
      reject("user0", "absent");
      reject(std::string(40, 'A'), std::string(64, 'b'));
      reject(std::string(40, 'A'), std::string(40, 'B'));
      reject(Hash(gateway), std::string(64, '0'));
      // A regular executable with its correct digest can still be the
      // wrong reader for the inventory envelope.
      if (!legacy_rate) {
        const std::string other = fs::canonical("/proc/self/exe");
        auto mixed = contents;
        mixed.replace(mixed.find(gateway), gateway.size(), other);
        mixed.replace(mixed.find(Hash(gateway)), 64, Hash(other));
        std::ofstream(file) << mixed;
        Run("init", false, init_);
        Check(!fs::exists(path_), "mixed gateway initialized service");
      }
      std::ofstream(file) << contents;
    }
    if (objects) {
      std::ofstream(root_ / "objects");
      const auto input = root_ / "application.json";
      init_.insert(init_.end(), {"--application-state-config", input});
      std::string padded = kObjects;
      padded.resize(16384, ' ');
      for (const auto& bad : {std::string("null"), padded + " "}) {
        std::ofstream(input) << bad;
        Run("init", false, init_);
        Check(!fs::exists(path_), "bad application created state");
      }
      fs::remove(input);
      const auto valid = root_ / "valid-objects.json";
      std::ofstream(valid) << padded;
      fs::create_symlink(valid, input);
      Run("init", false, init_);
      Check(!fs::exists(path_), "linked application created state");
      fs::remove(input);
      fs::rename(valid, input);
    }
    if (models) {
      std::ofstream(root_ / "models");
      const auto file = root_ / "model-set.json";
      init_.insert(init_.end(), {"--model-profile-config", file});
      std::ofstream(file) << R"({"version":1,"native_asr":{"directory":"."}})";
      Run("init", false, init_);
      Check(!fs::exists(path_), "bad models created state");
      for (const auto& row : kWorkspaces) {
        std::ofstream(file) << WorkspaceProfile(row, row.first_mib - 1);
        Run("init", false, init_);
        Check(!fs::exists(path_), "unusable workspace created state");
      }
      std::ofstream(file) << kModelProfile;
    }
    Run("init", true, init_);
    if (models) fs::remove(root_ / "model-set.json");
    if (objects) {
      fs::remove(root_ / "application.json");
      std::cout << "PASS 16 KiB valid profile, oversize and symlink refusal\n";
    }
    if (capacity) fs::remove(root_ / "limits.json");
  }
  ~Fixture() {
    if (live_) {
      try {
        Run("stop");
      } catch (...) {
      }
    }
  }
  pid_t Spawn(std::string op, const std::vector<std::string>& extra = {}) {
    std::vector<std::string> args = {program_, "service", op, "--state", path_};
    args.insert(args.end(), extra.begin(), extra.end());
    std::vector<char*> ptrs;
    for (auto& s : args) ptrs.push_back(s.data());
    ptrs.push_back(nullptr);
    auto pid = fork();
    Check(pid >= 0, "fork failed");
    if (!pid) {
      int out = open((root_ / (op + ".out")).c_str(),
                     O_WRONLY | O_TRUNC | O_CREAT, 0600);
      if (out < 0 || dup2(out, 1) < 0) _exit(127);
      close(out);
      char* env[] = {nullptr};
      execve(ptrs[0], ptrs.data(), env);
      _exit(127);
    }
    return pid;
  }
  void Wait(pid_t pid, bool success) {
    int code;
    for (int i = 0; i < 220; ++i) {
      if (waitpid(pid, &code, WNOHANG) == pid) {
        Check(WIFEXITED(code) && WEXITSTATUS(code) == (success ? 0 : 1),
              "unexpected CLI exit");
        return;
      }
      usleep(50'000);
    }
    kill(pid, SIGTERM);
    waitpid(pid, &code, 0);
    throw std::runtime_error("CLI timeout");
  }
  Json Run(std::string op, bool success = true,
           const std::vector<std::string>& extra = {}) {
    if (op == "start" && success) live_ = true;
    Wait(Spawn(op, extra), success);
    if (!success) return {};
    if (op == "stop") live_ = false;
    std::ifstream in(root_ / (op + ".out"));
    std::string raw;
    Json response;
    Check(std::getline(in, raw) && w::Parse(raw, &response).ok(),
          "bad CLI JSON");
    return response;
  }
  template <typename Test>
  Json Until(Test test, int seconds = 10) {
    const auto end = Now() + seconds * 1'000'000'000ULL;
    do {
      usleep(150'000);
      auto reply = Run("status");
      if (test(reply)) return reply;
    } while (Now() < end);
    throw std::runtime_error("state timeout");
  }
  std::string ReadNative() const {
    std::ifstream input(path_ / "native.json");
    return std::string(std::istreambuf_iterator<char>(input), {});
  }
  void StorageIsolation() {
    const auto model = root_ / "main-model";
    const auto input = root_ / "objects.json";
    const auto profiles = root_ / "profiles.json";
    const auto aux = root_ / "aux";
    auto args = init_;
    path_ = root_ / "new-state";
    args[3] = model / "config.json";
    Run("init", false, args);
    Check(!fs::exists(path_), "lease inside the model accepted");
    args = init_;
    args.insert(args.end(), {"--application-state-config", input,
                             "--model-profile-config", profiles});
    std::ofstream(profiles)
        << Encode(w::Object(
               {{"version", w::Unsigned(1)},
                {"native_embedding",
                 w::Object({{"directory", w::String(aux)}})}}));
    auto configure = [&](const std::string& path) {
      auto objects = Parse(kObjects);
      for (auto& [key, value] : objects.object)
        if (key == "directory") value = w::String(path);
      std::ofstream(input) << Encode(objects);
    };
    for (const auto& path : {model, model / "objects", aux / "store",
                             root_, fs::path(model.string() + "//data/")}) {
      configure(path);
      Run("init", false, args);
      Check(!fs::exists(path_), "overlapping application storage accepted");
    }
    const auto sibling = root_ / "main-model-objects";
    configure(sibling);
    Run("init", true, args);
    Run("check");
    Check(!fs::exists(sibling) && !fs::exists(aux),
          "manager touched auxiliary storage");
    std::cout << "PASS separate model, state, lease and object paths\n";
  }
  void Inventory() {
    const auto model = root_ / "main-model";
    const auto original = ReadNative();
    auto version = Run("version-status");
    const auto pin = *version.Find("model_inventory");
    Check(Integer(pin, "model_files") == 3 &&
              Integer(pin, "model_assets") == 5 &&
              Encode(pin) == Encode(ModelInventory(model)),
          "unexpected model inventory");
    const auto state = path_;
    path_ = model / "forbidden";
    Run("init", false, init_);
    Check(!fs::exists(path_), "state created under model");
    path_ = root_ / "rejected";
    fs::create_symlink("config.json", model / "extra.json");
    Run("init", false, init_);
    fs::remove(model / "extra.json");
    fs::create_directory_symlink(root_, model / "linked");
    Run("init", false, init_);
    fs::remove(model / "linked");
    auto subdir = model / "mtp";
    fs::create_directory(subdir);
    for (int i = 0; i < 252; ++i)
      std::ofstream(subdir / (std::to_string(i) + ".bin")) << 'x';
    Run("init", false, init_);
    Check(!fs::exists(path_), "rejected inventory created state");
    path_ = state;
    const auto ledger = Hash(path_ / "native-ledger.json");
    fs::remove(subdir / "0.bin");
    Check(Integer(ModelInventory(model), "model_assets") == 256,
          "inclusive inventory limit");
    Run("check", false);
    Run("start", false);
    Check(!fs::exists(root_ / "executed") && ReadNative() == original &&
              Hash(path_ / "native-ledger.json") == ledger,
          "input drift changed state or ran the model");
    fs::remove_all(subdir);
    Run("check");
    // A state produced before inventory binding must keep its exact scope.
    auto payload = *Parse(original).Find("payload");
    const auto local = *payload.Find("local");
    auto replace = [&](const Json& data) {
      std::ofstream(path_ / "native.json") << Encode(w::Object(
          {{"payload", data}, {"sha256", w::String(Digest(Encode(data)))}}));
    };
    for (auto& [key, value] : payload.object)
      if (key == "inventory") value = {};
    replace(payload);
    Run("version-status", false);
    replace(local);
    Check(Run("version-status").Find("model_inventory")->IsNull(),
          "old state was implicitly qualified");
    Run("rebind-model", false,
        {"--expected-selection", Text(Run("version-status"), "selection"),
         "--model-dir", model});
    Run("check");
    Run("start");
    Until([](const Json& r) { return r.GetBool("business_ready"); });
    Run("stop");
    std::ofstream(path_ / "native.json") << original;
    Run("start");
    auto active =
        Until([](const Json& r) { return r.GetBool("business_ready"); });
    std::ofstream(model / "tokenizer.json") << "[]";
    Run("check", false);
    const auto latest = Run("status");
    Check(latest.GetBool("business_ready") &&
              Integer(latest, "model_pid") == Integer(active, "model_pid"),
          "offline metadata drift interrupted a healthy generation");
    Check(Run("stop").GetBool("cleanup_confirmed"),
          "operator stop failed after metadata drift");
    Run("start", false);
    Check(ReadNative() == original, "model identity silently replaced");
    std::cout << "PASS model inventory, links, bounds, legacy and live stop\n";
  }
  void InventoryDrift() {
    const auto model = root_ / "main-model";
    std::ofstream(root_ / "visibility") << "unknown";
    const auto pid = Spawn("run");
    live_ = true;
    Until([](const Json& r) {
      return r.GetString("state") == "WAIT_DEPENDENCY";
    });
    fs::rename(model / "weights.safetensors", root_ / "saved");
    fs::copy_file(root_ / "saved", model / "weights.safetensors");
    auto failed = Until(
        [](const Json& r) { return r.GetString("state") == "QUARANTINED"; });
    const auto* health = failed.Find("controller_health");
    Check(!fs::exists(root_ / "executed") &&
              Integer(failed, "model_generation") == 0 && health &&
              health->GetString("reason") == "identity_invalid" &&
              Run("stop").GetString("quarantine") == "identity_invalid",
          "replaced shard was not caught before a grant");
    Wait(pid, true);
    path_ = root_ / "incomplete";
    fs::remove(model / "ple/table.bin");
    Run("init", false, init_);
    Check(!fs::exists(path_), "model without PLE accepted");
    std::cout << "PASS missing PLE and prelaunch shard replacement\n";
  }
  void PortableModel() {
    using profiles::Canonical;
    using profiles::Member;
    const auto source = root_ / "main-model";
    auto fail = [](auto test) {
      try {
        test();
      } catch (const std::exception&) {
        return;
      }
      throw std::runtime_error("accepted an invalid model deployment");
    };
    auto extra = Parse(kAudioProfile);
    extra.object.emplace_back("native_embedding",
                              Member(Parse(kModelProfile), "native_embedding"));
    auto a = NormalizeModels(extra);
    auto relocated = Encode(extra);
    for (auto i = relocated.find("/absent"); i != std::string::npos;
         i = relocated.find("/absent"))
      relocated.replace(i, 7, "/mounted");
    auto b = NormalizeModels(Parse(relocated));
    auto sealed = PortableSettings(a);
    Check(
        Canonical(sealed) == Canonical(PortableSettings(b)) &&
            Canonical(sealed).find("directory") == std::string::npos &&
            Canonical(a) == Canonical(ManagedModelProfile(a)) &&
            Canonical(a) == Canonical(profiles::ModelSettings(a, sealed, {})) &&
            Canonical(b) ==
                Canonical(profiles::ModelSettings(sealed, sealed, b)),
        "managed auxiliary placement did not roundtrip");
    fail([&] { profiles::ModelSettings(a, sealed, b); });
    auto altered = relocated;
    altered.replace(altered.find("75"), 2, "74");
    fail([&] {
      profiles::ModelSettings(sealed, sealed, NormalizeModels(Parse(altered)));
    });
    const auto record = registration::ModelBinding(path_, source, b);
    const auto data = Canonical(record) + "\n";
    const auto& content = Member(record, "content");
    // The controller and engine can only be paired under the same model
    // identity. Keep the old program layout readable without mixing formats.
    const auto pin = w::String(std::string(64, '5'));
    auto files = w::Object({});
    for (auto name : package::kControl)
      files.object.emplace_back(std::string("bin/") + name, pin);
    for (auto name :
         {"gateway-policy.json", "profile-primary.json", "profile-light.json"})
      files.object.emplace_back(name, pin);
    auto images = w::Object({});
    auto workers = w::Object({});
    for (auto name : package::kLive) {
      images.object.emplace_back(name, pin);
      workers.object.emplace_back(name, pin);
    }
    for (auto name :
         {"q4t", "q4t.release.json", "acceptance.json", "client-policy.json"})
      images.object.emplace_back(name, pin);
    const auto live = w::Object({{"profile", w::String("q4t-live-workers-v1")},
                                 {"engine_sha256", pin},
                                 {"files", workers}});
    const auto pair = package::Images(package::Control(files), live);
    const auto pair_pin = w::String(package::Pin(pair));
    files.object.emplace_back("images.json", pair_pin);
    auto controller = [&](bool portable) {
      return w::Object(
          {{"version", w::Unsigned(portable ? 30 : 29)},
           {"profile", w::String(portable ? "q4t-service-recovery-v30"
                                          : "q4t-service-recovery-v29")},
           {"weight_shards_rehashed", w::Boolean(portable)},
           {"model_assets", portable ? content : w::Object({})},
           {"images_sha256", pair_pin},
           {"files", files}});
    };
    auto engine = [&](bool portable, const Json& sha) {
      return w::Object({{"version", w::Unsigned(portable ? 13 : 12)},
                        {"weight_shards_rehashed", w::Boolean(portable)},
                        {portable ? "model_content_sha256" : "model_dir", sha},
                        {"files", images},
                        {"live_workers", live}});
    };
    auto current = engine(true, Member(content, "sha256"));
    auto legacy = engine(false, w::String(source));
    Check(Canonical(package::Binding(controller(true), current)) ==
                  Canonical(pair) &&
              Canonical(package::Binding(controller(false), legacy)) ==
                  Canonical(pair),
          "expected managed program binding");
    fail([&] { package::Binding(controller(true), legacy); });
    fail([&] { package::Binding(controller(false), current); });
    fail([&] { package::Binding(controller(true), engine(true, pin)); });
    current.object.emplace_back("model_dir", w::String(source));
    fail([&] { package::Binding(controller(true), current); });
    std::cout << "PASS v29/v12 and v30/v13 pairs, mixed formats, digest and "
                 "directory override\n";
    const auto parsed = registration::ParseModelBinding(data, path_, content);
    Check(Canonical(Member(parsed, "models")) == Canonical(b),
          "admin document lost nested model locations");
    fail([&] { registration::ParseModelBinding(data, root_, content); });
    fail([&] { registration::ParseModelBinding(data + "\n", path_, content); });
    fail([&] { registration::VerifyModelBinding(path_, source, content); });
    Settings merged{};
    merged.model = source;
    merged.models = b;
    merged.directory = path_;
    merged.lease = root_ / "lease";
    merged.application = NormalizeApplication(Parse(kObjects), path_);
    CheckModelPlacement(merged);
    auto overlap = [&](auto change) {
      auto invalid = merged;
      change(invalid);
      fail([&] { CheckModelPlacement(invalid); });
    };
    overlap([&](auto& s) { s.lease = source / "gpu.lock"; });
    overlap([](auto& s) { s.lease = "/mounted/aligner/lock"; });
    overlap([](auto& s) { s.directory = "/mounted"; });
    overlap([](auto& s) { s.directory = "/mounted/speaker/state"; });
    overlap([&](auto& s) {
      s.application = {};
      s.model = path_ / ".local/state/q4t/objects/model";
    });
    auto objects = [&](const std::string& dir) {
      auto cfg = Parse(kObjects);
      for (auto& [name, value] : cfg.object)
        if (name == "directory") value = w::String(dir);
      return NormalizeApplication(cfg, path_);
    };
    overlap([&](auto& s) { s.application = objects(source / "objects"); });
    overlap([&](auto& s) { s.application = objects(root_); });
    overlap([&](auto& s) { s.application = objects("/mounted/separator/io"); });
    merged.application = objects(source.string() + "-other");
    CheckModelPlacement(merged);
    fail([&] { registration::ModelBinding("/mounted", source, b); });
    std::cout << "PASS state, lease, object and nested model separation\n";

    // A deferred launch still owns its original inventory. Even a second
    // valid deployment of identical bytes must not retarget its grant.
    auto retry = [&](const Json& latest) {
      registration::CheckLaunchBinding(latest, Member(record, "inventory"), b);
    };
    retry(parsed);
    auto alternate = registration::ModelBinding(path_, source, a);
    fail([&] { retry(alternate); });
    fail([&] { retry(Json{}); });
    const auto part = source / "weights.safetensors";
    fs::rename(part, root_ / "prior-shard");
    fs::copy_file(root_ / "prior-shard", part);
    auto replaced = registration::ModelBinding(path_, source, b);
    Check(Canonical(Member(replaced, "content")) == Canonical(content),
          "deferred placement test changed the model");
    fail([&] { retry(replaced); });
    std::cout
        << "PASS deferred launch rejects missing, moved and replaced inputs\n";
    auto faults = [&](const Json& assets, const Json& cfg) {
      return managed::FaultKeys::From(std::string(64, '2'), assets,
                                      PortableSettings(cfg));
    };
    const auto first = faults(content, a);
    Check(first.ple == faults(content, b).ple &&
              first.cuda == faults(content, b).cuda &&
              first.unknown == faults(content, b).unknown,
          "deployment location reset a fault key");
    auto file = source / "weights.safetensors";
    std::ofstream(file) << std::string(16384, 'a');
    auto good = MeasureModel(source);
    VerifyModelContent(source, good.content);
    const auto time = fs::last_write_time(file);
    std::fstream(file, std::ios::in | std::ios::out).seekp(8192).put('b');
    fs::last_write_time(file, time);
    auto wrong = MeasureModel(source);
    Check(Canonical(good.content) != Canonical(wrong.content) &&
              faults(good.content, a).ple != faults(wrong.content, b).ple,
          "interior bytes not covered");
    fail([&] { VerifyModelContent(source, good.content); });
    fail([&] { registration::ParseModelBinding(data, path_, wrong.content); });
    auto index = source / "model.safetensors.index.json";
    std::ofstream(index) << R"({"weight_map":{"x":"../weights.safetensors"}})";
    fail([&] { MeasureModel(source); });
    std::ofstream(index) << R"({"weight_map":{"x":"weights.safetensors"}})";
    MeasureModel(source);
    std::cout << "PASS portable identity, nine auxiliary paths, approval, "
                 "drift and fault keys\n";
  }

  void AuxiliaryRelocation() {
    const auto config = root_ / "new-profile.json";
    auto move = [&](bool success) {
      return Run("rebind-model", success,
                 {"--expected-selection",
                  Text(Run("version-status"), "selection"), "--model-dir",
                  root_ / "main-model", "--model-profile-config", config});
    };
    std::string input = kModelProfile;
    auto changed = input;
    changed.replace(changed.find("thor"), 4, "other");
    std::ofstream(config) << changed;
    move(false);
    input.replace(input.find("absent"), 6, "mounted");
    std::ofstream(config) << input;
    move(true);
    Check(ReadNative().find("/mounted/vector data") != std::string::npos,
          "optional model path not updated");
    Run("check");
    std::cout << "PASS optional location changed, alias override refused\n";
  }
  void LegacyRelocation() {
    const auto before = root_ / "main-model";
    const auto after = root_ / "other";
    fs::copy(before, after, fs::copy_options::recursive);
    const auto pin = path_ / "model-content.json";
    const auto expected = Hash(pin);
    const auto id = Text(Run("version-status"), "selection");
    const auto original = ReadNative();
    const auto ledger = Hash(path_ / "native-ledger.json");
    auto move = [&](bool ok) {
      return Run("rebind-model", ok,
                 {"--expected-selection", id, "--model-dir", after});
    };
    fs::rename(pin, root_ / "original");
    fs::create_symlink(root_ / "original", pin);
    move(false);
    fs::remove(pin);
    Check(!Run("version-status").Has("model_content"),
          "legacy instance has a content receipt");
    fs::rename(before, root_ / "missing");
    move(false);
    fs::rename(root_ / "missing", before);
    fs::rename(after / "weights.safetensors", root_ / "saved");
    std::ofstream(after / "weights.safetensors") << "unexpected";
    move(false);
    Check(!fs::exists(pin) && ReadNative() == original,
          "failed enrollment modified legacy state");
    fs::rename(root_ / "saved", after / "weights.safetensors");
    move(true);
    Check(Hash(pin) == expected &&
              Hash(path_ / "native-ledger.json") == ledger &&
              Load(path_).model == after,
          "legacy migration changed checkpoint or ledger");
    std::cout << "PASS legacy enrollment requires verified original and copy\n";
  }
  void Relocation() {
    const auto before = root_ / "main-model";
    const auto after = root_ / "new-volume";
    fs::copy(before, after, fs::copy_options::recursive);
    Check(!fs::equivalent(before / "weights.safetensors",
                          after / "weights.safetensors"),
          "fixture must use independent inodes");
    const auto original = fs::canonical("/proc/self/exe");
    const auto pair = root_ / "alternate";
    fs::create_directory(pair);
    fs::copy_file(original, pair / "q4t");
    fs::copy_file(original.parent_path() / "q4t-guardian",
                  pair / "q4t-guardian");
    program_ = pair / "q4t";
    auto status =
        Run("upgrade", true,
            {"--expected-selection", Text(Run("version-status"), "selection"),
             "--engine-sha256", Hash(program_), "--guardian-sha256",
             Hash(pair / "q4t-guardian")});
    const auto id = Text(status, "selection");
    const auto ledger = Hash(path_ / "native-ledger.json");
    const auto bytes = ReadNative();
    const auto digest = profiles::Canonical(*status.Find("model_content"));
    auto move = [&](const fs::path& path, bool ok = false) {
      return Run("rebind-model", ok,
                 {"--expected-selection", id, "--model-dir", path});
    };
    Run("model-binding", false, {"--model-dir", after});
    const auto config = root_ / "managed-models.json";
    auto full = Parse(kAudioProfile);
    std::ofstream(config) << Encode(full);
    Run("model-binding", false,
        {"--model-dir", after, "--model-profile-config", config});
    full.object.emplace_back(
        "native_embedding",
        profiles::Member(Parse(kModelProfile), "native_embedding"));
    std::ofstream(config) << Encode(full);
    auto binding =
        Run("model-binding", true,
            {"--model-dir", after, "--model-profile-config", config});
    Check(profiles::Canonical(*binding.Find("content")) == digest &&
              Text(binding, "model_dir") == after &&
              Text(*binding.Find("inventory"), "model_assets_sha256") !=
                  Text(*status.Find("model_inventory"), "model_assets_sha256"),
          "physical identity confused with portable digest");
    fs::rename(before, root_ / "offline");
    Run("check", false);
    for (const auto& name : {"guardian.lock", "writer.lock"}) {
      auto lock = Lock(Load(path_), name);
      move(after);
    }
    const auto shard = after / "weights.safetensors";
    const auto saved = root_ / "saved";
    fs::rename(shard, saved);
    move(after);
    fs::create_symlink(saved, shard);
    move(after);
    fs::remove(shard);
    std::ofstream(shard) << "[]";
    fs::last_write_time(shard, fs::last_write_time(saved));
    move(after);
    fs::rename(saved, shard);
    fs::create_directory_symlink(after, root_ / "alias");
    move(root_ / "alias");
    std::ofstream(after / "extra.bin") << "{}";
    move(after);
    fs::remove(after / "extra.bin");
    Check(ReadNative() == bytes && Hash(path_ / "native-ledger.json") == ledger,
          "a refused move changed selection or history");
    auto changed = move(after, true);
    move(after);  // stale selection
    Check(Text(changed, "selection") != id &&
              profiles::Canonical(*changed.Find("model_content")) == digest &&
              Load(path_).model == after &&
              ReadNative().find(before) == std::string::npos &&
              changed.Find("previous")->IsObject() &&
              Hash(path_ / "native-ledger.json") == ledger,
          "move failed to preserve both programs and ledger");
    Run("check");
    auto restored = Run("rollback", true,
                        {"--expected-selection", Text(changed, "selection")});
    program_ = original;
    Check(Load(path_).model == after &&
              Hash(path_ / "native-ledger.json") == ledger,
          "rollback resurrected old model path");
    std::cout << "PASS relocation, paired rollback, stale, locks, links, "
                 "missing and wrong bytes\n";
    std::ofstream(root_ / "visibility") << "idle";
    const auto started = Run("start");
    Run("rebind-model", false,
        {"--expected-selection", Text(restored, "selection"), "--model-dir",
         root_ / "offline"});
    OwnedFd pin;
    Check(OpenProcess({static_cast<pid_t>(Integer(started, "model_pid")),
                       Integer(started, "model_start_ticks")},
                      &pin)
                  .ok() &&
              SignalProcess(pin.Get(), SIGKILL).ok(),
          "fixture fault failed");
    Until(
        [](const Json& r) {
          return Integer(r, "model_generation") == 2 &&
                 r.GetBool("business_ready");
        },
        16);
    const auto stop = Run("stop");
    Check(stop.GetBool("stop_durable") && stop.GetBool("cleanup_confirmed"),
          "relocated model failed to stop");
    const auto recovered = Hash(path_ / "native-ledger.json");
    Run("rebind-model", true,
        {"--expected-selection", Text(restored, "selection"), "--model-dir",
         root_ / "offline"});
    Check(Hash(path_ / "native-ledger.json") == recovered,
          "relocation reset fault history");
    std::cout << "PASS live move refused, replacement generation ready, "
                 "history preserved\n";
  }
  void Clients(bool wrong) {
    const auto file = root_ / "policy";
    const auto initial = Run("version-status");
    const auto pin = Text(initial, "client_policy_sha256");
    Check(pin == Hash(file) &&
              Encode(initial).find(std::string(64, 'b')) == std::string::npos &&
              ReadNative().find(std::string(64, 'b')) == std::string::npos,
          "policy pin missing or secret in state");
    if (wrong) {
      std::ofstream(root_ / "wrong");
      auto pid = Spawn("run");
      live_ = true;
      auto failed = Until([](const Json& r) {
        Check(!r.GetBool("business_ready"), "wrong client policy accepted");
        return r.GetString("state") == "QUARANTINED" &&
               r.Find("model_pid")->IsNull();
      });
      Check(Integer(failed, "model_generation") == 1 &&
                Run("stop").GetString("quarantine") == "client_policy_mismatch",
            "wrong client policy did not quarantine");
      Wait(pid, true);
      Run("start", false);
      std::cout << "PASS wrong client policy quarantined without restart\n";
      return;
    }
    const auto ledger = Hash(path_ / "native-ledger.json");
    std::ofstream(file) << Policy(1);
    Run("check", false);
    Run("start", false);
    Check(Hash(path_ / "native-ledger.json") == ledger &&
              !fs::exists(root_ / "executed"),
          "changed policy consumed launch");
    std::ofstream(file) << Policy();
    Run("check");
    Check(Run("start").GetBool("business_ready"), "pinned launch failed");
    fs::rename(file, root_ / "saved");
    Check(Run("status").GetBool("business_ready"),
          "removed policy disturbed healthy process");
    Run("stop");
    Run("start", false);
    fs::create_symlink(root_ / "saved", file);
    Run("start", false);
    fs::remove(file);
    fs::rename(root_ / "saved", file);
    Check(Run("start").GetBool("business_ready") &&
              fs::file_size(root_ / "queried") == 12,
          "restarted without checking policy");
    Run("stop");
    std::cout << "PASS pinned clients, private input, restart and stop\n";
  }
  Json Propose(std::string_view name, std::string_view user0,
               std::string_view user1 = "B", bool accept = true,
               const std::string& id = SystemId("uuid")) {
    const auto keys = root_ / "keys";
    auto list = [](std::string_view values) {
      std::string raw;
      for (char c : values) {
        if (!raw.empty()) raw += ',';
        raw += '"' + std::string(c == 'b' ? 64 : 40, c) + '"';
      }
      return "[" + raw + "]";
    };
    std::ofstream(keys)
        << R"({"version":1,"clients":[{"id":"user0","api_keys":)" << list(user0)
        << R"(},{"id":"user1","api_keys":)" << list(user1) << "}]}";
    fs::permissions(keys, fs::perms::owner_read | fs::perms::owner_write);
    const auto proposal = root_ / name;
    auto result =
        Run("access-propose", accept,
            {"--keys", keys, "--proposal", proposal, "--request-id", id});
    fs::remove(keys);
    if (accept) {
      std::ifstream file(proposal);
      std::string data((std::istreambuf_iterator<char>(file)), {});
      Check(result.GetBool("proposed") && Text(result, "request_id") == id &&
                !result.GetBool("committed", true),
            "bad key proposal");
      for (char marker : {'A', 'B', 'C', 'D'})
        Check(data.find(std::string(40, marker)) == data.npos,
              "plaintext key proposal");
    }
    return result;
  }

  Json Apply(std::string_view name, bool success = true) {
    return Run("access-apply", success,
               {"--proposal", root_ / name, "--wait-seconds", "3"});
  }

  void LostLimitsReply() {
    fs::permissions(root_, fs::perms::owner_all);
    const auto s = Load(path_);
    const auto input = root_ / "input";
    const auto proposal = root_ / "delayed";
    std::ofstream(input) << Encode(
        w::Object({{"version", w::Unsigned(1)},
                   {"clients", *Parse(Policy(3)).Find("clients")}}));
    fs::permissions(input, fs::perms::owner_read | fs::perms::owner_write);
    ProposeLimits(s, input, proposal, SystemId("uuid"));
    Run("start");
    Until([](const Json& r) { return r.GetBool("business_ready"); });
    std::ofstream(root_ / "delay-reply") << "once";
    ApplyLimits(s, proposal);
    const auto published = root_ / "published";
    for (int i = 0; i < 500 && !fs::exists(published); ++i) usleep(10'000);
    Check(fs::exists(published), "no delayed publication");
    usleep(260'000);
    Run("stop");
    const auto plan =
        PlanUsage(s, Meter(ReadLimits(s)), 2, SystemId("boot_id"), Now());
    q4t::server::ClientRateState snapshot;
    Check(plan.exact &&
              q4t::server::ParseClientRateState(plan.payload, &snapshot).ok() &&
              snapshot.policy_revision == 6 && snapshot.clients.size() == 3 &&
              snapshot.clients.at(0).usage.requests == 1 &&
              snapshot.clients.at(0).batch_usage.requests == 1,
          "lost seal after delayed publication reply");
    std::cout << "PASS planned stop seals a published but unanswered update\n";
  }
  void LimitsContract() {
    fs::permissions(root_, fs::perms::owner_all);
    const auto s = Load(path_);
    const auto file = path_ / "native-limits.json";
    const auto saved = root_ / "saved";
    Check(s.managed_limits && !Run("limits-status").GetBool("live_applied"),
          "limits bootstrap");
    fs::rename(file, saved);
    Run("limits-status", false);
    Run("check", false);
    Run("start", false);
    fs::rename(saved, file);
    const auto input = root_ / "input";
    auto rows = [](int n) { return *Parse(Policy(n)).Find("clients"); };
    auto propose = [&](const char* name, const Json& clients, int version,
                       bool ok = true) {
      std::ofstream(input) << Encode(
          w::Object({{"version", w::Unsigned(1)},
                     {"clients", clients},
                     {"policy_version", w::Unsigned(version)}}));
      fs::permissions(input, fs::perms::owner_read | fs::perms::owner_write);
      return Run("limits-propose", ok,
                 {"--limits", input, "--proposal", root_ / name});
    };
    auto apply = [&](const char* name, bool ok = true) {
      return Run("limits-apply", ok,
                 {"--proposal", root_ / name, "--wait-seconds", "5"});
    };
    auto set = [](Json& clients, const char* key, uint64_t n) {
      for (auto& row : clients.array)
        for (auto& [name, value] : row.object)
          if (name == key) value = w::Unsigned(n);
    };
    auto shuffled = rows(2);
    std::swap(shuffled.array[0], shuffled.array[1]);
    propose("bad", shuffled, 4, false);
    propose("bad", rows(1), 4, false);
    propose("bad", rows(4), 4, false);
    auto large = rows(2);
    set(large, "max_inflight", 4);
    propose("bad", large, 4, false);
    auto legacy = rows(2);
    for (auto& row : legacy.array)
      std::erase_if(row.object, [](const auto& item) {
        return item.first == "max_file_body_bytes";
      });
    propose("bad", legacy, 3, false);
    auto aligned = rows(2);
    set(aligned, "max_file_body_bytes", 65536);
    auto first = propose("aligned", aligned, 4);
    propose("stale", aligned, 4);
    {
      auto lock = Lock(s, "limits.lock");
      apply("aligned", false);
    }
    auto result = apply("aligned");
    Check(result.GetBool("durable") && !result.GetBool("live_applied") &&
              !result.GetBool("replayed") &&
              apply("aligned").GetBool("replayed"),
          "offline commit receipt");
    apply("stale", false);
    const auto id = Text(first, "request_id");
    auto status = Run("limits-status", true, {"--request-id", id});
    Check(Integer(*status.Find("receipt"), "revision") == 6 &&
              Encode(status).find(std::string(64, 'b')) == std::string::npos,
          "limits receipt");
    std::cout
        << "PASS limits ownership, fair capacity, lock, replay and conflict\n";
    propose("legacy", legacy, 3);
    apply("legacy");
    set(legacy, "max_body_bytes", 32768);
    propose("later", legacy, 3);
    apply("later");
    Run("start");
    const auto started =
        Until([](const Json& r) { return r.GetBool("business_ready"); });
    status = Run("limits-status");
    Check(status.GetBool("live_applied") &&
              Integer(*status.Find("live"), "revision") == 8 &&
              Run("usage-status").Find("live")->GetBool("recovered"),
          "cold policy before usage");
    std::cout
        << "PASS approved v4 to v3 path before admission and usage restore\n";
    fs::rename(file, saved);
    Run("limits-status", false);
    Check(Forward('A').ends_with("authorized"), "limits loss stopped model");
    fs::rename(saved, file);
    auto added = rows(3);
    propose("new", added, 4);
    const auto update = apply("new");
    Check(update.GetBool("live_applied") && apply("new").GetBool("replayed") &&
              Integer(*update.Find("live"), "model_pid") ==
                  Integer(started, "model_pid") &&
              update.Find("live")->GetArray("clients")->array.size() == 3,
          "online policy update");
    std::cout
        << "PASS online limits, added slot and unavailable store isolation\n";
    Run("stop");
    Check(Integer(*Run("usage-status").Find("durable"), "policy_revision") == 9,
          "wrong usage version");
    set(added, "requests_per_minute", 3);
    propose("offline", added, 4);
    apply("offline");
    const auto meter = Meter(ReadLimits(s));
    const auto boot = SystemId("boot_id");
    const auto record = ReadUsageRecord(s);
    auto corrupt = record;
    for (auto& [key, snapshot] : corrupt.object)
      if (key == "snapshot")
        for (auto& [field, data] : snapshot.object)
          if (field == "policy_sha256") data = w::String(std::string(64, 'a'));
    WriteUsageRecord(s, corrupt);
    Check(!PlanUsage(s, meter, 2, boot, Now()).exact, "unknown policy trusted");
    WriteUsageRecord(s, record);
    Check(PlanUsage(s, meter, 2, boot, Now()).exact, "prior policy lost");
    Run("start");
    Check(Run("limits-status").GetBool("live_applied") &&
              Text(Run("usage-status"), "continuity") == "same_boot_exact",
          "prior limits handoff");
    Run("stop");
    std::cout << "PASS prior receipt handoff and unknown policy fallback\n";
    // Version 10 is the second generation's usage source. It must match
    // through receipt 128 and lose exact recovery after eviction.
    const auto saved_id = Text(ReadPrivate(root_ / "offline"), "request_id");
    const auto later = root_ / "later-proposal";
    for (int i = 1; i <= 128; ++i) {
      ProposeLimits(s, input, later, SystemId("uuid"));
      ApplyLimits(s, later);
      fs::remove(later);
      if (i >= 127) {
        const auto status = DescribeLimits(s, saved_id);
        const auto plan = PlanUsage(s, Meter(ReadLimits(s)), 3, boot, Now());
        Check(status.Has("receipt_known") &&
                  status.GetBool("receipt_known") == (i == 127) &&
                  status.Find("receipt")->IsObject() == (i == 127) &&
                  plan.exact == (i == 127),
              "prior limit receipt recovery boundary");
      }
    }
    apply("offline", false);
    std::cout << "PASS limits receipt expiry closes exact recovery at 129\n";
  }
  void AccessHistory() {
    fs::permissions(root_, fs::perms::owner_all);
    // Exercise the existing key-only v2 profile with no limits record.
    auto profile = *Parse(ReadNative()).Find("payload");
    for (auto& [key, value] : profile.object)
      if (key == "format") value = w::String("q4t-local-ingress-v2");
    std::ofstream(path_ / "native.json")
        << Encode(w::Object({{"payload", profile},
                             {"sha256", w::String(Digest(Encode(profile)))}}));
    fs::remove(path_ / "native-limits.json");
    fs::remove(path_ / "limits.lock");
    const auto state = Load(path_);
    Check(!state.managed_limits, "v2 implicitly upgraded");
    Run("check");
    Run("limits-status", false);
    const auto keys = root_ / "keys";
    const auto proposal = root_ / "proposal";
    const auto first = root_ / "first";
    const auto initial = Hash(path_ / "native.json");
    const auto ledger = Hash(path_ / "native-ledger.json");
    std::ofstream(keys)
        << R"({"version":1,"clients":[{"id":"user0","api_keys":[]},{"id":"user1","api_keys":[]}]})";
    fs::permissions(keys, fs::perms::owner_read | fs::perms::owner_write);
    std::string oldest, second;
    for (uint64_t revision = 1; revision <= 129; ++revision) {
      const auto request = SystemId("uuid");
      const auto dest = revision == 1 ? first : proposal;
      ProposeAccess(state, keys, dest, request);
      auto receipt = ApplyAccess(state, dest);
      Check(Integer(receipt, "revision") == revision, "receipt chain failure");
      if (revision == 1)
        oldest = request;
      else
        fs::remove(dest);
      if (revision == 2) second = request;
      if (revision == 128)
        Check(DescribeAccess(state, oldest).Find("receipt")->IsObject(),
              "oldest receipt evicted early");
    }
    Check(DescribeAccess(state, oldest).Find("receipt")->IsNull() &&
              DescribeAccess(state, second).Find("receipt")->IsObject(),
          "wrong access receipt evicted");
    const auto pin = Hash(path_ / "native-access.json");
    Apply("first", false);
    Check(Hash(path_ / "native-access.json") == pin,
          "evicted proposal changed access");
    std::cout << "PASS 128 receipt boundary and expired proposal rejection\n";

    const auto current = fs::canonical("/proc/self/exe");
    const auto alternate = root_ / "candidate";
    fs::create_directory(alternate);
    const auto engine = alternate / "q4t";
    const auto guardian = alternate / "q4t-guardian";
    fs::copy_file(current, engine);
    fs::copy_file(current.parent_path() / "q4t-guardian", guardian);
    const auto id = Text(Run("version-status"), "selection");
    program_ = engine;
    const auto step = Run("upgrade", true,
                          {"--expected-selection", id, "--engine-sha256",
                           Hash(engine), "--guardian-sha256", Hash(guardian)});
    auto verify = [&] {
      Run("check");
      const auto result = Run("access-status");
      const auto& access = *result.Find("durable");
      Check(Integer(access, "revision") == 129 &&
                Integer(access, "active_keys") == 0 &&
                Integer(access, "revoked_clients") == 2 &&
                Hash(path_ / "native-access.json") == pin &&
                Hash(path_ / "native-ledger.json") == ledger,
            "pair switch changed access or ledger");
    };
    verify();
    Run("rollback", true, {"--expected-selection", Text(step, "selection")});
    program_ = current;
    verify();
    Check(Hash(path_ / "native.json") == initial,
          "rollback changed native settings");
    std::cout
        << "PASS paired v2 upgrade and rollback retain both revocations\n";
  }
  void AccessStore() {
    const auto file = path_ / "native-access.json";
    const auto original = ReadNative();
    auto old = Load(path_);
    Check(!old.access_id.empty(), "missing access store");
    fs::permissions(root_, fs::perms::owner_all);
    Json envelope;
    Check(w::Parse(original, &envelope).ok(), "invalid native state");
    auto fixed = *envelope.Find("payload");
    std::erase_if(fixed.object, [](const auto& row) {
      return row.first == "access_id" || row.first == "internal_key_hash" ||
             row.first == "ingress_binary_hash";
    });
    for (auto& [key, value] : fixed.object)
      if (key == "format") value = w::String("q4t-local-ingress-v1");
    std::ofstream(path_ / "native.json") << Encode(w::Object(
        {{"payload", fixed}, {"sha256", w::String(Digest(Encode(fixed)))}}));
    Run("check");
    Run("access-status", false);
    std::ofstream(path_ / "native.json") << original;
    const auto ledger = Hash(path_ / "native-ledger.json");
    fs::rename(file, root_ / "saved");
    Run("check", false);
    Run("start", false);
    Run("access-status", false);
    fs::create_symlink(root_ / "saved", file);
    Run("start", false);
    fs::remove(file);
    std::ofstream(file) << "{}";
    Run("start", false);
    fs::remove(file);
    fs::rename(root_ / "saved", file);
    Check(ledger == Hash(path_ / "native-ledger.json"),
          "invalid access consumed a grant");
    std::cout << "PASS fixed-state compatibility and missing or corrupt access "
                 "fail closed\n";
    auto policy = ReadAccess(old);
    for (size_t k = policy.key_owners.size(); k < ingress::kAccessHistory; ++k)
      policy.key_owners.emplace(Digest(std::to_string(k)), "user0");
    const auto bytes = EncodeAccess(policy);
    ingress::AccessPolicy decoded;
    Check(bytes.size() > w::kMaxFrame &&
              ingress::ParseAccessPolicy(bytes, &decoded).ok() &&
              AccessPolicyDigest(policy) == AccessPolicyDigest(decoded),
          "large access history lost");
    policy.key_owners.emplace(Digest("overflow"), "user0");
    Check(!ValidateAccessPolicy(policy).ok(), "unbounded access history");
    std::cout << "PASS full 4096-key history beyond control frame and overflow "
                 "refusal\n";
    auto proposal = Propose("first", "AC");
    auto id = Text(proposal, "request_id");
    Propose("stale", "A");
    Propose("conflict", "C", "B", true, id);
    Propose("first", "D", "B", false);
    Propose("duplicate", "AA", "B", false);
    Propose("large", "ABCDE", "B", false);
    Propose("internal", "b", "B", false);
    Propose("other", "A", "A", false);
    {
      auto lock = Lock(old, "access.lock");
      Apply("first", false);
    }
    fs::create_hard_link(root_ / "first", root_ / "copy");
    Apply("first", false);
    fs::remove(root_ / "copy");
    const auto first = Apply("first");
    Check(first.GetBool("durable") && !first.GetBool("live_applied", true) &&
              !first.GetBool("replayed", true),
          "invalid offline access result");
    const auto digest = Hash(file);
    Apply("stale", false);
    Apply("conflict", false);
    Check(Apply("first").GetBool("replayed") && Hash(file) == digest,
          "credential conflict or replay changed state");
    auto status = Run("access-status", true, {"--request-id", id});
    Check(Integer(*status.Find("receipt"), "revision") == 1 &&
              Integer(*status.Find("durable"), "active_keys") == 3 &&
              !status.GetBool("live_applied", true),
          "missing offline receipt");
    std::cout << "PASS private proposals, owner, revision, lock, idempotency "
                 "and receipt\n";
  }

  void Rotate() {
    auto status = Run("access-status");
    Check(
        status.GetBool("live_applied") && Forward('C').ends_with("authorized"),
        "stopped change missing at start");
    Propose("only-new", "C");
    // Simulate an outstanding reader from a previous process generation.
    const auto name =
        "q4t-access-reader-" + std::to_string(geteuid()) + "-" + Load(path_).id;
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    std::copy(name.begin(), name.end(), address.sun_path + 1);
    OwnedFd busy(socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0));
    Check(bind(busy.Get(), reinterpret_cast<sockaddr*>(&address),
               offsetof(sockaddr_un, sun_path) + 1 + name.size()) == 0,
          "no test reader lease");
    auto pending =
        Run("access-apply", true,
            {"--proposal", root_ / "only-new", "--wait-seconds", "0"});
    Check(pending.GetBool("durable") &&
              !pending.GetBool("live_applied", true) &&
              Forward('A').ends_with("authorized"),
          "reader fault dropped active credentials");
    busy.Reset();
    auto limit = Now() + 4'000'000'000ULL;
    while (!Run("access-status").GetBool("live_applied"))
      Check(Now() < limit, "pending access did not recover");
    std::cout << "PASS busy reader preserves active access and converges after "
                 "release\n";
    const auto applied = Apply("only-new");
    Check(applied.GetBool("live_applied") &&
              Integer(*applied.Find("live"), "gateway_generation") == 1 &&
              Forward('C').ends_with("authorized") &&
              Forward('A').starts_with("HTTP/1.1 401 "),
          "key rotation failed");
    Propose("reassign", "C", "AB", false);
    Propose("revoke", "", "");
    fs::rename(root_ / "policy", root_ / "policy-save");
    Check(Apply("revoke").GetBool("live_applied") &&
              Forward('C').starts_with("HTTP/1.1 401 "),
          "lost revocation");
    fs::rename(root_ / "policy-save", root_ / "policy");
    Propose("enabled", "D");
    Check(Apply("enabled").GetBool("live_applied") &&
              Forward('D').ends_with("authorized"),
          "cannot enable new key");
    Check(!Apply("first").GetBool("live_applied", true),
          "old proposal looked active");
    std::cout << "PASS overlapping rotation, revocation without backend file "
                 "and permanent ownership\n";
  }
  std::string Forward(char key) {
    OwnedFd client(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0));
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons(listen_);
    Check(connect(client.Get(), reinterpret_cast<sockaddr*>(&addr),
                  sizeof(addr)) == 0,
          "no ingress listener");
    const auto request =
        "GET /v1/models HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer " +
        std::string(40, key) + "\r\nConnection: close\r\n\r\n";
    Check(send(client.Get(), request.data(), request.size(), MSG_NOSIGNAL) ==
              ssize_t(request.size()),
          "gateway write failed");
    std::string raw;
    for (;;) {
      pollfd p{client.Get(), POLLIN, 0};
      Check(poll(&p, 1, 4000) > 0, "no ingress reply");
      char buf[1024];
      const auto n = read(client.Get(), buf, sizeof(buf));
      if (n <= 0) break;
      raw.append(buf, n);
      Check(raw.size() < 8192, "unbounded reply");
    }
    return raw;
  }
  void Gateway() {
    AccessStore();
    const auto pin = Run("version-status");
    const auto path = root_ / "ingress";
    Check(Text(pin, "ingress_sha256") == Hash(path) &&
              Integer(pin, "operations_port") > 0 &&
              ReadNative().find(std::string(40, 'A')) == std::string::npos,
          "ingress state leak");
    fs::rename(path, root_ / "private");
    Run("start", false);
    fs::create_symlink(root_ / "private", path);
    Run("check", false);
    fs::remove(path);
    fs::rename(root_ / "private", path);
    std::cout << "PASS private ingress, remote plaintext, mapping, bearer and "
                 "executable pins\n";
    const auto pid = Spawn("run");
    live_ = true;
    const auto initial =
        Until([](const Json& r) { return r.GetBool("business_ready"); });
    Check(Integer(initial, "gateway_bound_model") == 1 &&
              Integer(initial, "gateway_generation") == 1 &&
              Encode(initial).find(std::string(64, 'b')) == std::string::npos,
          "bad gateway binding");
    Check(Forward('Z').starts_with("HTTP/1.1 401 "), "bad key accepted");
    const auto reply = Forward('A');
    Check(reply.starts_with("HTTP/1.1 200 ") && reply.ends_with("authorized"),
          "gateway did not forward verified owner");
    std::cout << "PASS real C++ ingress authorization and forwarding\n";
    Rotate();
    OwnedFd process;
    Check(OpenProcess({pid_t(Integer(initial, "gateway_pid")),
                       Integer(initial, "gateway_start_ticks")},
                      &process)
                  .ok() &&
              SignalProcess(process.Get(), SIGKILL).ok(),
          "gateway injection");
    const auto successor = Until(
        [&](const Json& r) {
          Check(Integer(r, "model_pid") == Integer(initial, "model_pid") &&
                    Integer(r, "controller_pid") ==
                        Integer(initial, "controller_pid") &&
                    Integer(r, "model_generation") == 1,
                "gateway failure restarted model");
          return Integer(r, "gateway_generation") == 2 &&
                 r.GetBool("business_ready");
        },
        16);
    Check(Integer(successor, "gateway_bound_model") == 1 &&
              Forward('D').ends_with("authorized"),
          "replacement gateway unbound");
    Check(Forward('A').starts_with("HTTP/1.1 401 ") &&
              Forward('C').starts_with("HTTP/1.1 401 ") &&
              Run("access-status").GetBool("live_applied"),
          "revoked key restored");
    fs::remove(path);
    fs::rename(path_ / "native-access.json", root_ / "displaced");
    Run("access-status", false);
    std::ofstream(path_ / "native-access.json") << "{}";
    usleep(300000);
    Check(Forward('A').starts_with("HTTP/1.1 401 "), "bad access reset keys");
    Check(Forward('D').ends_with("authorized"),
          "lost ingress file disturbed service");
    const auto stopped = Run("stop");
    Wait(pid, true);
    Check(stopped.GetBool("cleanup_confirmed") &&
              stopped.GetBool("stop_durable") &&
              Integer(*stopped.Find("generations"), "gateway") == 2,
          "gateway cleanup failed");
    std::cout << "PASS gateway replacement preserves healthy model and durable "
                 "stop\n";
  }
  void MissingPolicyRecovery() {
    const auto started = Run("start");
    OwnedFd process;
    Check(OpenProcess({static_cast<pid_t>(Integer(started, "controller_pid")),
                       Integer(started, "controller_start_ticks")},
                      &process)
              .ok(),
          "missing test controller");
    fs::remove(root_ / "policy");
    Check(SignalProcess(process.Get(), SIGKILL).ok(), "controller injection");
    const auto isolated = Until([](const Json& reply) {
      Check(Integer(reply, "model_generation") == 1 &&
                Integer(reply, "controller_generation") <= 2,
            "repeated policy failure");
      return reply.GetString("state") == "QUARANTINED" &&
             reply.Find("model_pid")->IsNull();
    });
    const auto stopped = Run("stop");
    Check(Integer(isolated, "controller_generation") == 2 &&
              stopped.GetString("quarantine") == "identity_invalid" &&
              stopped.GetBool("cleanup_confirmed") &&
              stopped.GetBool("stop_durable") &&
              fs::file_size(root_ / "executed") == 6,
          "missing policy was not isolated");
    std::cout << "PASS lost policy quarantined on first controller recovery\n";
  }
  void FaultedStop() {
    // Simulate an older failure behind a more recent clean predecessor.
    // Keep the normal minute gate and live signal handling for this launch.
    for (int i = 0; i < 2; ++i) {
      Run("start");
      Run("stop");
    }
    const auto settings = Load(path_);
    auto state = ReadState(settings);
    for (auto& [key, value] : state.object)
      if (key == "last_failure") value = w::Unsigned(1);
    Persist(settings, state);
    const auto started = Run("start");
    OwnedFd process;
    Check(OpenProcess({static_cast<pid_t>(Integer(started, "model_pid")),
                       Integer(started, "model_start_ticks")},
                      &process)
                  .ok() &&
              SignalProcess(process.Get(), SIGKILL).ok(),
          "model injection");
    Until([](const Json& reply) {
      return reply.GetString("state") == "QUARANTINED" &&
             reply.Find("model_pid")->IsNull();
    });
    const auto before = Now();
    const auto stopped = Run("stop");
    Check(Now() - before < 9'000'000'000ULL &&
              stopped.GetString("quarantine") == "unknown_exit_repeated" &&
              stopped.GetBool("cleanup_confirmed") &&
              stopped.GetBool("stop_durable") &&
              Integer(ReadUsageRecord(settings), "generation") == 2,
          "faulted generation stalled stop or wrote a seal");
    std::cout << "PASS faulted model releases controller without stop escalation\n";
  }
  void Usage() {
    const auto settings = Load(path_);
    const auto policy = ReadUsagePolicy(settings);
    const auto boot = SystemId("boot_id");
    const auto file = path_ / "native-usage.json";
    Check(!PlanUsage(settings, policy, 2, boot, Now()).exact, "missing seal");
    for (int i = 1; i <= 3; ++i) {
      const auto live = Run("start");
      Check(Integer(live, "model_generation") == uint64_t(i) &&
                Integer(live, "quota_wait_ms") == 0,
            "handoff not immediate");
      Run("stop");
      const auto exact = PlanUsage(settings, policy, i + 1, boot, Now());
      q4t::server::ClientRateState state;
      Check(exact.exact &&
                q4t::server::ParseClientRateState(exact.payload, &state).ok(),
            "missing same-boot handoff");
      const auto& client = state.clients.at(0);
      for (const auto& usage : {client.usage, client.batch_usage})
        Check(usage.requests == uint64_t(std::min(i, 2)) &&
                  usage.tokens == 7 * usage.requests &&
                  usage.rpm_rejected == uint64_t(i == 3),
              "usage restarted or charged twice");
    }
    std::cout
        << "PASS exact windows, online and batch across three generations\n";
    const auto cross = PlanUsage(settings, policy, 4, SystemId("uuid"), Now());
    q4t::server::ClientRateState totals;
    Check(!cross.exact &&
              q4t::server::ParseClientRateState(cross.payload, &totals).ok(),
          "lost cross-boot totals");
    const auto& client = totals.clients.at(0);
    for (const auto& usage : {client.usage, client.batch_usage})
      Check(!usage.requests && !usage.tokens && usage.admitted == 2 &&
                usage.settled_tokens == 14 && usage.rpm_rejected == 1,
            "cross-boot counters");
    Check(!client.window_started && !client.batch_window_started &&
              !client.window_ns && !client.batch_window_ns,
          "copied cross-boot window");
    std::cout << "PASS reboot preserves totals only\n";
    const auto unknown = [](const UsagePlan& value) {
      Check(!value.exact && value.payload == "null", "bad seal accepted");
    };
    unknown(PlanUsage(settings, policy, 4, boot, 1));
    unknown(PlanUsage(settings, policy, 3, boot, Now()));
    unknown(PlanUsage(settings, policy, 5, boot, Now()));
    auto wrong = policy;
    ++wrong.revision;
    unknown(PlanUsage(settings, wrong, 4, boot, Now()));
    wrong = policy;
    wrong.clients[0] = "other";
    unknown(PlanUsage(settings, wrong, 4, boot, Now()));
    auto moved = settings;
    moved.id = SystemId("uuid");
    unknown(PlanUsage(moved, policy, 4, boot, Now()));
    moved = settings;
    moved.policy_sha256[0] ^= 1;
    unknown(PlanUsage(moved, policy, 4, boot, Now()));
    fs::create_hard_link(file, root_ / "unsafe");
    unknown(PlanUsage(settings, policy, 4, boot, Now()));
    fs::remove(root_ / "unsafe");
    std::ofstream(file) << "truncated";
    unknown(PlanUsage(settings, policy, 4, boot, Now()));
    std::cout << "PASS stale, future, changed and damaged usage rejected\n";
  }
  void Unsealed(bool legacy = false, bool delayed = false) {
    if (!legacy) std::ofstream(root_ / "busy-rate");
    Run("start");
    const auto stop = Now();
    Run("stop");
    Check(Now() - stop < 9'000'000'000ULL &&
              !fs::exists(path_ / "native-usage.json"),
          "unsettled lease sealed or unbounded stop");
    fs::remove(root_ / "busy-rate");
    const auto pid = Spawn("run");
    live_ = true;
    const auto waiting = Until([](const Json& reply) {
      Check(!reply.GetBool("business_ready"), "unknown usage ready");
      return reply.Has("controller_health") &&
             reply.Find("controller_health")->GetString("reason") ==
                 "quota_window";
    });
    Check(Integer(waiting, "model_generation") == 2 &&
              Integer(waiting, "quota_wait_ms") > 50000 &&
              fs::file_size(root_ / "queried") == 6,
          "short quota gate or accepted traffic");
    if (delayed) {
      auto pending = [&](const char* status, int timeout) {
        const auto observed = Until(
            [&](const Json& row) {
              Check(!row.GetBool("business_ready") &&
                        Integer(row, "model_generation") == 2 &&
                        row.Find("model_pid")->IsNull() &&
                        fs::file_size(root_ / "executed") == 6,
                    "stale pre-quota memory check permitted launch");
              return row.Has("controller_health") &&
                     row.Find("controller_health")->GetString("reason") ==
                         "launch_memory" &&
                     row.GetString("model_launch_memory") == status;
            },
            timeout);
        Check(Integer(observed, "quota_wait_ms") == 0, "v2 early retry");
      };
      Memory("tight");
      usleep(58'000'000);
      pending("LOW", 10);
      Memory("unknown");
      usleep(2'000'000);
      pending("UNKNOWN", 5);
      Memory("ok");
      const auto ready =
          Until([](const Json& r) { return r.GetBool("business_ready"); });
      Check(Integer(ready, "model_generation") == 2 &&
                Integer(ready, "controller_generation") ==
                    Integer(waiting, "controller_generation") &&
                fs::file_size(root_ / "executed") == 12,
            "extra grant or replacement while waiting");
      Run("stop");
      Wait(pid, true);
      std::cout << "PASS v2 post-window low and unknown wait on one grant "
                   "before exec\n";
      return;
    }
    Run("stop");
    Wait(pid, true);
    if (legacy) {
      Check(fs::file_size(root_ / "executed") == 6, "v2 early spawn");
      std::cout << "PASS v2 conservative window before model exec\n";
    } else {
      std::cout << "PASS busy seal bounded, successor fenced and stoppable\n";
    }
  }
  void Models(bool mismatch) {
    auto version = Run("version-status");
    auto expected = NormalizeModels(Parse(kModelProfile));
    Check(Encode(Load(path_).models) == Encode(expected) &&
              version.Has("model_profile") &&
              Encode(*version.Find("model_profile")) ==
                  Encode(DescribeModels(expected)) &&
              Encode(version).find("/absent/") == std::string::npos,
          "profile not normalized or directories leaked");
    if (mismatch) {
      std::ofstream(root_ / "wrong-models");
      auto pid = Spawn("run");
      live_ = true;
      const auto failed = Until([](const Json& row) {
        Check(!row.GetBool("business_ready"), "dropped embedding was admitted");
        return row.GetString("state") == "QUARANTINED" &&
               row.Find("model_pid")->IsNull();
      });
      Check(Integer(failed, "model_generation") == 1 &&
                Run("stop").GetString("quarantine") == "model_profile_mismatch",
            "model mismatch not quarantined");
      Wait(pid, true);
      Run("start", false);
      std::cout << "PASS dropped embedding quarantined before serving\n";
      return;
    }
    for (int generation = 1; generation <= 2; ++generation) {
      Check(Run("start").GetBool("business_ready"),
            "optional failure interrupted core");
      Run("stop");
      Check(Encode(Run("version-status")) == Encode(version) &&
                fs::file_size(root_ / "queried") == generation * 6u,
            "profile changed or launch skipped model verification");
    }
    std::cout << "PASS missing asset and degraded backend keep Chat ready "
                 "across restart\n";
  }
  void Application(bool mismatch) {
    auto version = Run("version-status");
    const auto profile = Load(path_).application;
    Check(
        Text(profile, "directory") == path_ / "application-objects" &&
            MatchesApplication(profile, version) &&
            Encode(version).find("application-objects") == std::string::npos &&
            !fs::exists(path_ / "application-objects"),
        "private path leaked or store opened during initialization");
    if (mismatch) {
      std::ofstream(root_ / "wrong-objects");
      const auto pid = Spawn("run");
      live_ = true;
      const auto failed = Until([](const Json& row) {
        Check(!row.GetBool("business_ready"),
              "application drift served traffic");
        return row.GetString("state") == "QUARANTINED" &&
               row.Find("model_pid")->IsNull();
      });
      Check(Integer(failed, "model_generation") == 1 &&
                Run("stop").GetString("quarantine") ==
                    "application_state_mismatch",
            "application drift lost");
      Wait(pid, true);
      Run("start", false);
      std::cout << "PASS application mismatch quarantined before admission\n";
      return;
    }
    std::ofstream(path_ / "application-objects") << "not a directory";
    for (int generation = 1; generation <= 2; ++generation) {
      Check(Run("start").GetBool("business_ready"),
            "storage coupled to readiness");
      Run("stop");
      Check(Encode(Run("version-status")) == Encode(version) &&
                fs::file_size(root_ / "queried") == generation * 6u,
            "changed application selection or skipped verification");
    }
    std::cout << "PASS application profile survives source removal and restart "
                 "without opening storage\n";
  }
  void Capacity(bool clipped) {
    const auto expected = Encode(NormalizeCapacity(Parse(kCapacity)));
    auto check = [&] {
      auto version = Run("version-status");
      Check(version.Has("capacity") &&
                Encode(*version.Find("capacity")) == expected,
            "capacity lost");
    };
    check();
    std::ofstream(root_ / "transient");
    if (clipped) {
      std::ofstream(root_ / "clipped");
      auto pid = Spawn("run");
      live_ = true;
      auto failed = Until([](const Json& r) {
        Check(!r.GetBool("business_ready"), "clipped model marked ready");
        return r.GetString("state") == "QUARANTINED" &&
               r.Find("model_pid")->IsNull();
      });
      Check(Integer(failed, "model_generation") == 1 &&
                Run("stop").GetString("quarantine") == "capacity_mismatch",
            "wrong capacity did not quarantine");
      Wait(pid, true);
      Run("start", false);
      std::cout
          << "PASS clipped capacity quarantined without model replacement\n";
      return;
    }
    Check(Run("start").GetBool("business_ready"), "transient did not recover");
    Check(fs::file_size(root_ / "queried") == 12,
          "truncated probe was accepted");
    std::ofstream(root_ / "clipped");
    usleep(1'300'000);
    Check(Run("status").GetBool("business_ready") &&
              fs::file_size(root_ / "queried") == 12,
          "repeated immutable capacity probe");
    Run("stop");
    fs::remove(root_ / "clipped");
    Check(Run("start").GetBool("business_ready") &&
              fs::file_size(root_ / "queried") == 18,
          "restart bypassed capacity check");
    Run("stop");
    check();
    std::cout
        << "PASS capacity source removal, interrupted response and restart\n";
  }
  void CheckBackend(bool custom) {
    const auto bin = fs::canonical("/proc/self/exe").parent_path();
    const auto alternate = root_ / "unstructured";
    fs::create_directory(alternate);
    const auto engine = alternate / "q4t";
    const auto guardian = alternate / "q4t-guardian";
    fs::copy_file(bin / "unstructured_cli", engine);
    fs::copy_file(bin / "q4t-guardian", guardian);
    program_ = engine;
    const auto original = path_;
    path_ = root_ / "new";
    if (custom) std::ofstream(root_ / "limits.json") << kCapacity;
    Run("init", !custom, init_);
    Check(fs::exists(path_) == !custom, "wrong init with missing backend");
    path_ = original;
    const auto id = Text(Run("version-status"), "selection");
    const auto config = Hash(path_ / "native.json");
    const auto ledger = Hash(path_ / "native-ledger.json");
    auto result = Run("upgrade", !custom,
                      {"--expected-selection", id, "--engine-sha256",
                       Hash(engine), "--guardian-sha256", Hash(guardian)});
    if (custom) {
      Run("start", false);
      Run("stop");
      Check(Text(Run("version-status"), "selection") == id,
            "incompatible engine selected");
    } else {
      Run("rollback", true,
          {"--expected-selection", Text(result, "selection")});
    }
    Check(Hash(path_ / "native.json") == config &&
              Hash(path_ / "native-ledger.json") == ledger,
          "backend preflight changed configuration or ledger");
    std::cout << (custom ? "PASS missing backend rejected before selection\n"
                         : "PASS legacy switch without structured backend\n");
  }
#ifdef Q4T_TEST_RELEASE_SET
  void ReleaseSet(const fs::path& original_gateway) {
    fs::permissions(root_, fs::perms::owner_all);
    const auto original = fs::canonical("/proc/self/exe");
    const auto first = root_ / "first";
    const auto second = root_ / "second";
    for (const auto& dir : {first, second}) {
      fs::create_directory(dir);
      fs::copy_file(original, dir / "q4t");
      fs::copy_file(original.parent_path() / "q4t-guardian",
                    dir / "q4t-guardian");
    }
    const auto gateway = first / "q4t-ingress";
    Propose("revoke", "", "B");
    Check(Apply("revoke").GetBool("durable"), "lost revocation");
    const auto initial = Run("version-status");
    const auto id = Text(initial, "selection");
    const auto profile = ReadNative();
    const auto ledger = Hash(path_ / "native-ledger.json");
    const auto credentials = Hash(path_ / "native-access.json");
    const auto limits = Hash(path_ / "native-limits.json");
    const auto ingress_hash = Hash(original_gateway);
    std::vector<std::string> args{
        "--expected-selection", id,
        "--engine-sha256",      Hash(first / "q4t"),
        "--guardian-sha256",    Hash(first / "q4t-guardian"),
        "--ingress-sha256",     ingress_hash};
    program_ = first / "q4t";
    Run("upgrade", false, args);
    fs::create_symlink(original_gateway, gateway);
    Run("upgrade", false, args);
    fs::remove(gateway);
    fs::create_hard_link(original_gateway, gateway);
    Run("upgrade", false, args);
    fs::remove(gateway);
    fs::copy_file(first / "q4t", gateway);
    auto mismatched = args;
    mismatched.back() = Hash(gateway);
    Run("upgrade", false, mismatched);
    Run("upgrade", false, args);
    fs::remove(gateway);
    fs::copy_file(original_gateway, gateway);
    fs::permissions(gateway, fs::perms::group_write, fs::perm_options::add);
    Run("upgrade", false, args);
    fs::permissions(gateway, fs::perms::group_write, fs::perm_options::remove);
    for (auto name : {"native-limits.json", "native-access.json"}) {
      fs::rename(path_ / name, root_ / "saved");
      Run("upgrade", false, args);
      fs::rename(root_ / "saved", path_ / name);
    }
    Check(ReadNative() == profile &&
              Hash(path_ / "native-ledger.json") == ledger &&
              Text(Run("version-status"), "selection") == id,
          "failed release changed selection");
    std::cout << "PASS missing, aliased, unsafe, mixed and unpinned triplets "
                 "rejected\n";
    const auto switched = Run("upgrade", true, args);
    const auto active = Text(switched, "selection");
    Check(
        Text(*switched.Find("active"), "gateway_source") == "release" &&
            Text(*switched.Find("active"), "gateway_sha256") == ingress_hash &&
            Text(*switched.Find("previous"), "gateway_source") ==
                "configuration" &&
            Text(switched, "ingress_sha256") == Hash(root_ / "ingress") &&
            Hash(path_ / "native-ledger.json") == ledger &&
            Hash(path_ / "native-access.json") == credentials &&
            Hash(path_ / "native-limits.json") == limits,
        "release changed existing state");
    Run("upgrade", false, args);
    Run("start");
    const auto live =
        Until([](const Json& r) { return r.GetBool("business_ready"); });
    Check(fs::equivalent(
              "/proc/" + std::to_string(Integer(live, "gateway_pid")) + "/exe",
              gateway) &&
              Forward('A').starts_with("HTTP/1.1 401 ") &&
              Run("limits-status").GetBool("live_applied") &&
              Run("access-status").GetBool("live_applied"),
          "wrong gateway or revived key");
    Run("rollback", false, {"--expected-selection", active});
    Propose("revoke-two", "", "");
    Check(Apply("revoke-two").GetBool("live_applied"),
          "new reader cannot publish");
    Run("stop");
    const auto usage = Hash(path_ / "native-usage.json");
    const auto current = Hash(path_ / "native-access.json");
    const auto stopped = Hash(path_ / "native-ledger.json");
    Check(current != credentials, "no committed revocation");
    fs::rename(gateway, first / "absent");
    Run("check", false);
    Run("rollback", true, {"--expected-selection", active});
    program_ = original;
    Run("check");
    Check(ReadNative() == profile &&
              Integer(*Run("access-status").Find("durable"),
                      "revoked_clients") == 2 &&
              Hash(path_ / "native-access.json") == current &&
              Hash(path_ / "native-limits.json") == limits &&
              Hash(path_ / "native-usage.json") == usage &&
              Hash(path_ / "native-ledger.json") == stopped,
          "rollback reset live state");
    std::cout << "PASS lost gateway rollback restores profile and preserves "
                 "both revocations and usage\n";
    fs::rename(first / "absent", gateway);
    fs::copy_file(gateway, second / "q4t-ingress");
    args[1] = Text(Run("version-status"), "selection");
    program_ = first / "q4t";
    auto a = Run("upgrade", true, args);
    args[1] = Text(a, "selection");
    program_ = second / "q4t";
    auto pair = args;
    pair.resize(6);
    Run("upgrade", false, pair);
    const auto b = Run("upgrade", true, args);
    fs::remove(gateway);
    const auto restart = Text(b, "selection");
    Run("rollback", false, {"--expected-selection", restart});
    Check(Text(Run("version-status"), "selection") == restart,
          "broken predecessor replaced active release");
    fs::copy_file(second / "q4t-ingress", gateway);
    const auto restored =
        Run("rollback", true, {"--expected-selection", restart});
    Check(Text(*restored.Find("active"), "engine") == first / "q4t" &&
              Text(*restored.Find("active"), "gateway_source") == "release" &&
              restored.Find("previous")->IsNull() &&
              Hash(path_ / "native-usage.json") == usage,
          "restored wrong release");
    program_ = first / "q4t";
    Run("check");
    std::cout << "PASS second managed switch requires gateway and intact "
                 "rollback target\n";
  }
#endif
  void SwitchPair() {
    const fs::path old = fs::canonical("/proc/self/exe");
    const auto alternate = root_ / "candidate";
    fs::create_directory(alternate);
    const auto next = alternate / "q4t";
    const auto supervisor = alternate / "q4t-guardian";
    fs::copy_file(old, next);
    fs::copy_file(old.parent_path() / "q4t-guardian", supervisor);
    const auto id = Text(Run("version-status"), "selection");
    const auto original = Hash(path_ / "native.json");
    const auto ledger = Hash(path_ / "native-ledger.json");
    const auto engine = Hash(next);
    const auto guardian = Hash(supervisor);
    std::vector<std::string> args{"--expected-selection", id,
                                  "--engine-sha256",      engine,
                                  "--guardian-sha256",    guardian};
    Run("rollback", false, {"--expected-selection", id});
    Run("upgrade", false, args);  // Already selected.
    program_ = next;
    for (const auto& name : {"guardian.lock", "writer.lock"}) {
      auto lock = Lock(Load(path_), name);
      Run("upgrade", false, args);
    }
    auto bad = args;
    bad[3] = std::string(64, '0');
    Run("upgrade", false, bad);
    fs::rename(supervisor, alternate / "real");
    fs::copy_file(next, supervisor);
    bad = args;
    bad.back() = Hash(supervisor);  // Correct file hash, wrong build.
    Run("upgrade", false, bad);
    const auto state = path_;
    path_ = root_ / "mismatched";
    Run("init", false, init_);
    Check(!fs::exists(path_), "wrong Guardian initialized a new state");
    path_ = state;
    fs::remove(supervisor);
    fs::create_hard_link(old.parent_path() / "q4t-guardian", supervisor);
    Run("upgrade", false, args);
    fs::remove(supervisor);
    fs::create_symlink("real", supervisor);
    Run("upgrade", false, args);
    fs::remove(supervisor);
    fs::rename(alternate / "real", supervisor);
    const auto invalid = root_ / "invalid-\xff";
    fs::rename(alternate, invalid);
    program_ = invalid / "q4t";
    path_ = root_ / "unreadable";
    Run("init", false, init_);
    Check(!fs::exists(path_), "invalid path initialized a new state");
    path_ = state;
    Run("upgrade", false, args);
    Check(Text(Run("version-status"), "selection") == id &&
              Hash(path_ / "native.json") == original &&
              Hash(path_ / "native-ledger.json") == ledger,
          "refused switch changed selection or ledger");
    fs::rename(invalid, alternate);
    program_ = next;
    auto settings = Load(path_);
    auto running = ReadState(settings);
    for (auto& [key, item] : running.object)
      if (key == "desired") item = w::String("RUNNING");
    Persist(settings, running);
    const auto live = Hash(path_ / "native-ledger.json");
    Run("upgrade", false, args);
    Check(Hash(path_ / "native.json") == original &&
              Hash(path_ / "native-ledger.json") == live,
          "failed upgrade changed selected release or stop intent");
    Persist(settings, InitialState(settings));
    const auto saved = Hash(path_ / "native-ledger.json");
    const auto extra = root_ / "main-model" / "drift.bin";
    std::ofstream(extra) << 'x';
    Run("upgrade", false, args);
    fs::remove(extra);
    Check(Hash(path_ / "native.json") == original,
          "upgrade accepted model drift");
    const auto upgraded = Run("upgrade", true, args);
    const auto activated = Text(upgraded, "selection");
    Check(activated != id && Load(path_).engine == next &&
              Text(*upgraded.Find("previous"), "engine") == old &&
              Hash(path_ / "native-ledger.json") == saved,
          "release switch changed ledger or lost old pair");
    Run("check");
    Run("upgrade", false, args);
    Run("rollback", false, {"--expected-selection", id});
    std::ofstream(extra) << 'x';
    Run("rollback", false, {"--expected-selection", activated});
    fs::remove(extra);
    Check(Text(Run("version-status"), "selection") == activated,
          "rollback accepted model drift");
    program_ = old;
    Run("start", false);
    // Missing active Guardian must not prevent recovery with a separate CLI.
    fs::remove(supervisor);
    Run("check", false);
    Run("rollback", true, {"--expected-selection", activated});
    const auto restored = Run("version-status");
    Check(Text(restored, "selection") != id &&
              restored.Find("previous")->IsNull() &&
              Hash(path_ / "native.json") == original &&
              Hash(path_ / "native-ledger.json") == saved,
          "rollback failed to restore v1 bytes or reused old selection");
    fs::copy_file(old.parent_path() / "q4t-guardian", supervisor);
    program_ = next;
    Run("upgrade", false, args);
    program_ = old;
    Run("check");
    std::cout
        << "PASS native version switch, pins, stale replay and rollback\n";
  }
  void Exercise() {
    Run("init", false, init_);
    Run("check");
    Run("stop");
    auto lock = Lock(Load(path_), "guardian.lock");
    Run("status", false);
    lock.Reset();
    // Foreground wait and an explicit stop may read the same receipt together.
    const auto settings = Load(path_);
    auto reader = LockInstance(settings, InstanceAction::kObserve);
    Run("status");
    const auto original = Hash(path_ / "native-ledger.json");
    const auto started_wait = Now();
    Run("start", false);
    Check(Now() - started_wait >= 250'000'000ULL &&
              Now() - started_wait < 2'000'000'000ULL &&
              Hash(path_ / "native-ledger.json") == original,
          "a stuck reader must have a bounded wait without a grant");
    reader.Reset();
    {
      auto stop = LockInstance(settings, InstanceAction::kStop);
      Run("status");
      Run("start", false);
      Check(Hash(path_ / "native-ledger.json") == original,
            "start overtook offline stop");
    }
    std::ofstream(root_ / "lease.recovery-required");
    Run("start", false);
    fs::remove(root_ / "lease.recovery-required");
    OwnedFd lease(open((root_ / "lease").c_str(), O_RDWR));
    Check(flock(lease.Get(), LOCK_EX | LOCK_NB) == 0, "lease retained");
    Run("start", false);
    lease.Reset();
    std::ofstream(root_ / "visibility") << "unknown";
    reader = LockInstance(settings, InstanceAction::kObserve);
    auto writer = Lock(settings, "writer.lock", true);
    auto pending = Spawn("run");
    live_ = true;
    // Synchronize on the transition itself, not a guessed child delay.
    struct flock probe {};
    const auto deadline = Now() + 2'000'000'000ULL;
    do {
      probe = {};
      probe.l_type = F_RDLCK;
      probe.l_whence = SEEK_SET;
      probe.l_len = 1;
      Check(fcntl(reader.Get(), F_OFD_GETLK, &probe) == 0,
            "cannot observe launch reservation");
      if (probe.l_type == F_WRLCK) break;
      usleep(1'000);
    } while (Now() < deadline);
    Check(probe.l_type == F_WRLCK, "overlapping observation defeated launch");
    for (auto op : {InstanceAction::kObserve, InstanceAction::kStop,
                    InstanceAction::kLaunch, InstanceAction::kSwitch}) {
      bool refused = false;
      try {
        LockInstance(settings, op);
      } catch (const std::runtime_error& error) {
        refused = std::string(error.what()) == "service busy or transitioning";
      }
      Check(refused, "pending launch lost priority");
    }
    Check(Hash(path_ / "native-ledger.json") == original,
          "launch wrote state before obtaining exclusive ownership");
    writer.Reset();
    reader.Reset();
    std::cout << "PASS startup reservation, reader drain and stop exclusion\n";
    auto waiting = Until([](const Json& r) {
      return r.GetString("state") == "WAIT_DEPENDENCY";
    });
    Check(!waiting.GetBool("business_ready") &&
              Integer(waiting, "model_generation") == 0,
          "unknown cold state granted a model");
    fs::create_symlink("missing", root_ / "lease.recovery-required");
    std::ofstream(root_ / "visibility") << "idle";
    auto blocked = Until([](const Json& r) {
      auto* health = r.Find("controller_health");
      return health && health->GetString("reason") == "gpu_recovery_required";
    });
    Check(Integer(blocked, "model_generation") == 0,
          "late marker granted a model");
    Run("stop");
    Wait(pending, true);
    fs::remove(root_ / "lease.recovery-required");
    std::cout << "PASS lease, lock, cold refusal and startup stop\n";
    std::ofstream(root_ / "visibility") << "idle";
    auto started = Run("start");
    Check(
        started.GetBool("business_ready") && started.GetBool("daemon_detached"),
        "not ready");
    Run("start", false);
    auto first = Integer(started, "model_pid");
    std::ofstream(root_ / "visibility") << "unknown";
    auto degraded = Until(
        [](const Json& r) {
          return r.GetString("state") == "READY_DEGRADED" &&
                 r.Find("controller_health") &&
                 r.Find("controller_health")->GetString("observation") ==
                     "UNKNOWN";
        },
        15);
    Check(Integer(degraded, "model_pid") == first &&
              degraded.GetBool("business_ready"),
          "telemetry killed model");
    std::cout << "PASS daemon, single instance and telemetry loss\n";
    std::ofstream(root_ / "visibility") << "idle";
    OwnedFd pin;
    Check(OpenProcess({static_cast<pid_t>(first),
                       Integer(started, "model_start_ticks")},
                      &pin)
                  .ok() &&
              SignalProcess(pin.Get(), SIGKILL).ok(),
          "fault injection failed");
    std::ofstream(root_ / "lease.recovery-required");
    auto denied = Until([](const Json& r) {
      auto* health = r.Find("controller_health");
      return health && health->GetString("reason") == "gpu_recovery_required";
    });
    Check(Integer(denied, "model_generation") == 1,
          "late marker allowed replacement");
    fs::remove(root_ / "lease.recovery-required");
    auto recovered = Until(
        [](const Json& r) {
          return Integer(r, "model_generation") == 2 &&
                 r.GetBool("business_ready");
        },
        13);
    Check(Integer(recovered, "model_pid") != first, "old model still active");
    Check(OpenProcess({static_cast<pid_t>(Integer(recovered, "model_pid")),
                       Integer(recovered, "model_start_ticks")},
                      &pin)
                  .ok() &&
              SignalProcess(pin.Get(), SIGKILL).ok(),
          "second fault injection failed");
    Until([](const Json& r) { return r.GetString("state") == "QUARANTINED"; });
    auto stop = Run("stop");
    Check(stop.GetBool("stop_durable") && stop.GetBool("cleanup_confirmed") &&
              stop.GetString("quarantine") == "unknown_exit_repeated",
          "stop or quarantine lost");
    Run("start", false);
    std::cout << "PASS recovery, quarantine and clean stop\n";
    fs::rename(path_ / "native-ledger.json", path_ / "preserved");
    fs::create_symlink("preserved", path_ / "native-ledger.json");
    Run("status", false);
    fs::remove(path_ / "native-ledger.json");
    std::ofstream(path_ / "native-ledger.json") << "{}";
    fs::permissions(path_ / "native-ledger.json",
                    fs::perms::owner_read | fs::perms::owner_write);
    Run("start", false);
    std::cout << "PASS corrupt state and symlink refused\n";
  }
  void Memory(std::string_view mode) {
    const auto sample = path_ / "fixture-memory";
    std::ofstream(path_ / "next-memory") << mode;
    fs::rename(path_ / "next-memory", sample);
  }
  void MemoryGateway() {
    Run("start");
    auto ready =
        Until([](const Json& r) { return r.GetBool("business_ready"); });
    Memory("low");
    auto low = Until([](const Json& r) {
      return Integer(r, "last_pressure_generation") == 1 &&
             !r.GetBool("business_ready") && r.Find("model_pid")->IsNull() &&
             r.Find("controller_pid")->IsNull();
    });
    Check(Integer(low, "gateway_pid") == Integer(ready, "gateway_pid") &&
              Integer(low, "gateway_generation") == 1 &&
              Integer(low, "model_generation") == 1 &&
              !low.GetBool("model_admission_open") &&
              Forward('A').starts_with("HTTP/1.1 503 "),
          "pressure recovery replaced gateway or admitted traffic");
    const auto stop = Run("stop");
    Check(stop.GetBool("cleanup_confirmed") && stop.GetBool("stop_durable") &&
              Integer(*stop.Find("generations"), "model") == 1 &&
              Text(ReadState(Load(path_)), "desired") == "STOPPED",
          "operator stop missed during memory wait");
    std::cout
        << "PASS pressure keeps ingress closed and alive until operator stop\n";
  }
  void StartupPressure(const std::string& mode) {
    std::ofstream(root_ / "pressure") << mode;
    const auto pid = Spawn("run");
    live_ = true;
    const auto waiting = Until([](const Json& r) {
      return r.GetBool("live_control") && Integer(r, "model_generation") == 1 &&
             r.Find("model_pid")->IsNull() && !r.GetBool("business_ready") &&
             r.Find("controller_health")->GetString("phase") ==
                 "WAIT_DEPENDENCY";
    });
    const auto ledger = ReadState(Load(path_));
    Check(
        ledger.Find("active")->Find("model")->IsNull() &&
            ledger.Find("last_failure")->IsNull() &&
            ledger.Find("quarantine")->IsNull() &&
            Integer(*ledger.Find("not_before"), "model") >= 5'000'000'000ULL &&
            Integer(waiting, "model_launch_floor_mib") ==
                (mode == "valid" ? 5121 : 4096),
        "memory refusal misclassified");
    if (mode == "valid") {
      usleep(5'550'000);
      const auto low = Run("status");
      Check(Integer(low, "model_generation") == 1 &&
                Text(low, "model_launch_memory") == "LOW" &&
                fs::file_size(root_ / "executed") == 6,
            "launched below learned floor");
      Memory("recovered");
      const auto next =
          Until([](const Json& r) { return r.GetBool("business_ready"); });
      Check(Integer(next, "model_generation") == 2 &&
                Integer(next, "controller_generation") == 1 &&
                Integer(next, "model_launch_floor_mib") == 5121,
            "startup recovery");
    }
    const auto stop = Run("stop");
    const auto state = ReadState(Load(path_));
    Check(stop.GetBool("stop_durable") && stop.GetBool("cleanup_confirmed") &&
              state.Find("attempts")->GetArray("model")->array.size() ==
                  (mode == "valid" ? 1U : 0U) &&
              state.Find("last_failure")->IsNull(),
          "startup stop or budget failure");
    Wait(pid, true);
    std::cout << "PASS startup memory " << mode << " report and budget\n";
  }
  void MemoryAdmission() {
    Memory("unknown");
    const auto pid = Spawn("run");
    live_ = true;
    Until([](const Json& r) {
      return r.GetBool("live_control") &&
             r.GetString("guardian_memory") == "UNKNOWN";
    });
    usleep(500'000);
    Check(Integer(Run("status"), "controller_generation") == 0 &&
              !fs::exists(root_ / "executed"),
          "unknown memory admitted model");
    Memory("tight");
    Until([](const Json& r) {
      return r.GetString("guardian_memory") == "OPEN" &&
             r.GetString("model_launch_memory") == "LOW" &&
             Integer(r, "controller_generation") == 1;
    });
    usleep(1'100'000);
    Check(Integer(Run("status"), "model_generation") == 0 &&
              !fs::exists(root_ / "executed"),
          "insufficient memory grant");
    Memory("ok");
    const auto ready =
        Until([](const Json& r) { return r.GetBool("business_ready"); });
    Check(Integer(ready, "model_generation") == 1 &&
              Text(ready, "model_launch_memory") == "OPEN",
          "headroom recovery");
    std::cout << "PASS missing sample and 4 GiB launch boundary before "
                 "spending a grant\n";
    Memory("critical-edge");
    auto edge = Until([](const Json& r) {
      return r.GetString("model_launch_memory") == "LOW";
    });
    Check(edge.GetString("guardian_memory") == "OPEN" &&
              edge.GetBool("business_ready"),
          "critical floor equality");
    auto same = [&](const Json& r) {
      Check(Integer(r, "model_pid") == Integer(ready, "model_pid") &&
                Integer(r, "controller_pid") ==
                    Integer(ready, "controller_pid") &&
                Integer(r, "last_pressure_generation") == 0 &&
                r.GetBool("business_ready"),
            "transient readings interrupted service");
    };
    auto low = [&] {
      Memory("low");
      same(Until([](const Json& r) {
        return r.GetString("guardian_memory") == "LOW";
      }));
      usleep(1'050'000);
    };
    low();
    Memory("unknown");
    same(Until([](const Json& r) {
      return r.GetString("guardian_memory") == "UNKNOWN" &&
             r.GetString("state") == "READY_DEGRADED";
    }));
    low();
    Memory("ok");
    same(Until([](const Json& r) { return r.GetString("state") == "READY"; }));
    std::cout << "PASS critical equality, interrupted lows and missing "
                 "telemetry retain generation\n";
    const auto begin = Now();
    Memory("low");
    auto pressure = Until([](const Json& r) {
      return Integer(r, "last_pressure_generation") == 1 &&
             !r.GetBool("business_ready") && r.Find("model_pid")->IsNull();
    });
    Check(Now() - begin >= 2'000'000'000ULL &&
              Integer(pressure, "model_generation") == 1,
          "premature memory cleanup");
    Memory("tight");
    usleep(900'000);
    Check(Integer(Run("status"), "model_generation") == 1,
          "restarted below headroom");
    Memory("ok");
    auto next =
        Until([](const Json& r) { return r.GetBool("business_ready"); }, 18);
    Check(Integer(next, "last_pressure_generation") == 1 &&
              Integer(next, "model_generation") == 2 &&
              Integer(next, "controller_generation") == 2 &&
              Integer(next, "guardian_pid") == Integer(ready, "guardian_pid"),
          "unbounded memory recovery");
    const auto stopped = Run("stop");
    const auto state = ReadState(Load(path_));
    Check(stopped.GetBool("stop_durable") &&
              state.Find("quarantine")->IsNull() &&
              state.Find("attempts")->GetArray("model")->array.size() == 1 &&
              state.Find("attempts")->GetArray("controller")->array.size() == 1,
          "memory recovery did not use normal budgets");
    Wait(pid, true);
    std::cout << "PASS confirmed critical pressure drains once and recovers "
                 "through normal budgets\n";
  }
  void StalledSampler() {
    auto started = Run("start");
    auto stall = [&] {
      Memory("stall");
      const auto blocked = Until(
          [](const Json& r) {
            return r.GetString("guardian_memory") == "UNKNOWN" &&
                   r.GetString("state") == "READY_DEGRADED";
          },
          5);
      Check(
          blocked.GetBool("business_ready") &&
              Integer(blocked, "model_pid") == Integer(started, "model_pid") &&
              Integer(blocked, "journal_pid") ==
                  Integer(started, "journal_pid"),
          "stalled sampler affected core");
    };
    stall();
    fs::remove(path_ / "fixture-memory");
    auto ready =
        Until([](const Json& r) { return r.GetString("state") == "READY"; });
    Check(Integer(ready, "model_pid") == Integer(started, "model_pid") &&
              Integer(ready, "last_pressure_generation") == 0,
          "late sample reused");
    stall();
    Check(fs::file_size(path_ / "sampler-stalls") == 2, "duplicate samplers");
    const auto stopped = Run("stop");
    Check(stopped.GetBool("stop_durable") &&
              stopped.GetBool("cleanup_confirmed") &&
              Text(ReadState(Load(path_)), "desired") == "STOPPED",
          "blocked memory reader prevented durable stop");
    std::cout << "PASS stalled reader isolation, bounded recovery and durable "
                 "stop while blocked\n";
  }
  void RunningFault() {
    auto started = Run("start");
    std::ofstream(root_ / "visibility") << "lost";
    auto state = Until(
        [](const Json& r) {
          return r.GetString("state") == "QUARANTINED" &&
                 r.Find("model_pid")->IsNull();
        },
        17);
    Check(Integer(state, "model_generation") ==
                  Integer(started, "model_generation") &&
              !state.GetBool("business_ready") &&
              Run("stop").GetString("quarantine") == "device_failure",
          "running GPU fault did not retire the process");
    std::cout << "PASS running device fault cleanup without replacement\n";
  }
  void Interrupted() {
    for (const std::string op : {"run", "start"}) {
      std::ofstream(root_ / "visibility") << "unknown";
      auto pid = Spawn(op);
      live_ = true;
      Until([](const Json& r) {
        return r.GetString("state") == "WAIT_DEPENDENCY";
      });
      Check(kill(pid, SIGTERM) == 0, "launcher lost");
      Wait(pid, op == "run");
      auto receipt = Run("status");
      Check(receipt.GetBool("stop_durable") &&
                receipt.GetBool("cleanup_confirmed"),
            "launcher returned before shutdown");
      live_ = false;
    }
    std::cout << "PASS foreground signal and daemon cancellation cleanup\n";
  }
  void ReplacedLease() {
    Run("start");
    fs::rename(root_ / "lease", root_ / "lease.old");
    std::ofstream(root_ / "lease");
    auto retired = Until([](const Json& r) {
      return r.GetString("state") == "QUARANTINED" &&
             r.Find("model_pid")->IsNull();
    });
    Check(!retired.GetBool("business_ready") &&
              Run("stop").GetString("quarantine") == "identity_invalid",
          "lease loss ignored");
    std::cout << "PASS live lease replacement quarantine\n";
  }
  void Failures(bool hang) {
    std::ofstream(root_ / (hang ? "hang" : "exit"));
    auto pid = Spawn("run");
    live_ = true;
    auto stopped = Until(
        [](const Json& r) { return r.GetString("state") == "QUARANTINED"; },
        22);
    Check(Integer(stopped, "model_generation") == 2 &&
              Run("stop").GetString("quarantine") == "unknown_exit_repeated",
          "model incidents not counted");
    Wait(pid, true);
    std::cout << "PASS bounded "
              << (hang ? "loading timeout" : "immediate model exit") << "\n";
  }
  void Barrier() {
    auto settings = Load(path_);
    ProcessRecord self;
    Check(ReadProcess(getpid(), &self).ok(), "cannot identify test owner");
    OwnedFd lease(open((root_ / "lease").c_str(), O_RDWR));
    Check(flock(lease.Get(), LOCK_EX | LOCK_NB) == 0, "lease busy");
    for (int test = 0; test < 6; ++test) {
      int pair[2];
      Check(socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair) == 0,
            "no barrier");
      OwnedFd parent(pair[0]), child(pair[1]);
      auto ticket = SystemId("uuid");
      auto pid = fork();
      Check(pid >= 0, "barrier fork failed");
      if (!pid) {
        parent.Reset();
        std::vector<std::string> args = {
            "test",
            "--native-model",
            path_,
            std::to_string(child.Get()),
            std::to_string(lease.Get()),
            std::to_string(getppid()),
            std::to_string(self.identity.start_ticks),
            ticket,
            "1"};
        std::vector<char*> pointers;
        for (auto& a : args) pointers.push_back(a.data());
        try {
          if (setenv("Q4T_CONTROLLER_GENERATION", "1", 1)) _exit(1);
          _exit(RunModel(args.size(), pointers.data()));
        } catch (const std::exception&) {
          _exit(1);
        }
      }
      child.Reset();
      if (test == 2)
        fs::create_symlink("missing", root_ / "lease.recovery-required");
      if (test == 5)
        fs::remove(root_ / "main-model/ple/table.bin");
      if (test) {
        auto permit =
            w::Object({{"ticket", w::String(ticket)},
                       {"service_id", w::String(settings.id)},
                       {"generation", w::Unsigned(test == 1 ? 2 : 1)}});
        if (test != 3) {
          auto pin = test == 4 ? std::string(64, '0')
                               : Digest(Encode(settings.inventory));
          permit.object.emplace_back("inventory_sha256", w::String(pin));
        }
        Send(parent.Get(), permit);
      }
      if (test == 2) {
        Check(Receive(parent.Get(), 2000).GetBool("recovery_pending"),
              "late marker ignored");
        fs::remove(root_ / "lease.recovery-required");
      }
      parent.Reset();
      Wait(pid, false);
      Check(!fs::exists(root_ / "executed"), "model executed without grant");
    }
    std::cout << "PASS interrupted, stale, recovery and inventory permits\n";
  }
  void DeviceFault() {
    std::ofstream(root_ / "visibility") << "lost";
    auto pending = Spawn("run");
    live_ = true;
    auto state = Until(
        [](const Json& r) { return r.GetString("state") == "QUARANTINED"; });
    Check(Integer(state, "model_generation") == 0 &&
              Run("stop").GetString("quarantine") == "device_failure",
          "lost GPU not protected");
    Wait(pending, true);
    std::cout << "PASS positive device failure\n";
  }

 private:
  int listen_ = 0;
  fs::path root_, path_;
  std::string program_ = "/proc/self/exe";
  std::vector<std::string> init_;
  bool live_ = false;
};
}  // namespace

int main(int argc, char** argv) {
  try {
    if (argc > 1 && std::string(argv[1]) == "service")
      return RunService(argc, argv);
    if (argc > 1 && std::string(argv[1]) == "serve")
      return FakeModel(argc, argv);
    const bool ingress = argc == 3 && std::string(argv[1]) == "--test-ingress";
    const bool memory = argc == 2 && std::string(argv[1]) == "--test-memory";
    const bool objects = argc == 2 && std::string(argv[1]) == "--test-objects";
    const bool models = argc == 2 && std::string(argv[1]) == "--test-models";
    const bool relocate =
        argc == 2 && std::string(argv[1]) == "--test-relocation";
    Check((argc == 1 || ingress || memory || objects || models || relocate) &&
              prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0,
          "test setup failed");
    std::cout << std::unitbuf;
    Ledger();
    auto root =
        fs::canonical("/proc/self/exe").parent_path() / SystemId("uuid");
    fs::create_directory(root);
    if (relocate) {
      Fixture(root / "portable").PortableModel();
      Fixture(root / "legacy").LegacyRelocation();
      Fixture(root / "auxiliary", false, false, false, {}, false, true)
          .AuxiliaryRelocation();
      Fixture(root / "relocate").Relocation();
      Fixture(root / "inventory").Inventory();
      Fixture(root / "drift").InventoryDrift();
      Fixture(root / "version").SwitchPair();
      while (waitpid(-1, nullptr, WNOHANG) > 0) {
      }
      bool empty = false;
      Check(NoChildren(&empty).ok() && empty, "relocation test leaked child");
      fs::remove_all(root);
      return 0;
    }
    if (models) {
      ProfileInputs(root / "profile-inputs");
      ModelContracts();
      for (const auto* mode : {"valid", "stale", "truncated"})
        Fixture(root / mode).StartupPressure(mode);
      Fixture(root / "models", false, false, false, {}, false, true)
          .Models(false);
      Fixture(root / "drift", true, false, false, {}, true, true).Models(true);
      while (waitpid(-1, nullptr, WNOHANG) > 0) {
      }
      bool empty = false;
      Check(NoChildren(&empty).ok() && empty, "model test leaked child");
      fs::remove_all(root);
      return 0;
    }
    if (objects) {
      ObjectContracts();
      Fixture(root / "isolation").StorageIsolation();
      Fixture(root / "objects", false, false, false, {}, true)
          .Application(false);
      Fixture(root / "mismatch", true, false, false, {}, true)
          .Application(true);
      while (waitpid(-1, nullptr, WNOHANG) > 0) {
      }
      bool empty = false;
      Check(NoChildren(&empty).ok() && empty, "object test leaked child");
      fs::remove_all(root);
      return 0;
    }
    if (memory) {
      Fixture(root / "legacy-wait", false, true, true).Unsealed(true, true);
      Fixture(root / "memory").MemoryAdmission();
      Fixture(root / "stalled").StalledSampler();
      while (waitpid(-1, nullptr, WNOHANG) > 0) {
      }
      bool empty = false;
      Check(NoChildren(&empty).ok() && empty, "memory test leaked child");
      fs::remove_all(root);
      return 0;
    }
    if (ingress) {
#ifdef Q4T_TEST_RELEASE_SET
      // Alias tests must only touch files owned by this fixture. The
      // installed gateway can be on another filesystem or owned by root.
      fs::permissions(root, fs::perms::owner_all);
      const auto gateway = root / "original-gateway";
      fs::copy_file(fs::canonical(argv[2]), gateway);
      fs::permissions(gateway, fs::perms::owner_all | fs::perms::group_read |
                                   fs::perms::group_exec |
                                   fs::perms::others_read |
                                   fs::perms::others_exec);
      Fixture(root / "release", true, true, false, gateway).ReleaseSet(gateway);
#endif
      Fixture(root / "pressure", true, true, false, fs::canonical(argv[2]))
          .MemoryGateway();
      Fixture(root / "lost-reply", true, true, false, fs::canonical(argv[2]))
          .LostLimitsReply();
      Fixture(root / "limits", true, true, false, fs::canonical(argv[2]))
          .LimitsContract();
      Fixture(root / "history", false, true, false, fs::canonical(argv[2]))
          .AccessHistory();
      Fixture(root / "ingress", false, true, false, fs::canonical(argv[2]))
          .Gateway();
      fs::remove_all(root);
      return 0;
    }
    RejectPackagedEntry(root);
    CapacityContracts();
    Fixture(root / "inventory").Inventory();
    Fixture(root / "inventory-drift").InventoryDrift();
    Fixture(root / "clients", false, true).Clients(false);
    Fixture(root / "lost-policy", false, true).MissingPolicyRecovery();
    Fixture(root / "faulted-stop", false, true).FaultedStop();
    Fixture(root / "rates", false, true).Usage();
    Fixture(root / "unsealed", false, true).Unsealed();
    Fixture(root / "legacy-rate", false, true, true).Unsealed(true);
    Fixture(root / "bad-policy", true, true).Clients(true);
    Fixture(root / "clients-versions", true, true).SwitchPair();
    Fixture(root / "capacity", true).Capacity(false);
    Fixture(root / "clipped", true).Capacity(true);
    Fixture(root / "no-backend", true).CheckBackend(true);
    Fixture(root / "no-backend-legacy").CheckBackend(false);
    Fixture(root / "capacity-versions", true).SwitchPair();
    Fixture(root / "versions").SwitchPair();
    Fixture(root / "barrier").Barrier();
    Fixture(root / "signal").Interrupted();
    Fixture(root / "lost").ReplacedLease();
    Fixture(root / "fast").Failures(false);
    Fixture(root / "timeout").Failures(true);
    Fixture(root / "lifecycle").Exercise();
    Fixture(root / "device").DeviceFault();
    Fixture(root / "running").RunningFault();
    while (waitpid(-1, nullptr, WNOHANG) > 0) {
    }
    bool empty = false;
    Check(NoChildren(&empty).ok() && empty, "leaked child");
    fs::remove_all(root);
    return 0;
  } catch (const std::exception& error) {
    std::cerr << error.what() << "\n";
    return 1;
  }
}
