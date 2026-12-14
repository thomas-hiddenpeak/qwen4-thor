// This standalone CPU target supplies CUDA entry points only to its own process.
#include "cuda_memory_backend.h"
#include "q4t/server/speech_weight_upload.h"
#include "q4t/test.h"

namespace {
using q4t::server::detail::AllocateCudaMemory;
using q4t::server::detail::CudaStorage;
struct Calls {
  int integrated = 1, concurrent = 1, device_queries = 0, attributes = 0;
  int ordinary = 0, managed = 0;
  size_t bytes = 0;
  cudaError_t device_status = cudaSuccess, managed_status = cudaSuccess;
  cudaDeviceAttr bad_attribute = cudaDevAttrMax;
  q4t::runtime::CudaQuotaRejection rejection =
      q4t::runtime::CudaQuotaRejection::kNone;
} calls;
int buffer;
int observations = 0;
uint64_t available = 0;
}  // namespace

namespace q4t::runtime {
namespace {
CudaQuotaRejection last = CudaQuotaRejection::kNone;
}
bool CanAllocateOptionalMemory(uint64_t bytes) {
  ++observations;
  return available >= bytes;
}
CudaQuotaRejection LastCudaQuotaRejection() noexcept { return last; }
void ClearCudaQuotaRejection() noexcept { last = CudaQuotaRejection::kNone; }
}  // namespace q4t::runtime

extern "C" cudaError_t CUDARTAPI cudaGetDevice(int* device) {
  ++calls.device_queries;
  *device = 3;
  return calls.device_status;
}
extern "C" cudaError_t CUDARTAPI cudaDeviceGetAttribute(
    int* value, cudaDeviceAttr attribute, int device) {
  ++calls.attributes;
  if (device != 3 || attribute == calls.bad_attribute)
    return cudaErrorInvalidDevice;
  if (attribute == cudaDevAttrIntegrated)
    *value = calls.integrated;
  else if (attribute == cudaDevAttrConcurrentManagedAccess)
    *value = calls.concurrent;
  else
    return cudaErrorInvalidValue;
  return cudaSuccess;
}
extern "C" cudaError_t CUDARTAPI cudaMalloc(void** pointer, size_t bytes) {
  ++calls.ordinary;
  calls.bytes = bytes;
  *pointer = &buffer;
  return cudaSuccess;
}
extern "C" cudaError_t CUDARTAPI cudaMallocManaged(void** pointer,
                                                   size_t bytes,
                                                   unsigned flags) {
  ++calls.managed;
  calls.bytes = bytes;
  if (flags != cudaMemAttachGlobal) return cudaErrorInvalidValue;
  q4t::runtime::last = calls.rejection;
  if (calls.managed_status == cudaSuccess) *pointer = &buffer;
  return calls.managed_status;
}
extern "C" cudaError_t CUDARTAPI cudaPeekAtLastError() { return cudaSuccess; }
extern "C" cudaError_t CUDARTAPI cudaGetLastError() { return cudaSuccess; }

Q4T_TEST(speech_weight_storage_selects_only_capable_integrated_devices) {
  for (int integrated : {0, 1}) {
    for (int concurrent : {0, 1}) {
      calls = {};
      calls.integrated = integrated;
      calls.concurrent = concurrent;
      uint8_t* p = nullptr;
      const auto result = AllocateCudaMemory(
          p, 1234, "native_tts.weights", nullptr,
          CudaStorage::kReadOnlySpeechWeights);
      Q4T_CHECK(result.ok() && static_cast<void*>(p) == &buffer);
      Q4T_CHECK(calls.bytes == 1234 && calls.device_queries == 1);
      Q4T_CHECK(calls.attributes == 1 + integrated);
      Q4T_CHECK(calls.managed == (integrated && concurrent));
      Q4T_CHECK(calls.ordinary + calls.managed == 1);
    }
  }
  calls = {};
  uint8_t* p = nullptr;
  Q4T_CHECK(AllocateCudaMemory(p, 5678, "scheduler").ok());
  Q4T_CHECK(!calls.device_queries && !calls.attributes && !calls.managed);
  Q4T_CHECK(calls.ordinary == 1 && calls.bytes == 5678);
  return true;
}

Q4T_TEST(speech_weight_storage_propagates_driver_and_allocation_errors) {
  for (int failure = 0; failure < 5; ++failure) {
    calls = {};
    if (failure == 0) calls.device_status = cudaErrorInvalidDevice;
    if (failure == 1) calls.bad_attribute = cudaDevAttrIntegrated;
    if (failure == 2) calls.bad_attribute = cudaDevAttrConcurrentManagedAccess;
    if (failure == 3) calls.managed_status = cudaErrorMemoryAllocation;
    if (failure == 4) calls.managed_status = cudaErrorIllegalAddress;
    uint8_t* p = nullptr;
    const auto result = AllocateCudaMemory(
        p, 4096, "native_asr.weights", nullptr,
        CudaStorage::kReadOnlySpeechWeights);
    Q4T_CHECK(!result.ok() && !p && !calls.ordinary);
    Q4T_CHECK(result.exhausted() == (failure == 3));
    Q4T_CHECK(calls.managed == (failure >= 3));
  }
  return true;
}

Q4T_TEST(speech_weight_storage_preserves_quota_error_and_clears_stale_state) {
  calls = {};
  calls.rejection = q4t::runtime::CudaQuotaRejection::kBytes;
  calls.managed_status = cudaErrorMemoryAllocation;
  uint8_t* p = nullptr;
  auto result = AllocateCudaMemory(p, 4096, "native_tts.weights", nullptr,
                                   CudaStorage::kReadOnlySpeechWeights);
  Q4T_CHECK(result.exhausted() && result.quota_exhausted && !p);
  calls.device_status = cudaErrorMemoryAllocation;
  result = AllocateCudaMemory(p, 4096, "native_asr.weights", nullptr,
                              CudaStorage::kReadOnlySpeechWeights);
  Q4T_CHECK(result.exhausted() && !result.quota_exhausted && !p);
  Q4T_CHECK(calls.managed == 1 && calls.ordinary == 0);
  return true;
}

Q4T_TEST(speech_weight_upload_rechecks_after_a_window_of_destination_bytes) {
  using q4t::server::SpeechWeightUploadBudget;
  constexpr auto chunk = SpeechWeightUploadBudget::kChunkBytes;
  SpeechWeightUploadBudget budget;
  observations = 0;
  available = SpeechWeightUploadBudget::kHostMargin;
  Q4T_CHECK(budget.Admit(0) && observations == 0);
  Q4T_CHECK(budget.Admit(chunk / 4) && observations == 1);
  available = 0;
  Q4T_CHECK(budget.Admit(3 * chunk / 4) && observations == 1);
  Q4T_CHECK(!budget.Admit(1) && observations == 2 && budget.declined());
  available = SpeechWeightUploadBudget::kHostMargin;
  Q4T_CHECK(!budget.Admit(1) && observations == 2);
  SpeechWeightUploadBudget retry;
  Q4T_CHECK(retry.Admit(chunk) && !retry.declined() && observations == 3);
  return true;
}

Q4T_TEST(speech_weight_upload_checks_before_copying_across_a_window) {
  using q4t::server::SpeechWeightUploadBudget;
  constexpr auto chunk = SpeechWeightUploadBudget::kChunkBytes;
  SpeechWeightUploadBudget budget;
  observations = 0;
  available = SpeechWeightUploadBudget::kHostMargin;
  Q4T_CHECK(budget.Admit(chunk - 1));
  --available;
  Q4T_CHECK(!budget.Admit(2) && observations == 2 && budget.declined());
  SpeechWeightUploadBudget oversized;
  Q4T_CHECK(!oversized.Admit(chunk + 1) && oversized.declined());
  Q4T_CHECK(observations == 2);
  return true;
}

Q4T_TEST(speech_upload_preserves_other_claims_without_recharging_its_own) {
  using namespace q4t::server;
  constexpr auto chunk = SpeechWeightUploadBudget::kChunkBytes;
  constexpr auto margin = SpeechWeightUploadBudget::kHostMargin;
  OptionalMemoryBudget shared(q4t::runtime::CanAllocateOptionalMemory);
  OptionalMemoryLease loading(shared), other(shared);
  available = margin + 4 * chunk;
  Q4T_CHECK(loading.Acquire(3 * chunk) && other.Acquire(chunk));
  SpeechWeightUploadBudget upload(loading);
  available = margin + chunk;
  Q4T_CHECK(upload.Admit(chunk));
  --available;
  Q4T_CHECK(!upload.Admit(1) && upload.declined());
  Q4T_CHECK(shared.Used() == 4 * chunk);
  return true;
}
