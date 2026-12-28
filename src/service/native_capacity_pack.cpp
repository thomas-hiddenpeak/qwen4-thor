// Retain the observed launch contract without making any publication
// decision. The hashes for the pair, business and lease come from review.
#include "native_capacity_pack.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <charconv>
#include <cstdio>
#include <filesystem>
#include <set>
#include <sstream>
#include <stdexcept>

#include "native_business_pack.h"
#include "native_package_format.h"
#include "native_registration.h"

namespace q4t::service::native::registration {
namespace evidence {
constexpr auto kLease = "incomplete capacity lease";
constexpr auto kMemory = "capacity admission differs";
constexpr auto kBusiness = "incomplete capacity business";
constexpr auto kSettings = "capacity settings differ";
constexpr auto kOutput = "expected a new private capacity file";
constexpr uint64_t kMiB = 1024 * 1024;

ModelProof CheckQualificationModel(const Json& model) {
  Check(w::HasKeys(model, {"format", "model_dir", "content", "inventory",
                           "model_files"}) &&
            Text(model, "format") == "q4t-qualification-model-v1",
        "invalid qualification model");
  const auto& metadata = Member(model, "model_files");
  const auto& inventory = Member(model, "inventory");
  CheckModelInventory(inventory);
  CheckModelContent(Member(model, "content"));
  Check(metadata.IsObject() &&
            metadata.object.size() == Integer(inventory, "model_files") &&
            Digest(Canonical(metadata)) == Sha(inventory, "model_files_sha256"),
        "qualification metadata differs");
  auto proof = MeasureModel(Text(model, "model_dir"));
  Check(Same(proof.content, Member(model, "content")) &&
            Same(proof.inventory, inventory),
        "qualification model changed");
  return proof;
}

void CheckModelArguments(const Json& args, const Json& model) {
  Check(args.IsArray(), kSettings);
  unsigned count = 0;
  for (size_t i = 0; i < args.array.size(); ++i) {
    const auto& arg = args.array[i];
    Check(arg.IsString() && !arg.str.starts_with("--model-dir="), kSettings);
    if (arg.str != "--model-dir") continue;
    Check(++count == 1 && i + 1 < args.array.size() &&
              Same(args.array[i + 1], Member(model, "model_dir")),
          "wrong qualification model directory");
  }
  Check(count == 1, "missing qualification model directory");
}

uint64_t Scalar(const Json& n) {
  uint64_t number = 0;
  const auto* end = n.str.data() + n.str.size();
  auto result = std::from_chars(n.str.data(), end, number);
  Check(n.IsNumber() && result.ec == std::errc{} && result.ptr == end, kMemory);
  return number;
}

void Completed(const Json& lease) {
  const auto& nvml = Member(lease, "nvml_session");
  Check(Text(lease, "status") == "COMPLETED" &&
            Integer(lease, "child_returncode") == 0 &&
            Text(lease, "compute_backend") == "nvml" &&
            Flag(lease, "lease_inherited_by_child") &&
            !Flag(lease, "performance_acceptance") &&
            Text(nvml, "status") == "OK" && Flag(nvml, "worker_reaped") &&
            !Integer(nvml, "worker_returncode") &&
            Integer(nvml, "queries") > 0 &&
            Integer(nvml, "queries") == Integer(nvml, "completed_queries"),
        kLease);
}

// A different, successfully completed lease cannot cover these requests.
// Reconcile the raw execution results and the ordered GPU owners before
// discarding their local process identifiers.
Processes Executions(const Json& runs, const Json& rows) {
  Check(w::HasKeys(runs, {"primary", "fallback"}), kBusiness);
  Processes processes{};
  std::set<uint64_t> seen;
  for (size_t i = 0; i < processes.size(); ++i) {
    const auto& role = Member(runs, kRoles[i % 2]);
    Check(w::HasKeys(role, {"primary", "light"}), kBusiness);
    const auto& run = Member(role, kProfiles[i / 2]);
    const auto& row = rows.array.at(i);
    processes[i] = Integer(run, "pid");
    Check(processes[i] > 0 && seen.insert(processes[i]).second, kLease);
    for (auto key : {"role", "profile", "starts", "status", "model_exit",
                     "registered_unchanged", "ports_free", "quota",
                     "http_calls", "model_requests", "engine", "protocol",
                     "ingress", "customer_sha256", "wire_sha256",
                     "capabilities", "configuration", "normalized_arguments"})
      Check(Same(Member(run, key), Member(row, key)), kBusiness);
    if (row.Has("qualification_model_sha256"))
      Check(Sha(run, "qualification_model_sha256") ==
                Sha(row, "qualification_model_sha256"),
            kBusiness);
    const auto& checks = Member(Member(row, "memory"), "checks");
    Check(Same(Member(run, "before_allocations"),
               Member(checks, "before_allocations")),
          kMemory);
    if (i < 2) {
      Check(Sha(run, "shell_sha256") == Sha(row, "shell_sha256"), kBusiness);
      for (auto key : {"create_events", "replayed_events", "foreign",
                       "requests", "generations", "wire_sha256"})
        Check(Same(Member(Member(run, "delegated"), key),
                   Member(Member(row, "delegated"), key)),
              kBusiness);
    } else {
      Check(Member(run, "delegated").IsNull() && !run.Has("shell_sha256"),
            kBusiness);
    }
  }
  return processes;
}

Json Environment(const Json& receipt, const Path& directory,
                 const Processes& processes) {
  Completed(receipt);
  Check(Flag(receipt, "released"), kLease);
  const auto& files = Member(receipt, "sha256");
  const auto raw = [&](const char* name) {
    return File(directory / name, Sha(files, name));
  };
  const auto lease = Decode(raw("exit.json"));
  Completed(lease);
  const auto& nvml = Member(lease, "nvml_session");
  const auto count = Integer(nvml, "queries");
  Check(Integer(Member(receipt, "nvml_session"), "queries") == count &&
            Text(lease, "nvml_worker_lifetime") == "lease" &&
            Text(Member(nvml, "shutdown"), "status") == "OK" &&
            !Flag(lease, "external_lease"),
        kLease);
  std::istringstream queries(raw("nvml-queries.jsonl"));
  std::set<std::string> ids;
  size_t observed = 0;
  std::string line;
  while (std::getline(queries, line)) {
    const auto q = Decode(line);
    const auto& pids = Member(q, "pids");
    Check(pids.IsArray() && pids.array.size() <= 1, kLease);
    if (!pids.array.empty()) {
      const auto pid = Scalar(pids.array.front());
      if (!observed || pid != processes[observed - 1]) {
        Check(observed < processes.size() && processes[observed] == pid,
              kLease);
        ++observed;
      }
    }
    Check(Text(q, "operation") == "query" && Text(q, "status") == "OK" &&
              Text(q, "worker_lifetime") == "lease" &&
              Integer(q, "worker_pid") == Integer(nvml, "worker_pid") &&
              ids.insert(Text(q, "request_id")).second,
          kLease);
  }
  Check(count == ids.size() && observed == processes.size(), kLease);
  std::istringstream events(raw("events.jsonl"));
  constexpr std::array start{"lease_acquired", "cleanup_capabilities",
                             "preflight", "child_started"};
  size_t index = 0;
  uint64_t owner = 0;
  bool released = false;
  while (std::getline(events, line)) {
    const auto e = Decode(line);
    const auto kind = Text(e, "event");
    if (!index) owner = Integer(e, "pid");
    Check(!released && owner && Integer(e, "pid") == owner, kLease);
    if (index < start.size()) {
      Check(kind == start[index], kLease);
    } else if (kind == "lease_released") {
      Check(Text(e, "status") == "COMPLETED", kLease);
      released = true;
    } else {
      Check(kind == "monitor", kLease);
    }
    if (kind == "preflight" || kind == "monitor")
      Check(Same(Member(e, "conflicts"), List()) &&
                Integer(e, "unreadable_processes") == 0,
            kLease);
    ++index;
  }
  Check(released && count >= 2 && index == count + start.size(), kLease);
  auto env = Object({{"status", String("PASS")},
                     {"env_abort", Boolean(false)},
                     {"all_queries_ok", Boolean(true)},
                     {"cleanup_complete", Boolean(true)},
                     {"nvml_queries", Unsigned(count)},
                     {"lease_result_sha256", Member(files, "exit.json")}});
  profiles::Environment(env);
  return env;
}

void Admission(const Json& row, const Json& profile, const Json& observed,
               const Json& prior, uint64_t expected) {
  const auto& memory = Member(observed, "startup_memory");
  Check(Same(memory, Member(row, "memory")) && Flag(memory, "enabled") &&
            !Flag(memory, "hard_limit") &&
            !Flag(memory, "snapshot_is_reservation") &&
            Text(memory, "failure_policy") == "stop_startup" &&
            Text(memory, "source") == "linux_global_mem_available" &&
            Text(memory, "estimate") == "allocation_budget_peak",
        kMemory);
  const auto& checks = Member(memory, "checks");
  const auto& allocation = Member(checks, "before_allocations");
  const auto required = profiles::Memory(allocation, profile);
  const auto margin = Integer(allocation, "headroom_bytes");
  // A new checkpoint has its own reviewed allocation budget. Keep the
  // stricter of both preflight floors throughout the transition.
  const auto floor =
      std::max(expected, Integer(prior, "startup_required_bytes"));
  Check(margin == 2048 * kMiB && required == expected &&
            floor <= UINT64_MAX - 512 * kMiB &&
            Integer(row, "threshold") == floor + 512 * kMiB,
        kMemory);
  for (const auto* phase : {"before_metadata", "before_ready"}) {
    const auto& check = Member(checks, phase);
    const auto available = Integer(check, "observed_available_bytes");
    Check(Text(check, "state") == "admitted" &&
              Member(check, "estimate_bytes").IsNull() &&
              Integer(check, "headroom_bytes") == margin &&
              Integer(check, "required_bytes") == margin &&
              available >= margin &&
              available <= Integer(check, "observed_total_bytes"),
          kMemory);
  }
  const auto& values = Member(row, "available");
  const auto& times = Member(row, "sample_offsets_us");
  Check(values.IsArray() && times.IsArray() &&
            values.array.size() == times.array.size() &&
            values.array.size() >= 4,
        kMemory);
  uint64_t last = 0;
  unsigned consecutive = 0;
  for (size_t i = 0; i < times.array.size(); ++i) {
    const auto t = Scalar(times.array[i]);
    Check(t < 120000000 && (i ? t >= last + 1000000 : !t), kMemory);
    last = t;
    consecutive = Scalar(values.array[i]) >= Integer(row, "threshold")
                      ? consecutive + 1
                      : 0;
    Check((consecutive == 4) == (i + 1 == times.array.size()), kMemory);
  }
}

// Project only the public effective settings. Keep the observed ports of
// the trial, never a launch command, access policy or workspace path.
Json Effective(const Json& cfg, const Json& capacity, bool primary) {
  const auto& memory = Member(cfg, "memory_admission");
  const auto& startup = Member(cfg, "startup_memory");
  const auto& runtime = Member(cfg, "runtime");
  const auto& limits = Member(cfg, "limits");
  const auto& listeners = Member(cfg, "listeners");
  const auto& serving = Member(listeners, "public");
  const auto& operations = Member(listeners, "operations");
  const auto& quota = Member(cfg, "cuda_allocation_quota");
  const auto& pool = Member(cfg, "cuda_async_pool");
  const auto handlers = Integer(limits, "business_connections");
  const auto port = Integer(serving, "port");
  const auto ops = Integer(operations, "port");
  Check(Text(cfg, "profile") == "q4t-config-v1" &&
            Integer(cfg, "observability_version") == 5 &&
            MatchesCapacity(profiles::ModelCapacity(capacity), cfg) &&
            !Flag(memory, "hard_limit") &&
            !Flag(runtime, "whole_server_ram_limit") &&
            !Flag(quota, "physical_ram_limit") &&
            !Flag(pool, "whole_server_ram_limit") &&
            Text(serving, "host") == "127.0.0.1" &&
            Text(operations, "host") == "127.0.0.1" && port && ops &&
            port != ops && port <= 65535 && ops <= 65535 &&
            Flag(operations, "enabled") &&
            Flag(operations, "unclassified_shares_operations_total") &&
            handlers && handlers <= 0x7fffffff - 16 &&
            Integer(limits, "observation_connections") == 4 &&
            Integer(limits, "control_connections") == 4 &&
            Integer(limits, "connection_handlers") == handlers + 16 &&
            Integer(limits, "public_connection_handlers") == handlers + 8 &&
            Integer(limits, "operations_connection_handlers") == 8 &&
            !Flag(limits, "unclassified_shares_total"),
        kSettings);
  const auto effective = [](const Json& obj, const char* key) {
    return Unsigned(Integer(Member(obj, key), "effective"));
  };
  auto out = Object(
      {{"protocol_sha256", Member(cfg, "protocol_source_sha256")},
       {"public_host", Member(serving, "host")},
       {"public_port", Unsigned(port)},
       {"operations_port", Unsigned(ops)},
       {"memory_floor_mib", effective(memory, "min_available_mib")},
       {"memory_recovery_mib", Member(memory, "recovery_threshold_mib")},
       {"memory_enabled", Member(memory, "enabled")},
       {"whole_server_ram_limit", Boolean(false)},
       {"startup_memory_headroom_mib", effective(startup, "headroom_mib")},
       {"cuda_allocation_limit_mib", Member(quota, "requested_mib")},
       {"cuda_async_pool_limit_mib", Member(pool, "requested_mib")}});
  for (auto name :
       {"max_context_tokens", "max_sequences", "prefill_chunk_tokens",
        "request_deadline_ms", "max_inflight_requests", "max_queued_requests",
        "default_output_tokens"})
    out.object.emplace_back(name, effective(cfg, name));
  for (auto name :
       {"mtp_enabled", "mtp_k", "structured_backend", "media_enabled"})
    out.object.emplace_back(name, Member(runtime, name));
  for (auto name : {"business_connections", "control_connections",
                    "observation_connections", "connection_handlers"})
    out.object.emplace_back(name, Member(limits, name));
  profiles::Configuration(capacity, out, primary);
  return out;
}

std::string Capabilities(Json value, const Json& old, const Json& prior,
                         const Json& identity, bool primary) {
  auto runtime = Member(value, "runtime");
  Check(Flag(runtime, "mtp_enabled") == primary &&
            Flag(runtime, "media_enabled") &&
            Sha(value, "protocol_source_sha256") ==
                Sha(identity, "protocol_sha256") &&
            Same(Member(value, "model_aliases"), List()),
        kSettings);
  std::erase_if(runtime.object,
                [](const auto& item) { return item.first == "mtp_enabled"; });
  Set(value, "runtime", runtime);
  const auto pin = Digest(Canonical(value));
  // The reviewed implementation changes must round-trip to the old
  // capability digest. All other advertised behavior stays identical.
  auto uploads = Member(value, "uploads");
  auto grammar = Member(value, "structured_output");
  Check(Text(uploads, "md5") == "optional_native_request_local" &&
            Text(grammar, "backend") == "q4t_native" &&
            Text(grammar, "backend_revision") == "q4t-grammar-v1",
        kSettings);
  Set(uploads, "md5", String("optional_system_libcrypto_request_local"));
  Set(grammar, "backend", String("xgrammar"));
  Set(grammar, "backend_revision",
      String("ca1acf28bf35b9ba9092800b69aebc7d4ce1f7a7"));
  Set(value, "uploads", uploads);
  Set(value, "structured_output", grammar);
  Set(value, "protocol_source_sha256", Member(old, "protocol"));
  Check(Digest(Canonical(value)) == Sha(prior, "capabilities_sha256"),
        "unreviewed capability change");
  return pin;
}

void Quota(const Json& quota, const Json& config) {
  Check(Text(quota, "event") == "server_destroyed" &&
            Text(quota, "scope") == "process_requested_cuda_bytes" &&
            Flag(quota, "enabled") && !Flag(quota, "poisoned") &&
            !Flag(quota, "physical_ram_limit") &&
            Integer(quota, "limit_bytes") ==
                Integer(Member(config, "cuda_allocation_quota"),
                        "effective_limit_bytes") &&
            Integer(quota, "peak_bytes") > 0 &&
            Integer(quota, "peak_bytes") <= Integer(quota, "limit_bytes"),
        kMemory);
  for (auto key :
       {"charged_bytes", "live_bytes", "pending_bytes", "unknown_bytes",
        "entries", "byte_rejections", "entry_rejections", "stream_rejections",
        "contract_failures", "backend_failures"})
    Check(!Integer(quota, key), kMemory);
}

void Business(const Path& capture, const Json& row, const Json& approval,
              bool primary, const Json* model) {
  Check(Text(row, "status") == "PASS" && Integer(row, "starts") == 1 &&
            Integer(row, "model_exit") == 0 &&
            Flag(row, "registered_unchanged") && Flag(row, "ports_free") &&
            Integer(row, "http_calls") == (primary ? 21 : 5) &&
            Integer(row, "model_requests") == (primary ? 5 : 2),
        kBusiness);
  const auto raw = File(capture / "process-arguments.json",
                        Sha(row, "normalized_arguments"));
  if (model) {
    Json args;
    Check(io::ParseJson(raw, &args).ok() &&
              Same(Decode(File(capture / "qualification-model.json",
                               Sha(row, "qualification_model_sha256"))),
                   *model),
          "capacity model observation differs");
    CheckModelArguments(args, *model);
  }
  File(capture / "http.json.gz", Sha(row, "wire_sha256"));
  const auto sdk =
      Decode(File(capture / "sdk.json", Sha(row, "customer_sha256")));
  const auto& summary = Member(row, "sdk");
  for (auto name : {"official_python", "source_sha256", "capacity", "transport",
                    "requests", "model_requests", "stored_matches",
                    "foreign_status", "final_event", "reason"})
    Check(Same(Member(summary, name), Member(sdk, name)), kBusiness);
  Check(Text(sdk, "capacity") == Text(row, "profile") &&
            Text(sdk, "transport") == "https" &&
            Sha(sdk, "source_sha256") == Sha(approval, "source_sha256") &&
            Integer(sdk, "requests") == 4 &&
            Integer(sdk, "model_requests") == 2 &&
            Flag(sdk, "stored_matches") &&
            Integer(sdk, "foreign_status") == 404 &&
            Text(sdk, "final_event") == "response.completed" &&
            Text(sdk, "reason") == "completed" &&
            !Text(sdk, "answer").empty() && !Text(sdk, "citation").empty(),
        kBusiness);
  if (!primary) return;
  const auto& delegated = Member(row, "delegated");
  File(capture / "delegated.json.gz", Sha(delegated, "wire_sha256"));
  Check(Integer(delegated, "create_events") > 0 &&
            Integer(delegated, "create_events") ==
                Integer(delegated, "replayed_events") &&
            Integer(delegated, "foreign") == 404 &&
            Integer(delegated, "requests") == 4 &&
            Integer(delegated, "generations") == 1,
        kBusiness);
  const auto shell =
      Decode(File(capture / "business.json", Sha(row, "shell_sha256")));
  const auto& requests = Member(shell, "requests");
  Check(requests.IsArray() && requests.array.size() == 12 &&
            Member(shell, "answers").IsArray() &&
            Member(shell, "answers").array.size() == 2,
        kBusiness);
  std::set<std::string> pending;
  for (auto mode : {"direct", "program"})
    for (auto action :
         {"", "-stored", "-replay", "-file", "-download", "-foreign"})
      pending.insert(std::string(mode) + action);
  for (const auto& item : requests.array) {
    const auto name = Text(item, "name");
    Check(pending.erase(name) == 1 &&
              Integer(item, "status") ==
                  (name.ends_with("-foreign") ? 404 : 200) &&
              Integer(Member(row, "shell"), name.c_str()) ==
                  Integer(item, "status"),
          kBusiness);
  }
}

Json Role(const Json& old, const Json& candidate, const Json& approval,
          const Json& env, const Json& pair, const Path& parent,
          const Path& captures, size_t index, const Json& baseline) {
  const auto* model = baseline.Find("qualification_model");
  const auto* role = kRoles[index];
  const auto& actual = Member(pair, role);
  const auto previous =
      Decode(File(parent / "manifest.json", Sha(old, "manifest")));
  const auto& registry = Member(previous, "recovery_profiles");
  const auto& profiles = Member(registry, "profiles");
  const auto& receipts = Member(registry, "qualifications");
  auto identity = Member(registry, "identity");
  Check(!package::Native(previous) && Text(old, "role") == role &&
            Text(candidate, "role") == role &&
            Text(registry, "format") == "q4t-recovery-profiles-v1" &&
            Sha(identity, "protocol_sha256") == Sha(old, "protocol") &&
            Sha(identity, "binary_sha256") == Sha(old, "engine") &&
            Sha(Member(previous, "files"), "bin/q4t-ingress") ==
                Sha(old, "ingress") &&
            Sha(candidate, "images_sha256") == Sha(actual, "images_sha256") &&
            Sha(candidate, "engine") == Sha(actual, "engine_sha256") &&
            Sha(candidate, "engine") != Sha(old, "engine") &&
            Sha(candidate, "protocol") != Sha(old, "protocol"),
        kChanged);
  const auto old_identity = Digest(Canonical(identity));
  Set(identity, "binary_sha256", Member(candidate, "engine"));
  Set(identity, "protocol_sha256", Member(candidate, "protocol"));
  if (model) {
    Set(identity, "model_assets", Member(*model, "content"));
    Set(identity, "model_files", Member(*model, "model_files"));
  }
  auto records = Object({});
  std::string shared;
  for (size_t pos = 0; pos < kProfiles.size(); ++pos) {
    const auto* name = kProfiles[pos];
    const auto primary = pos == 0;
    const auto& capacity = Member(profiles, name);
    const auto& prior = Member(receipts, name);
    const auto& row =
        Member(approval, "rows").array.at(pos * kRoles.size() + index);
    Check(Text(row, "role") == role && Text(row, "profile") == name &&
              Text(prior, "profile") == name &&
              Sha(prior, "identity_sha256") == old_identity &&
              Sha(prior, "capacity_sha256") == Digest(Canonical(capacity)),
          kChanged);
    for (auto key : {"engine", "ingress", "protocol"})
      Check(Sha(candidate, key) == Sha(row, key), kChanged);
    const auto path = captures / role / name;
    const auto cfg =
        Decode(File(path / "settings.wire", Sha(row, "configuration")));
    const auto caps =
        Decode(File(path / "capabilities.wire", Sha(row, "capabilities")));
    Check(Text(cfg, "model") == Text(caps, "model") &&
              Same(Member(cfg, "model_aliases"), List()) &&
              Sha(cfg, "protocol_source_sha256") == Sha(candidate, "protocol"),
          kSettings);
    const auto config = Effective(cfg, capacity, primary);
    const auto expected =
        model ? Integer(Member(baseline, "startup_required_bytes"), name)
              : Integer(prior, "startup_required_bytes");
    Admission(row, capacity, cfg, prior, expected);
    Quota(Member(row, "quota"), cfg);
    Business(path, row, approval, primary, model);
    const auto digest = Capabilities(caps, old, prior, identity, primary);
    if (primary) shared = digest;
    Check(shared == digest, kSettings);
    const auto& checks = Member(Member(cfg, "startup_memory"), "checks");
    records.object.emplace_back(
        name,
        Object({{"profile", String(name)},
                {"capacity", capacity},
                {"configuration", config},
                {"capabilities", caps},
                {"startup_memory", Member(checks, "before_allocations")},
                {"environment", env},
                {"observations_sha256", String(Digest(Canonical(row)))}}));
  }
  return Object({{"identity", identity},
                 {"profiles", records},
                 {"images_sha256", Member(candidate, "images_sha256")},
                 {"capabilities_sha256", String(shared)},
                 {"previous_manifest_sha256", Member(old, "manifest")}});
}

// Link only a fully synced anonymous file, with no overwrite or partial
// pathname. The result is private even when the caller's umask is permissive.
void Publish(const Path& target, const std::string& data) {
  Check(target.is_absolute() && target.has_filename() &&
            target.lexically_normal() == target && target.filename() != ".." &&
            target.filename() != ".",
        kOutput);
  const auto dir = profiles::Directory(target.parent_path());
  const auto owner = Identity(dir.Get());
  const auto name = target.filename().string();
  CheckDestination(dir.Get());
  OwnedFd fd(openat(dir.Get(), ".", O_WRONLY | O_CLOEXEC | O_TMPFILE, 0600));
  Check(fd.Get() >= 0, kOutput);
  for (size_t offset = 0; offset < data.size();) {
    auto n = write(fd.Get(), data.data() + offset, data.size() - offset);
    if (n < 0 && errno == EINTR) continue;
    Check(n > 0, kOutput);
    offset += n;
  }
  Sync(fd.Get());
  const auto source = "/proc/self/fd/" + std::to_string(fd.Get());
  CheckDestination(dir.Get());
  Check(!linkat(AT_FDCWD, source.c_str(), dir.Get(), name.c_str(),
                AT_SYMLINK_FOLLOW),
        kOutput);
  Sync(dir.Get());
  Check(
      Same(Identity(profiles::Directory(target.parent_path()).Get()), owner) &&
          File(target, Digest(data)) == data,
      kChanged);
}

std::string Prepare(const ImageKit& kit,
                    const std::array<const char*, 12>& args, bool fresh) {
  const auto& [baseline_pin, capacity_pin, lease_pin, directory, primary_images,
               fallback_images, primary_base, fallback_base, captures,
               lease_dir, executions_pin, output] = args;
  const Path review(directory);
  const auto baseline = Decode(File(review / "baseline.json", baseline_pin));
  const auto approval = Decode(File(review / "capacity.json", capacity_pin));
  const auto lease = Decode(File(review / "lease.json", lease_pin));
  const auto& packages = Member(baseline, "packages");
  const auto* model = baseline.Find("qualification_model");
  Check(fresh == (model != nullptr), "wrong capacity qualification version");
  const auto& rows = Member(approval, "rows");
  Check(rows.IsArray() && rows.array.size() == 4 &&
            Text(approval, "requested") == "both" &&
            !Flag(approval, "approved_for_deployment") &&
            Integer(approval, "maximum_starts") == 4 &&
            Integer(approval, "maximum_public_requests") == 52 &&
            Integer(approval, "maximum_generations") == 14,
        kBusiness);
  const auto& a = Member(packages, "main");
  const auto& b = Member(packages, "reserve");
  const auto ingress =
      Sha(Member(Decode(kit.manifest), "files"), "bin/q4t-ingress");
  Check(Sha(a, "ingress") == ingress && Sha(b, "ingress") == ingress &&
            Sha(a, "protocol") != Sha(b, "protocol"),
        kChanged);
  const auto check_pair = [&] {
    return VerifyImagePair(kit, Sha(a, "images_sha256"), primary_images,
                           Sha(b, "images_sha256"), fallback_images);
  };
  const auto original = check_pair();
  const auto pair = Decode(original);
  const auto runs =
      Decode(File(Path(captures) / "executions.json", executions_pin));
  const auto env = Environment(lease, lease_dir, Executions(runs, rows));
  auto primary = Role(Member(packages, "old-main"), a, approval, env, pair,
                      primary_base, captures, 0, baseline);
  auto fallback = Role(Member(packages, "old-reserve"), b, approval, env, pair,
                       fallback_base, captures, 1, baseline);
  auto stable = [](const Json& record) {
    auto id = Member(record, "identity");
    std::erase_if(id.object, [](const auto& kv) {
      return kv.first == "binary_sha256" || kv.first == "protocol_sha256";
    });
    return id;
  };
  Check(Same(stable(primary), stable(fallback)), kChanged);
  for (auto name : kProfiles) {
    const auto& left = Member(Member(primary, "profiles"), name);
    const auto& right = Member(Member(fallback, "profiles"), name);
    Check(Same(Member(left, "capacity"), Member(right, "capacity")), kSettings);
    auto caps = Member(left, "capabilities");
    Set(caps, "protocol_source_sha256", Member(b, "protocol"));
    Check(Same(caps, Member(right, "capabilities")), kSettings);
  }
  auto evidence =
      Object({{"format", String(fresh ? "q4t-native-capacity-evidence-v2"
                                      : "q4t-native-capacity-evidence-v1")},
              {"baseline_sha256", String(baseline_pin)},
              {"capacity_sha256", String(capacity_pin)},
              {"lease_sha256", String(lease_pin)},
              {"executions_sha256", String(executions_pin)},
              {"images", pair},
              {"primary", std::move(primary)},
              {"fallback", std::move(fallback)},
              {"business_qualified", Boolean(false)},
              {"deployment_authorized", Boolean(false)}});
  if (model) {
    CheckQualificationModel(*model);
    evidence.object.emplace_back("qualification_model", *model);
  }
  const auto bytes = Canonical(evidence) + "\n";
  Check(original == check_pair(), kChanged);
  Publish(output, bytes);
  return Digest(bytes);
}
}  // namespace evidence

void PrintCapacityUsage(const ImageKit& kit) {
  std::fprintf(
      stderr,
      "%s prepare-capacity-v30|prepare-capacity BASELINE_SHA CAPACITY_SHA "
      "LEASE_SHA REVIEW_DIR "
      "PRIMARY_IMAGES FALLBACK_IMAGES PRIMARY_BASE FALLBACK_BASE "
      "BUSINESS_DIR LEASE_DIR EXECUTIONS_SHA NEW_FILE\n",
      kit.tool);
}

int RunCapacityTool(int argc, char** argv, const ImageKit& kit) {
  if (argc != 14) {
    PrintCapacityUsage(kit);
    return 2;
  }
  try {
    umask(0077);
    Check(geteuid() != 0, "run as the service owner");
    std::array<const char*, 12> args;
    std::copy_n(argv + 2, args.size(), args.begin());
    const auto hash = evidence::Prepare(
        kit, args, std::string_view(argv[1]) == "prepare-capacity-v30");
    std::printf(
        "{\"capacity_evidence_sha256\":\"%s\",\"model_actions\":false,"
        "\"business_qualified\":false,\"deployment_authorized\":false}\n",
        hash.c_str());
    return 0;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "%s rejected capacity evidence. %s\n", kit.tool,
                 error.what());
    return 1;
  }
}
}  // namespace q4t::service::native::registration
