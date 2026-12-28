// Bind independently reviewed hardware captures to the exact private programs.
// This code runs only in the external control packager.
#include "native_business_pack.h"

#include <fcntl.h>
#include <unistd.h>

#include <algorithm>
#include <set>
#include <sstream>

#include "native_package_format.h"

namespace q4t::service::native::registration::evidence {
namespace {
constexpr auto kFailure = "service business qualification differs";
constexpr size_t kRecordLimit = 8 << 20;
constexpr auto kVoice = "prompt-voice-capacity.json";
constexpr std::array kRetained{"asr",
                               "asr_auxiliary",
                               "chat_audio",
                               "conversation",
                               "prompt",
                               "prompt_voice",
                               "realtime",
                               "realtime_duplex",
                               "realtime_mcp",
                               "realtime_speech",
                               "realtime_tracing",
                               "semantic_vad",
                               "separator",
                               "speaker",
                               "tts",
                               "voice"};

const Json& Row(const Json& group, size_t index) {
  const auto& rows = Member(group, "rows");
  Check(rows.IsArray() && rows.array.size() == 4 && index < 4, kFailure);
  const auto& row = rows.array[index];
  Check(Text(row, "role") == kRoles[index % 2] &&
            Text(row, "profile") == kProfiles[index / 2],
        kFailure);
  return row;
}

// Retain all original values for the selected sections, including exact
// number spellings. The old source chain remains under its own manifest.
Json Retained(const Path& path, const std::string& pin, const char* name,
              const Json& old_registry, const Json& approved) {
  const auto dir = profiles::Directory(path.parent_path());
  OwnedFd fd(openat(dir.Get(), path.filename().c_str(),
                    O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
  struct stat st {};
  Check(!fstat(fd.Get(), &st) && S_ISREG(st.st_mode) &&
            st.st_uid == geteuid() && !(st.st_mode & 0022),
        kFailure);
  std::string bytes;
  profiles::VerifyFile(fd.Get(), st, pin, kRecordLimit, &bytes);
  struct stat after {};
  Check(!fstatat(dir.Get(), path.filename().c_str(), &after,
                 AT_SYMLINK_NOFOLLOW) &&
            profiles::SameFile(st, after),
        kChanged);
  io::JsonParseLimits limits;
  limits.reject_duplicate_keys = true;
  limits.max_depth = 256;
  limits.max_values = 1 << 20;
  limits.max_string_bytes = kRecordLimit;
  const auto select = [](std::span<const std::string_view> parts) {
    return parts.empty() || parts[0] != "reused_business";
  };
  Json previous;
  Check(
      io::ParseJsonProjection(bytes, &previous, select, limits, 1 << 20).ok() &&
          Text(previous, "profile") == name &&
          Same(Member(previous, "identity"),
               Member(old_registry, "identity")) &&
          Same(Member(previous, "capacity"),
               Member(Member(old_registry, "profiles"), name)) &&
          approved.IsArray() && approved.array.size() == kRetained.size(),
      kFailure);
  auto result = Object({});
  const auto& original = Member(previous, "business");
  Check(original.IsObject() && original.object.size() == 24, kFailure);
  const auto& proofs = Member(Member(original, "live"), "evidence_sha256");
  Check(Sha(proofs, kVoice) ==
            Digest(Canonical(Member(original, "prompt_voice"))),
        "missing original prompt voice receipt");
  for (size_t i = 0; i < kRetained.size(); ++i) {
    const auto* key = kRetained[i];
    const auto& value = Member(original, key);
    Check(approved.array[i].IsString() && approved.array[i].str == key &&
              value.IsObject() && !value.object.empty(),
          kFailure);
    result.object.emplace_back(key, value);
  }
  return result;
}

// A duplex recording alone may exceed the 2 MiB metadata bound. Apply the
// reader's 8 MiB limit only to full profile records, leaving metadata alone.
void AppendRecord(const Json& value, std::string& out, size_t depth) {
  Check(depth <= 64, kFailure);
  if (value.IsObject()) {
    std::map<std::string, const Json*> fields;
    for (const auto& [k, v] : value.object)
      Check(fields.emplace(k, &v).second, kFailure);
    out += '{';
    for (auto it = fields.begin(); it != fields.end(); ++it) {
      if (it != fields.begin()) out += ',';
      out += QuoteLedgerString(it->first) + ':';
      AppendRecord(*it->second, out, depth + 1);
    }
    out += '}';
  } else if (value.IsArray()) {
    out += '[';
    for (size_t i = 0; i < value.array.size(); ++i) {
      if (i) out += ',';
      AppendRecord(value.array[i], out, depth + 1);
    }
    out += ']';
  } else {
    out += value.IsString() ? QuoteLedgerString(value.str) : Canonical(value);
  }
  Check(out.size() < kRecordLimit, kFailure);
}

std::string WorkerArgument(const Json& images) {
  const auto& workers = Member(Member(images, "live_workers"), "files");
  return Sha(workers, "q4t-live-webrtc") + "," + Sha(workers, "q4t-live-sip") +
         "," + Sha(workers, "q4t-sip-media");
}

void Arguments(const Json& args, const Json& images, bool live, bool primary) {
  Check(args.IsArray(), kFailure);
  unsigned pins = 0, recordings = 0, mtp = 0;
  for (size_t i = 0; i < args.array.size(); ++i) {
    const auto& arg = args.array[i];
    Check(arg.IsString(), kFailure);
    if (arg.str == "--live-worker-sha256") {
      ++pins;
      Check(i + 1 < args.array.size() && args.array[i + 1].IsString() &&
                args.array[i + 1].str == WorkerArgument(images),
            kFailure);
    }
    if (arg.str == "--live-recordings") ++recordings;
    if (arg.str == "--mtp" || arg.str == "--no-mtp") {
      Check((arg.str == "--mtp") == primary, kFailure);
      ++mtp;
    }
  }
  Check(pins == 1 && recordings == static_cast<unsigned>(live) && mtp == 1,
        kFailure);
}

struct Capture {
  Path directory;
  const Json& row;
  Json Read(const char* key) const {
    return Decode(File(directory / key, Sha(Member(row, "files"), key)));
  }

  void Validate(const Json& current, const Json& images, const Json& prior,
                bool live, const Json* model) const {
    const auto name = Text(row, "profile");
    const auto primary = name == "primary";
    const auto& capacity = Member(current, "capacity");
    const auto& workers = Member(images, "live_workers");
    const auto engine = Sha(workers, "engine_sha256");
    auto plan = Read("plan.json");
    const auto process = Read("model-identity.json");
    const auto pid = Integer(row, "pid");
    const auto result = Read("result.json");
    const auto& counts = Member(result, "counts");
    const auto cleanup = Read("cleanup.json");
    const auto& owner =
        Member(Member(cleanup, "owned"), std::to_string(pid).c_str());
    Check(
        Text(plan, "role") == Text(row, "role") && Text(plan, "name") == name &&
            Same(Member(plan, "live_workers"), workers) &&
            Same(Member(plan, "capacity"), capacity) &&
            Sha(plan, "ingress_sha256") ==
                Sha(Member(Member(images, "control"), "files"),
                    "bin/q4t-ingress") &&
            Sha(plan, "binary_sha256") == engine &&
            Sha(result, "binary_sha256") == engine &&
            Text(result, "status") == "PASS" &&
            Flag(result, "default_unchanged") &&
            Same(counts, Member(row, "counts")) &&
            Integer(counts, "starts") == 1 &&
            Integer(counts, "ingress_starts") == 1 &&
            Integer(counts, "chats") == (live ? 1u : 3u) &&
            Integer(process, "pid") == pid &&
            Integer(process, "start_ticks") == Integer(owner, "start_ticks") &&
            Text(process, "executable") == Text(plan, "binary") &&
            Same(Member(process, "argv"), Member(plan, "command")) &&
            Same(Member(cleanup, "remaining"), List()) &&
            !Integer(cleanup, "model_exit") &&
            Flag(cleanup, "ports_released") &&
            Flag(cleanup, "lease_continuously_held"),
        kFailure);
    Arguments(Member(process, "argv"), images, live, primary);
    if (model) {
      Check(Same(Read("qualification-model.json"), *model) &&
                Same(Member(plan, "model"), Member(*model, "model_dir")),
            "business model observation differs");
      CheckModelArguments(Member(process, "argv"), *model);
    }
    if (!live) {
      auto args = Member(process, "argv");
      Check(!args.array.empty(), kFailure);
      args.array.front() = String("<engine>");
      for (auto option : {"--port", "--operations-port", "--client-policy-file",
                          "--object-store-dir"}) {
        auto it = std::ranges::find(args.array, option, &Json::str);
        Check(it != args.array.end() && it + 1 != args.array.end(), kFailure);
        *(it + 1) = String("<runtime>");
      }
      const auto bytes = File(directory / "observed-args.json",
                              Sha(Member(row, "files"), "observed-args.json"));
      Json observed;
      Check(io::ParseJson(bytes, &observed).ok() && Same(observed, args),
            kFailure);
    }
    const auto cfg = Read("configuration.wire");
    const auto& caps = Member(current, "capabilities");
    Check(Same(Read("capabilities.json"), caps) &&
              Sha(cfg, "protocol_source_sha256") ==
                  Sha(caps, "protocol_source_sha256") &&
              Flag(Member(cfg, "application_state"), "live_recordings") == live,
          kFailure);
    auto effective = Effective(cfg, capacity, primary);
    Check(Integer(effective, "public_port") == Integer(plan, "port") &&
              Integer(effective, "operations_port") ==
                  Integer(plan, "operations_port"),
          kFailure);
    // Each trial reserves its own loopback listeners. Only compare the
    // common settings after verifying this trial's observed port numbers.
    for (auto key : {"public_port", "operations_port"})
      Set(effective, key, Member(Member(current, "configuration"), key));
    Check(Same(effective, Member(current, "configuration")), kFailure);
    const auto expected =
        model ? Integer(Member(current, "startup_memory"), "required_bytes")
              : Integer(prior, "startup_required_bytes");
    Admission(row, capacity, cfg, prior, expected);
    const auto quota = Read("quota.json");
    Check(Same(quota, Member(row, "quota")), kFailure);
    Quota(quota, cfg);
    const auto drained = Read("final-drained.json");
    for (auto key :
         {"q4t_active_chats", "q4t_realtime_sessions",
          "q4t_realtime_host_reserved_bytes", "q4t_seq_slots_free"}) {
      const auto& number = Member(drained, key);
      Check(number.IsNumber() &&
                number.str == (std::string_view(key) == "q4t_seq_slots_free"
                                   ? "1.0"
                                   : "0.0"),
            kFailure);
    }
    const auto& hashes = Member(row, "files");
    std::istringstream samples(
        File(directory / "available.jsonl", Sha(hashes, "available.jsonl")));
    std::string line;
    size_t i = 0;
    uint64_t start = 0;
    const auto& values = Member(row, "available").array;
    while (std::getline(samples, line)) {
      auto sample = Decode(line);
      auto ns = Integer(sample, "ns");
      if (!i) start = ns;
      Check(i < values.size() && ns >= start && ns < 120000000000ULL &&
                Integer(sample, "threshold") == Integer(row, "threshold") &&
                Same(Member(sample, "available"), values[i]) &&
                Same(Unsigned((ns - start) / 1000),
                     Member(row, "sample_offsets_us").array[i]),
            kFailure);
      ++i;
    }
    Check(i == values.size(), kFailure);
  }
};

const Json& Only(const Json& json, const char* name) {
  const auto& v = Member(json, name);
  Check(v.IsArray() && v.array.size() == 1, kFailure);
  return v.array.front();
}

const Json& Chat(const Json& json, std::string_view stop = "stop") {
  const auto& choice = Only(json, "choices");
  Check(Text(choice, "finish_reason") == stop, kFailure);
  return Member(choice, "message");
}

Json Live(const Capture& trial, const Json& workers, const Json& approval,
          const Json& current, const Json& retained) {
  auto obs = trial.Read("observation.json");
  const auto proof = trial.Read("interruption.json");
  const auto& sdk = Member(proof, "sdk");
  const auto& error = Member(sdk, "error");
  const auto name = Text(trial.row, "profile");
  Check(Integer(Member(trial.row, "counts"), "sdk_posts") == 1 &&
            Text(obs, "profile") == name &&
            Same(Member(obs, "capacity"), Member(current, "capacity")) &&
            Flag(obs, "mtp_enabled") == (name == "primary") &&
            Sha(obs, "protocol") == Sha(Member(current, "capabilities"),
                                        "protocol_source_sha256") &&
            Same(Member(obs, "worker_files"), Member(workers, "files")) &&
            Integer(obs, "media_created") == 201 &&
            Flag(obs, "session_closed") && Flag(obs, "recordings_enabled") &&
            Text(obs, "conversation") ==
                (name == "primary" ? "created" : "recovered") &&
            Text(obs, "returned_chat") == "42" &&
            Text(Chat(trial.Read("core-after.wire")), "content") == "42",
        kFailure);
  Check(
      Text(sdk, "status") == "failed" && Integer(sdk, "other") == 404 &&
          Same(Member(sdk, "observed"), List({String("failed")})) &&
          Text(error, "code") == "server_error" &&
          Text(error, "type") == "background_execution_interrupted" &&
          Same(Member(sdk, "replay"), List({String("response.failed")})) &&
          Integer(proof, "from_revision") == 5 &&
          Integer(proof, "to_revision") == 6 &&
          Sha(proof, "original_sha256") == Sha(trial.row, "original_sha256") &&
          Sha(proof, "terminal_sha256") == Sha(trial.row, "terminal_sha256"),
      kFailure);
  obs.object.emplace_back("interruption", proof);
  // Voice conditioning is retained with its own original capacity receipt.
  auto hashes = Member(trial.row, "files");
  Check(!hashes.Has(kVoice), kFailure);
  hashes.object.emplace_back(
      kVoice, String(Digest(Canonical(Member(retained, "prompt_voice")))));
  return Object({{"observation", std::move(obs)},
                 {"workers", workers},
                 {"acceptance_sha256", String(Digest(Canonical(approval)))},
                 {"evidence_sha256", std::move(hashes)}});
}

// Bind the fixed qualification requests independently of the capture's file
// digests. native_service_pair.py compares these against profile_requests and
// the original unlabelled video fixture. Only the follow-up varies per trial.
void Requests(const Capture& trial, const Json& fresh) {
  auto fixed = [&](const char* name, const char* pin, const char* field) {
    auto request = trial.Read(name);
    const auto& response = Member(fresh, field);
    const auto& reply = std::string_view(field) == "media"
                            ? Member(response, "response")
                            : response;
    Check(Digest(Canonical(request)) == pin &&
              Text(request, "model") == Text(reply, "model"),
          kFailure);
    return request;
  };
  fixed("schema-input.json",
        "6d632a3807ba6a235536836be75ea73c8a56bba789290e03379fb9db3e50e25c",
        "schema");
  fixed("embedding-input.json",
        "e150572cc993363a9334173065416612e1aa92051e4d23455a7495c112976ca6",
        "embedding");
  auto media =
      fixed("media-input.json",
            "dcf5080bffd4f31e79d86b12ffaf5cfdefbd17cbf85fb1fa17d44f04446f2f1e",
            "media");
  Check(Same(media, Member(Member(fresh, "media"), "request")), kFailure);
  auto follow =
      fixed("call-input.json",
            "ab46bd073472da6642ed7a4d5a069ebfa0fac37f27804b8a6f2caf9d185d4112",
            "tool_call");
  const auto& assistant = Chat(Member(fresh, "tool_call"), "tool_calls");
  const auto& result = Member(fresh, "tool_result");
  Set(follow, "tool_choice", String("none"));
  Set(follow, "messages",
      List({Only(follow, "messages"), assistant, Member(fresh, "tool_reply")}));
  Check(Text(assistant, "role") == "assistant" &&
            Same(follow, trial.Read("result-input.json")) &&
            Text(result, "model") == Text(follow, "model") &&
            Text(Chat(result), "role") == "assistant" &&
            !Chat(result).Has("tool_calls"),
        kFailure);
}

Json Application(const Capture& trial) {
  const auto& counts = Member(trial.row, "counts");
  Check(Integer(counts, "embeddings") == 1 && Integer(counts, "videos") == 1 &&
            Integer(trial.row, "https") == 5,
        kFailure);
  auto fresh = trial.Read("fresh.json");
  Check(w::HasKeys(fresh, {"schema", "tool_call", "tool_reply", "tool_result",
                           "tool_source", "embedding", "media"}),
        kFailure);
  Requests(trial, fresh);
  for (auto [label, field] : {std::pair{"schema", "schema"},
                              {"call", "tool_call"},
                              {"result", "tool_result"},
                              {"embedding", "embedding"},
                              {"media", "media"}}) {
    const auto output =
        trial.Read((std::string(label) + "-output.json").c_str());
    const auto& actual = Member(fresh, field);
    const bool media = std::string_view(field) == "media";
    Check(Integer(output, "status") == 200 &&
              Same(Member(output, "reply"),
                   media ? Member(actual, "response") : actual),
          kFailure);
  }
  const auto& schema = Member(fresh, "schema");
  Check(Same(Decode(Text(Chat(schema), "content")),
             Object({{"answer", Unsigned(42)}})),
        kFailure);
  const auto& src = Member(fresh, "tool_source");
  const auto& call =
      Only(Chat(Member(fresh, "tool_call"), "tool_calls"), "tool_calls");
  const auto& fn = Member(call, "function");
  const auto& reply = Member(fresh, "tool_reply");
  const auto& document = Member(src, "content");
  Check(document.IsString() && !document.str.empty() &&
            document.str.size() <= 128 * 1024,
        kFailure);
  const auto digest = Digest(document.str);
  const auto short_id = digest.substr(0, 12);
  const auto path = Text(src, "path");
  Check(path == "docs/SERVE_MEMORY_STOP_2026-11-03.md" &&
            digest == Sha(trial.row, "tool_digest") &&
            !Text(call, "id").empty() && Text(call, "type") == "function" &&
            Text(fn, "name") == "project_document" &&
            Same(Decode(Text(fn, "arguments")),
                 Object({{"path", String(path)}})) &&
            Text(reply, "tool_call_id") == Text(call, "id") &&
            Text(reply, "role") == "tool" &&
            Same(Decode(Text(reply, "content")),
                 Object({{"path", String(path)},
                         {"sha256", String(digest)},
                         {"answer", String(short_id)}})) &&
            Text(Chat(Member(fresh, "tool_result")), "content") == short_id,
        kFailure);
  const auto& embedding = Member(fresh, "embedding");
  const auto& item = Only(embedding, "data");
  const auto& vector = Member(item, "embedding");
  Check(Text(embedding, "object") == "list" &&
            Text(item, "object") == "embedding" &&
            Integer(item, "index") == 0 && vector.IsArray() &&
            vector.array.size() == 32,
        kFailure);
  double norm = 0;
  for (const auto& v : vector.array) {
    Check(v.IsNumber(), kFailure);
    norm += v.number * v.number;
  }
  const auto& clip = Member(Member(fresh, "media"), "response");
  const auto& text = Only(Only(clip, "output"), "content");
  Check(norm > .999 && norm < 1.001 && Text(clip, "status") == "completed" &&
            Text(text, "type") == "output_text" &&
            Same(Decode(Text(text, "text")),
                 Object({{"start", String("red")}, {"end", String("blue")}})),
        kFailure);
  return fresh;
}
}  // namespace

void CheckGroup(const Json& group, const Path& path) {
  Processes owners{};
  std::set<uint64_t> unique;
  for (size_t i = 0; i < owners.size(); ++i) {
    owners[i] = Integer(Row(group, i), "pid");
    Check(owners[i] > 1 && unique.insert(owners[i]).second, kFailure);
  }
  Environment(Member(group, "lease"), path / "lease", owners);
}

Qualification Qualify(const Json& review, const Json& capacity,
                      const Json& images, const Json& previous,
                      const Path& base, const Path& live, const Path& app,
                      size_t role, const ModelProof* portable) {
  const auto* label = kRoles.at(role);
  const auto& current = Member(capacity, label);
  auto identity = Member(current, "identity");
  const auto& old = Member(previous, "recovery_profiles");
  const auto& apps = Member(review, "application");
  const auto& realtime = Member(review, "live");
  auto registry = old;
  auto migrated = Member(old, "identity");
  const auto* model = capacity.Find("qualification_model");
  if (model) {
    Check(portable && Same(Member(*model, "content"), portable->content) &&
              Same(Member(*model, "inventory"), portable->inventory),
          "new model requires measured portable evidence");
    Set(migrated, "model_assets", portable->content);
    Set(migrated, "model_files", Member(*model, "model_files"));
  }
  for (auto key : {"binary_sha256", "protocol_sha256"})
    Set(migrated, key, Member(identity, key));
  Check(Same(migrated, identity) &&
            Sha(identity, "binary_sha256") ==
                Sha(Member(images, "live_workers"), "engine_sha256") &&
            Sha(current, "images_sha256") == package::Pin(images),
        kFailure);
  // Only project the exact physical installation that produced the signed
  // capacity and business evidence. A different checkpoint needs new proof.
  if (portable && !model) {
    Check(Same(Member(previous, "model_assets"),
               Member(identity, "model_assets")) &&
              Text(portable->inventory, "model_assets_sha256") ==
                  Digest(Canonical(Member(identity, "model_assets"))) &&
              Text(portable->inventory, "model_files_sha256") ==
                  Digest(Canonical(Member(identity, "model_files"))),
          "portable model differs from qualification");
    Set(identity, "model_assets", portable->content);
  }
  Set(registry, "identity", identity);
  auto receipts = Object({});
  Qualification result;
  for (size_t j = 0; j < kProfiles.size(); ++j) {
    const auto* name = kProfiles[j];
    const auto& profile = Member(Member(current, "profiles"), name);
    const auto& prior = Member(Member(old, "qualifications"), name);
    const auto idx = j * 2 + role;
    const Capture rtc{live / label / name, Row(realtime, idx)};
    const Capture core{app / label / name, Row(apps, idx)};
    Check(Same(Member(profile, "capacity"),
               Member(Member(old, "profiles"), name)) &&
              Text(profile, "profile") == name,
          kFailure);
    rtc.Validate(profile, images, prior, true, model);
    core.Validate(profile, images, prior, false, model);
    const auto filename = std::string("profile-") + name + ".json";
    const auto old_pin = Sha(prior, "evidence_sha256");
    Check(old_pin == Sha(Member(previous, "files"), filename.c_str()),
          kFailure);
    auto data = Retained(base / filename, old_pin, name, old,
                         Member(review, "retained"));
    auto fresh = Application(core);
    for (auto& item : fresh.object) data.object.push_back(std::move(item));
    data.object.emplace_back("live", Live(rtc, Member(images, "live_workers"),
                                          realtime, profile, data));
    const auto& startup = Member(profile, "startup_memory");
    const auto& capacity_lease = Member(profile, "environment");
    auto reuse = Object(
        {{"format",
          String(role ? "q4t-native-fallback-v1" : "q4t-native-primary-v1")},
         {"previous", String(old_pin)},
         {"retained", Member(review, "retained")},
         {"previous_manifest_sha256",
          Member(current, "previous_manifest_sha256")},
         {"capacity_sha256", Member(review, "capacity_sha256")},
         {"application_sha256", String(Digest(Canonical(apps)))},
         {"application_files", Member(core.row, "files")},
         {"observations_sha256", Member(profile, "observations_sha256")}});
    if (model) {
      // Historical compatibility fixtures keep their own identity. Only
      // this release's observations refer to the new checkpoint.
      reuse.object.emplace_back(
          "previous_identity_sha256",
          String(Digest(Canonical(Member(old, "identity")))));
      reuse.object.emplace_back("measured_content_sha256",
                                Member(portable->content, "sha256"));
    }
    Json record = Object({{"format", String("q4t-profile-business-native-v1")},
                          {"profile", String(name)},
                          {"identity", identity},
                          {"capacity", Member(profile, "capacity")},
                          {"capabilities", Member(profile, "capabilities")},
                          {"configuration", Member(profile, "configuration")},
                          {"environment", capacity_lease},
                          {"startup_memory", startup},
                          {"images_sha256", Member(current, "images_sha256")},
                          {"reused_business", reuse}});
    record.object.emplace_back("business", std::move(data));
    auto& bytes = result.records[j];
    AppendRecord(record, bytes, 0);
    bytes += '\n';
    receipts.object.emplace_back(
        name,
        Object({{"profile", String(name)},
                {"identity_sha256", String(Digest(Canonical(identity)))},
                {"capacity_sha256",
                 String(Digest(Canonical(Member(profile, "capacity"))))},
                {"startup_required_bytes", Member(startup, "required_bytes")},
                {"capabilities_sha256", Member(current, "capabilities_sha256")},
                {"evidence_sha256", String(Digest(bytes))}}));
  }
  Set(registry, "qualifications", std::move(receipts));
  result.registry = std::move(registry);
  return result;
}
}  // namespace q4t::service::native::registration::evidence
