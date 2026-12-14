// Shared, fixed-catalog optional-model I/O. Never initialize CUDA here.
#pragma once

#include <functional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "q4t/server/grammar_process.h"

namespace q4t::server {
inline constexpr int kModelAssetTimeoutMs = 60000;
int MaybeRunModelAssetWorker(int argc, char** argv);

class OptionalMemoryLease;

// Only the synchronous parent consults the borrowed claim. The worker and
// deferred reaper receive the usual process controls, never a lease pointer.
struct ModelAssetControl : GrammarControl {
  ModelAssetControl() = default;
  ModelAssetControl(GrammarControl control)
      : GrammarControl(std::move(control)) {}
  explicit ModelAssetControl(OptionalMemoryLease& loading) : memory(&loading) {}
  const OptionalMemoryLease* memory = nullptr;
};

namespace detail {
enum class ModelAssetProfile : uint64_t {
  kEmbedding = 1,
  kAsr = 2,
  kAligner = 3,
  kVad = 4,
  kSpeaker = 5,
  kSeparator = 6,
  kTtsCustomVoice17B = 7,
  kTtsCodec = 8,
  kTtsBase17B = 9,
  kTtsVoiceDesign17B = 10
};
struct ModelAssetSpec {
  const char* name;
  size_t bytes;
  const char* sha256;
};

// Metadata in trained order followed by model.safetensors. Unknown profiles
// have no catalog. No caller-supplied names, sizes, digests or remote URLs.
std::span<const ModelAssetSpec> ModelAssetCatalog(ModelAssetProfile profile);
bool ValidModelAssetDirectory(std::string_view directory);

using ModelMetadataValidator =
    std::function<Status(std::span<const std::string>)>;

// Single shared optional-model I/O slot, independent of ordinary generation.
// Metadata is verified before invoking validate and allocating weight bytes.
// Failure preserves *weights. Caller publishes parsed metadata only on success.
// max_staging_bytes covers raw metadata + weights, not all live RAM; server
// admission also counts parsed objects/device memory. Weight payload reads
// require per-file verified O_DIRECT; metadata still uses bounded file pages.
// The reader checks live headroom after admission and before growing the host
// destination. Other processes can change the available memory between checks.
Status ReadVerifiedModelAssets(
    ModelAssetProfile profile, const std::string& directory,
    const ModelMetadataValidator& validate, std::vector<uint8_t>* weights,
    ModelAssetControl control, GrammarFailure* failure, bool include_weights,
    size_t max_staging_bytes = 2ULL * 1024 * 1024 * 1024);

// Check cancellation/deadline before publication or another bounded CPU stage.
Status CheckModelAssetControl(const GrammarControl& control,
                              GrammarFailure* failure);
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
void SetModelAssetWorkerForTesting(std::string entry);
#endif
}  // namespace detail
}  // namespace q4t::server
