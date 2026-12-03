// Opt-in real cgroup tests driven by
// tools/serve_startup_memory/asset_staging.py.
#include <sys/resource.h>

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string_view>

#include "q4t/runtime/system_memory.h"
#include "q4t/server/model_assets.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace std::chrono_literals;
enum class Pressure { kQueued, kMetadata, kTransfer };

long PeakRssKiB() {
  struct rusage usage {};
  return getrusage(RUSAGE_SELF, &usage) == 0 ? usage.ru_maxrss : -1;
}

bool Checkpoint(const char* stage) {
  std::printf("asset-staging %s %ld\n", stage, PeakRssKiB());
  std::fflush(stdout);
  return std::getchar() == 'G';
}

bool CheckStaging(Pressure when) {
  const char* gate = std::getenv("Q4T_ASSET_STAGING_GATE");
  if (!gate || std::string_view(gate) != "1")
    q4t::test::Skip("requires the private memory-controller driver");
  const char* asr = std::getenv("Q4T_ASR_ASSETS");
  const char* vad = std::getenv("Q4T_VAD_ASSETS");
  Q4T_CHECK(asr && vad && Checkpoint("begin"));
  const auto specs = detail::ModelAssetCatalog(detail::ModelAssetProfile::kAsr);
  size_t total = 0;
  for (const auto& spec : specs) total += spec.bytes;
  Q4T_CHECK(q4t::runtime::CanAllocateOptionalMemory(total));

  std::unique_ptr<detail::GrammarProcess> holder;
  if (when == Pressure::kQueued) {
    GrammarControl owner;
    owner.domain = IsolatedWorkerDomain::kModelAssets;
    Q4T_CHECK(
        detail::GrammarProcess::Start("--model-asset-worker", owner, &holder));
  }
  bool reached = false;
  bool lowered = false;
  const auto lower = [&](const char* stage) {
    reached = true;
    lowered = Checkpoint(stage);
  };
  int waits = 0;
  long metadata_rss = -1;
  GrammarControl control;
  control.counters = std::make_shared<GrammarWorkerCounters>();
  control.compile_deadline = std::chrono::steady_clock::now() + 20s;
  control.cancelled = [&] {
    if (holder && ++waits == 2) {
      lower("queued");
      holder.reset();
    } else if (when == Pressure::kTransfer && !reached && metadata_rss >= 0 &&
               PeakRssKiB() >= metadata_rss + (24 << 10)) {
      lower("transfer");
    }
    return reached && !lowered;
  };
  const auto metadata = [&](std::span<const std::string> files) {
    if (files.size() + 1 != specs.size())
      return q4t::Status::Fail("ASR metadata count differs");
    metadata_rss = PeakRssKiB();
    if (when == Pressure::kMetadata) lower("metadata");
    return q4t::Status{};
  };
  std::vector<uint8_t> weights{42};
  GrammarFailure failure;
  const auto result = detail::ReadVerifiedModelAssets(
      detail::ModelAssetProfile::kAsr, asr, metadata, &weights, control,
      &failure, true);
  Q4T_CHECK(reached && lowered && !result &&
            failure == GrammarFailure::kResource &&
            result.message() == "insufficient memory for model asset staging");
  Q4T_CHECK((metadata_rss >= 0) == (when != Pressure::kQueued));
  Q4T_CHECK(weights == std::vector<uint8_t>{42} &&
            !q4t::runtime::CanAllocateOptionalMemory(total));
  Q4T_CHECK(control.counters->started == 1 && control.counters->reaped == 1 &&
            control.counters->active == 0);

  // Start a different pinned reader in this same process under the low limit.
  control.cancelled = {};
  const auto no_metadata = [](std::span<const std::string> files) {
    return files.empty() ? q4t::Status{}
                         : q4t::Status::Fail("unexpected VAD metadata");
  };
  Q4T_CHECK(detail::ReadVerifiedModelAssets(detail::ModelAssetProfile::kVad,
                                            vad, no_metadata, &weights, control,
                                            &failure, true));
  const auto vad_spec =
      detail::ModelAssetCatalog(detail::ModelAssetProfile::kVad).front();
  Q4T_CHECK(failure == GrammarFailure::kNone &&
            weights.size() == vad_spec.bytes &&
            control.counters->started == 2 && control.counters->reaped == 2 &&
            control.counters->active == 0);
  return true;
}
}  // namespace

Q4T_TEST(model_assets_live_headroom_after_wait) {
  return CheckStaging(Pressure::kQueued);
}

Q4T_TEST(model_assets_live_headroom_after_metadata) {
  return CheckStaging(Pressure::kMetadata);
}

Q4T_TEST(model_assets_live_headroom_during_weight_transfer) {
  return CheckStaging(Pressure::kTransfer);
}
