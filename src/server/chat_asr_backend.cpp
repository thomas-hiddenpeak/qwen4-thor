#include "chat_server_internal.h"

#include <algorithm>
#include <new>

#include "cuda_memory_backend.h"
#include "object_protocol.h"
#include "q4t/runtime/system_memory.h"
#include "q4t/server/asr_assets.h"
#include "q4t/server/request_diagnostics.h"
#include "q4t/server/speech_weight_upload.h"

namespace q4t::server {
namespace {
using Clock = std::chrono::steady_clock;
using object_detail::Error;
constexpr auto kHostMargin = SpeechWeightUploadBudget::kHostMargin;
}  // namespace

std::string ChatServer::NativeAsrHealthJson() const {
  auto result = AsrHealthJson(asr_health_.Snapshot(), gpu_healthy_.load());
  result.pop_back();
  result += R"(,"asset_cleanup_pending":)";
  result += detail::IsolatedCleanupPending(IsolatedWorkerDomain::kModelAssets)
                ? "true}"
                : "false}";
  return result;
}

ObjectReply ChatServer::EnsureNativeAsr(bool weights,
                                        const BinaryAccess& access,
                                        RequestDiagnostics* diagnostic) {
  const auto cancelled = [&] {
    return stop_requested_.load() || Clock::now() >= access.deadline ||
           (access.cancelled && access.cancelled());
  };
  const auto interrupted = [&] {
    return Error(409, "asr_cancelled", "ASR asset load cancelled");
  };
  if (asr_model_dir_.empty())
    return Error(404, "model_not_found", "ASR model is not configured");
  // No ordinary Chat/health path takes this mutex. Asset reads never take
  // model_mu_; only the later bounded device allocation/upload does.
  auto lock = LockUnlessCancelled(asr_mu_, cancelled);
  if (!lock.owns_lock() || cancelled()) return interrupted();
  switch (asr_health_.BeginLoad(weights, Clock::now())) {
    case AsrLoadAdmission::kReady:
      return {};
    case AsrLoadAdmission::kDisabled:
      return Error(404, "model_not_found", "ASR model is not configured");
    case AsrLoadAdmission::kCooldown:
      return Error(503, "asr_retry_pending", "ASR recovery cooldown");
    case AsrLoadAdmission::kLoading:
      return Error(503, "asr_loading", "ASR load already active");
    case AsrLoadAdmission::kDevice:
      return Error(503, "gpu_unhealthy", "Shared GPU is unavailable");
    case AsrLoadAdmission::kStart:
      break;
  }
  ScopeExit loading([&] { asr_health_.CancelLoad(); });
  const auto fail = [&](AsrFailure kind, const char* message) {
    asr_health_.LoadFailed(kind, Clock::now());
    return Error(503, AsrFailureCode(kind), message);
  };
  try {
    const uint64_t estimate =
        kHostMargin + (weights ? 2 * kNativeAsrFileBytes : 0);
    if (!runtime::CanAllocateOptionalMemory(estimate))
      return fail(AsrFailure::kResource,
                  "ASR host memory admission unavailable");
    AsrHostAssets assets;
    GrammarFailure cause;
    GrammarControl control;
    control.cancelled = cancelled;
    control.compile_deadline = std::min(
        access.deadline,
        Clock::now() + std::chrono::milliseconds(kModelAssetTimeoutMs));
    const auto loaded =
        LoadAsrAssets(asr_model_dir_, &assets, control, &cause, weights);
    if (!loaded) {
      if (cancelled() || cause == GrammarFailure::kCancelled)
        return interrupted();
      if (cause == GrammarFailure::kResource)
        return fail(AsrFailure::kResource, "ASR asset resources unavailable");
      if (cause == GrammarFailure::kTimeout)
        return fail(AsrFailure::kTimeout, "ASR asset load timed out");
      if (cause == GrammarFailure::kDependency)
        return fail(AsrFailure::kAssets,
                    "ASR assets are absent or fail identity checks");
      return fail(AsrFailure::kWorker, "ASR asset worker unavailable");
    }
    if (cancelled()) return interrupted();
    if (weights) {
      auto gpu = LockUnlessCancelled(model_mu_, cancelled);
      if (!gpu.owns_lock() || cancelled()) return interrupted();
      const auto shared = ObserveHealth();
      if (!shared.gpu_healthy)
        return fail(AsrFailure::kDevice, "Shared GPU is unavailable");
      if (!shared.Healthy())
        return Error(503, shared.ErrorCode(), "Primary backend is unavailable");
      if (!runtime::CanAllocateOptionalMemory(assets.WeightBytes().size() +
                                                   kHostMargin))
        return fail(AsrFailure::kResource,
                    "ASR device memory admission unavailable");
      std::unique_ptr<RequestDiagnostics::ExecutionScope> execution;
      if (diagnostic)
        execution = std::make_unique<RequestDiagnostics::ExecutionScope>(
            *diagnostic, ProgressStage::kCache);
      uint8_t* pending = nullptr;
      ScopeExit cleanup([&] {
        const auto freed =
            detail::ReleaseCudaMemory(pending, "native_asr.weights_cleanup");
        RecordDeviceMemoryFailure(freed, "native_asr.weights_cleanup");
        if (!freed.ok()) {
          asr_health_.ComputeFailed(AsrFailure::kDevice, Clock::now());
          AbortBackendExecution();
        }
      });
      const auto memory = detail::AllocateCudaMemory(
          pending, assets.WeightBytes().size(), "native_asr.weights", nullptr,
          detail::CudaStorage::kReadOnlySpeechWeights);
      RecordDeviceMemoryFailure(memory, "native_asr.weights");
      if (!memory.ok()) {
        if (memory.state == DeviceMemoryState::kFailure)
          AbortBackendExecution();
        return fail(
            memory.exhausted() ? AsrFailure::kResource : AsrFailure::kDevice,
            "ASR weight allocation unavailable");
      }
      SpeechWeightUploadBudget budget;
      const auto source = assets.WeightBytes();
      for (size_t offset = 0; offset < source.size();) {
        if (cancelled()) return interrupted();
        const auto bytes = std::min(SpeechWeightUploadBudget::kChunkBytes,
                                    source.size() - offset);
        if (!budget.Admit(bytes))
          return fail(AsrFailure::kResource,
                      "ASR weight upload headroom unavailable");
        const auto copied = cudaMemcpyAsync(pending + offset,
                                            source.data() + offset, bytes,
                                            cudaMemcpyHostToDevice, nullptr);
        const auto drained = cudaStreamSynchronize(nullptr);
        if (copied != cudaSuccess || drained != cudaSuccess) {
          AbortBackendExecution();
          return fail(AsrFailure::kDevice, "ASR weight upload failed");
        }
        offset += bytes;
      }
      audio::AsrDeviceWeights bound;
      if (!audio::BindAsrDeviceWeights(pending, assets.WeightBytes().size(),
                                       assets.layout, &bound))
        return fail(AsrFailure::kAssets, "ASR weight binding failed");
      if (execution) execution->Completed();
      if (cancelled()) return interrupted();
      d_asr_weights_ = pending;
      pending = nullptr;
      asr_weights_ = bound;
    }
    if (!asr_tok_) asr_tok_ = std::move(assets.tokenizer);
    asr_health_.Loaded(weights, weights ? assets.WeightBytes().size() : 0);
    return {};
  } catch (const std::bad_alloc&) {
    return fail(AsrFailure::kResource, "ASR host allocation exhausted");
  }
}
}  // namespace q4t::server
