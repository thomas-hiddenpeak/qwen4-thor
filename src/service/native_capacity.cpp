// Native equivalent of the managed v1/v2 capacity file. Only validated
// scalar values cross the launch barrier. The source file is read once.
#include "native_state.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <array>
#include <limits>
#include <stdexcept>
#include <string_view>

namespace q4t::service::native {
namespace {
struct Limit {
  const char* key;
  const char* flag;
  uint64_t low, high, fallback;
  const char* effective = nullptr;
};
constexpr auto kIntMax = std::numeric_limits<int>::max();
constexpr Limit kLimits[] = {
    {"max_seq", "--max-seq", 1, 8192, 1, "max_sequences"},
    {"max_len", "--max-len", 1, kIntMax, 8192, "max_context_tokens"},
    {"max_prefill", "--max-prefill", 1, 8192, 2048, "prefill_chunk_tokens"},
    {"max_tokens", "--max-tokens", 1, kIntMax, 256, "default_output_tokens"},
    {"mtp_k", "--mtp-k", 1, 16, 3},
    {"max_inflight_requests", "--max-inflight-requests", 1, 4096, 8,
     "max_inflight_requests"},
    {"max_queued_requests", "--max-queued-requests", 0, 4096, 2,
     "max_queued_requests"},
    {"min_available_memory_mib", "--min-available-memory-mib", 0, 1048576,
     2048},
    {"memory_recovery_margin_mib", "--memory-recovery-margin-mib", 1, 1048576,
     512},
    {"startup_memory_headroom_mib", "--startup-memory-headroom-mib", 0, 1048576,
     2048},
    {"request_deadline_ms", "--request-deadline-ms", 1000, 10800000, 1200000,
     "request_deadline_ms"},
    {"cuda_async_pool_limit_mib", "--cuda-async-pool-limit-mib", 0, 1048576, 0},
};

const Json& Field(const Json& obj, const char* field) {
  auto* member = obj.Find(field);
  Check(member != nullptr, "missing capacity field");
  return *member;
}
bool Flag(const Json& obj, const char* field) {
  auto& member = Field(obj, field);
  Check(member.IsBool(), "invalid capacity boolean");
  return member.boolean;
}
uint64_t Effective(const Json& obj, const char* field) {
  return Integer(Field(obj, field), "effective");
}
}  // namespace

Json NormalizeCapacity(const Json& input) {
  Check(input.IsObject(), "expected capacity object");
  auto version = Integer(input, "version");
  Check(version == 1 || version == 2, "unknown capacity version");
  auto config = w::Object({{"version", w::Unsigned(version)}});
  size_t consumed = 1;
  for (const auto& limit : kLimits) {
    bool supplied = input.Has(limit.key);
    consumed += supplied;
    uint64_t value = supplied ? Integer(input, limit.key) : limit.fallback;
    if (value < limit.low || value > limit.high)
      throw std::runtime_error(std::string("invalid capacity field ") +
                               limit.key);
    config.object.emplace_back(limit.key, w::Unsigned(value));
  }
  auto flag = [&](const char* key, bool fallback) {
    const bool supplied = input.Has(key);
    consumed += supplied;
    config.object.emplace_back(
        key, w::Boolean(supplied ? Flag(input, key) : fallback));
  };
  flag("mtp_enabled", true);
  if (version == 2) flag("allow_media", false);
  flag("require_cuda_mps", false);
  Check(!input.Has("owned_cuda_mps_limit_mib") &&
            !input.Has("owned_cuda_mps_next_client_limit_mib"),
        "private MPS ownership requires the registered manager");
  constexpr auto quota = "cuda_allocation_limit_mib";
  const auto* value = input.Find(quota);
  consumed += value != nullptr;
  Check(!value || (value->IsString() && value->str == "auto") ||
            Integer(input, quota) <= 1048576,
        "invalid CUDA allocation limit");
  config.object.emplace_back(quota, value ? *value : w::String("auto"));
  Check(input.object.size() == consumed, "unknown capacity field");
  Check(Integer(config, "max_seq") <= Integer(config, "max_prefill"),
        "max_seq exceeds max_prefill");
  Check(Integer(config, "max_queued_requests") <=
            Integer(config, "max_inflight_requests"),
        "queue exceeds inflight capacity");
  Check(!config.GetBool("allow_media") || Integer(config, "max_seq") == 1,
        "managed media needs one slot");
  return config;
}

Json ReadNativeProfile(const std::string& path) {
  OwnedFd fd(
      open(path.c_str(), O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC));
  struct stat info {};
  std::array<char, 16385> bytes;
  Check(fd.Get() >= 0 && fstat(fd.Get(), &info) == 0 && S_ISREG(info.st_mode) &&
            info.st_size > 0 && size_t(info.st_size) < bytes.size(),
        "expected regular profile file up to 16 KiB");
  auto size = read(fd.Get(), bytes.data(), bytes.size());
  Json input;
  Check(size == info.st_size &&
            w::Parse(std::string(bytes.data(), size), &input).ok(),
        "invalid profile JSON");
  return input;
}

Json ReadCapacity(const std::string& path) {
  return NormalizeCapacity(ReadNativeProfile(path));
}

std::vector<std::string> ModelArguments(const Settings& s,
                                        const ManagedV28* legacy) {
  std::vector<std::string> args{
      s.engine, "serve",     "--model-dir", s.model,
      "--host", "127.0.0.1", "--port",      std::to_string(s.port)};
  if (s.operations)
    args.insert(args.end(),
                {"--operations-port", std::to_string(s.operations)});
  if (!s.policy_path.empty()) {
    args.insert(args.end(), {"--client-policy-file", s.policy_path});
    if (!legacy)
      args.insert(args.end(), {"--client-policy-sha256", s.policy_sha256});
  }
  AppendApplication(s.application, &args);
  AppendModels(s.models, &args, !legacy || legacy->names);
  const auto& c = s.capacity;
  if (c.IsNull()) {
    args.insert(args.end(), {"--max-seq", "1", "--max-len", "8192",
                             "--max-prefill", "2048"});
    return args;
  }
  for (const auto& limit : kLimits) {
    if (legacy && !legacy->pool &&
        std::string_view(limit.key) == "cuda_async_pool_limit_mib")
      continue;
    args.emplace_back(limit.flag);
    args.push_back(std::to_string(Integer(c, limit.key)));
  }
  if (!legacy || legacy->allocation) {
    args.emplace_back("--cuda-allocation-limit-mib");
    args.push_back(Field(c, "cuda_allocation_limit_mib").str);
  }
  args.emplace_back(Flag(c, "mtp_enabled") ? "--mtp" : "--no-mtp");
  if (c.GetBool("allow_media")) args.emplace_back("--allow-media");
  if (Flag(c, "require_cuda_mps")) args.emplace_back("--require-cuda-mps");
  return args;
}

bool MatchesCapacity(const Json& c, const Json& observed) {
  try {
    for (const auto& limit : kLimits)
      if (limit.effective &&
          Integer(c, limit.key) != Effective(observed, limit.effective))
        return false;
    const auto& slots = Field(observed, "slots");
    const auto& capacities = Field(slots, "capacities");
    if (Text(slots, "policy") != "uniform_context_clip" ||
        !capacities.IsArray() ||
        capacities.array.size() != Integer(c, "max_seq"))
      return false;
    for (const auto& size : capacities.array)
      if (!size.IsNumber() || size.str != Field(c, "max_len").str) return false;
    const auto& runtime = Field(observed, "runtime");
    const auto& k = Field(runtime, "mtp_k");
    const bool mtp = Flag(c, "mtp_enabled");
    if (Flag(runtime, "mtp_enabled") != mtp ||
        (mtp ? Integer(runtime, "mtp_k") != Integer(c, "mtp_k")
             : !k.IsNull()) ||
        Flag(runtime, "media_enabled") != c.GetBool("allow_media") ||
        !Flag(runtime, "memory_budget_enabled") ||
        !Flag(runtime, "structured_backend"))
      return false;
    const auto& memory = Field(observed, "memory_admission");
    uint64_t floor = Integer(c, "min_available_memory_mib");
    uint64_t margin = floor ? Integer(c, "memory_recovery_margin_mib") : 0;
    const auto& startup = Field(observed, "startup_memory");
    uint64_t headroom = Integer(c, "startup_memory_headroom_mib");
    if (Flag(memory, "enabled") != (floor != 0) ||
        Effective(memory, "min_available_mib") != floor ||
        Effective(memory, "recovery_margin_mib") != margin ||
        Integer(memory, "recovery_threshold_mib") != floor + margin ||
        Flag(startup, "enabled") != (headroom != 0) ||
        Effective(startup, "headroom_mib") != headroom)
      return false;
    const auto& quota = Field(observed, "cuda_allocation_quota");
    const auto& limit = Field(c, "cuda_allocation_limit_mib");
    const auto& pool = Field(observed, "cuda_async_pool");
    constexpr uint64_t mib = 1024 * 1024;
    const uint64_t bytes = Integer(quota, "effective_limit_bytes");
    if (Encode(Field(quota, "requested_mib")) != Encode(limit) ||
        (limit.IsString()
             ? bytes == 0
             : bytes != Integer(c, "cuda_allocation_limit_mib") * mib) ||
        Flag(quota, "enabled") != (bytes != 0) ||
        Integer(pool, "requested_mib") !=
            Integer(c, "cuda_async_pool_limit_mib") ||
        Integer(pool, "effective_limit_bytes") !=
            Integer(c, "cuda_async_pool_limit_mib") * mib)
      return false;
    return !observed.Has("owned_cuda_mps_limit_mib") &&
           !observed.Has("owned_cuda_mps_next_client_limit_mib") &&
           Flag(c, "require_cuda_mps") == (observed.Has("require_cuda_mps") &&
                                           Flag(observed, "require_cuda_mps"));
  } catch (const std::runtime_error&) {
    return false;
  }
}
}  // namespace q4t::service::native
