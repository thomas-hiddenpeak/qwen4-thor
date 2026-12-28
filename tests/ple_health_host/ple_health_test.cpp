// Real file/kernel I/O, CPU-only doubles for embedding allocation/upload.
#include "q4t/ple/page_reader.h"
#include "q4t/ple/ple_embedding.h"
#include "q4t/ple/fp8_convert.h"
#include "q4t/server/service_health.h"
#include "q4t/server/progress_context.h"
#include "q4t/test.h"
#include "../../src/ple/linux_read_ring.h"

#include <fcntl.h>
#include <unistd.h>

#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <memory>
#include <string>
#include <vector>

namespace {
using q4t::ple::PleEmbedding;
using q4t::ple::PlePageReader;
using q4t::runtime::ModelFault;
using q4t::server::ServiceHealth;
constexpr size_t kFileBytes = 64 * 1024;
constexpr size_t kRowBytes = 160;
int uploads = 0;
bool fail_event = false;

struct File {
  std::string path;
  int fd = -1;
  File() {
    std::filesystem::create_directories(Q4T_PLE_HEALTH_FIXTURES);
    path = std::string(Q4T_PLE_HEALTH_FIXTURES) + "/ple-XXXXXX";
    fd = mkstemp(path.data());
  }
  ~File() {
    if (fd >= 0) close(fd);
    unlink(path.c_str());
  }
  bool Fill() {
    std::vector<uint8_t> data(kFileBytes);
    for (size_t i = 0; i < data.size(); ++i) data[i] = (i * 7 + 13) & 255;
    return fd >= 0 && ftruncate(fd, kFileBytes) == 0 &&
           pwrite(fd, data.data(), data.size(), 0) ==
               static_cast<ssize_t>(data.size());
  }
};

struct ShortReads {
  explicit ShortReads(const char* count) {
    setenv("Q4T_PLE_FAULT_INJECT", count, 1);
  }
  ~ShortReads() { unsetenv("Q4T_PLE_FAULT_INJECT"); }
};

std::unique_ptr<PlePageReader> Reader(const File& file) {
  PlePageReader* reader = nullptr;
  const auto status = PlePageReader::Create(file.path, kRowBytes, 0, 0,
                                            kFileBytes / kRowBytes, &reader);
  if (!status.ok()) std::fprintf(stderr, "%s\n", status.message().c_str());
  return std::unique_ptr<PlePageReader>(reader);
}

std::unique_ptr<PleEmbedding> Embedding(const File& file) {
  PleEmbedding::Config config;
  config.sidecar_path = file.path;
  config.total_rows = kFileBytes / kRowBytes;
  config.capacity_tokens = 1;
  PleEmbedding* embedding = nullptr;
  const auto status = PleEmbedding::Create(config, &embedding);
  if (!status.ok()) std::fprintf(stderr, "%s\n", status.message().c_str());
  return std::unique_ptr<PleEmbedding>(embedding);
}
}  // namespace

// These definitions satisfy every CUDA reference in the linked production
// embedding; adding an unmodelled CUDA dependency causes a link failure.
extern "C" cudaError_t cudaMalloc(void** out, size_t bytes) {
  *out = std::malloc(bytes);
  return *out ? cudaSuccess : cudaErrorMemoryAllocation;
}
extern "C" cudaError_t cudaHostAlloc(void** out, size_t bytes, unsigned) {
  return cudaMalloc(out, bytes);
}
extern "C" cudaError_t cudaFree(void* pointer) {
  std::free(pointer);
  return cudaSuccess;
}
extern "C" cudaError_t cudaFreeHost(void* pointer) { return cudaFree(pointer); }
extern "C" cudaError_t cudaEventCreateWithFlags(cudaEvent_t* out, unsigned) {
  *out = reinterpret_cast<cudaEvent_t>(std::malloc(1));
  return *out ? cudaSuccess : cudaErrorMemoryAllocation;
}
extern "C" cudaError_t cudaEventDestroy(cudaEvent_t event) {
  std::free(event);
  return cudaSuccess;
}
extern "C" cudaError_t cudaEventSynchronize(cudaEvent_t) {
  return fail_event ? cudaErrorUnknown : cudaSuccess;
}
extern "C" cudaError_t cudaStreamSynchronize(cudaStream_t) {
  return cudaSuccess;
}
extern "C" cudaError_t cudaEventRecord(cudaEvent_t, cudaStream_t) {
  return cudaSuccess;
}
extern "C" cudaError_t cudaMemcpyAsync(void* out, const void* in, size_t bytes,
                                       cudaMemcpyKind, cudaStream_t) {
  ++uploads;
  std::memcpy(out, in, bytes);
  return cudaSuccess;
}
namespace q4t::ple {
cudaError_t ConvertFp8ToBf16Async(const uint8_t*, uint16_t*, size_t,
                                  cudaStream_t) {
  return cudaSuccess;  // No numerical/GPU acceptance is claimed here.
}
}  // namespace q4t::ple

Q4T_TEST(ple_health_eof_is_sticky_after_file_repair) {
  File file;
  Q4T_CHECK(file.Fill());
  auto reader = Reader(file);
  Q4T_CHECK(reader);
  Q4T_CHECK(ftruncate(file.fd, 0) == 0);
  const int64_t row = 0;
  std::vector<uint8_t> out(kRowBytes, 123);
  auto result = reader->Gather(&row, 1, out.data(), nullptr);
  Q4T_CHECK(!result.ok() && reader->HealthFault() == ModelFault::kPleRead);
  Q4T_CHECK(file.Fill());
  std::fill(out.begin(), out.end(), 123);
  result = reader->Gather(&row, 1, out.data(), nullptr);
  Q4T_CHECK(!result.ok());
  Q4T_CHECK(result.message().find("unusable after I/O failure") !=
            std::string::npos);
  Q4T_CHECK(out.front() == 123 && out.back() == 123);
  return true;
}

Q4T_TEST(ple_health_recovered_short_read_does_not_poison_model) {
  File file;
  Q4T_CHECK(file.Fill());
  auto reader = Reader(file);
  Q4T_CHECK(reader);
  const int64_t row = 0;
  std::vector<uint8_t> out(kRowBytes);
  {
    ShortReads fault("3");
    Q4T_CHECK(reader->Gather(&row, 1, out.data(), nullptr).ok());
  }
  for (size_t i = 0; i < out.size(); ++i)
    Q4T_CHECK(out[i] == ((i * 7 + 13) & 255));
  Q4T_CHECK(reader->HealthFault() == ModelFault::kNone);
  Q4T_CHECK(reader->Gather(&row, 1, out.data(), nullptr).ok());
  return true;
}

Q4T_TEST(ple_health_retry_exhaustion_is_permanent) {
  File file;
  Q4T_CHECK(file.Fill());
  auto reader = Reader(file);
  Q4T_CHECK(reader);
  const int64_t row = 0;
  std::vector<uint8_t> out(kRowBytes);
  {
    ShortReads fault("999");
    Q4T_CHECK(!reader->Gather(&row, 1, out.data(), nullptr).ok());
  }
  Q4T_CHECK(reader->HealthFault() == ModelFault::kPleRead);
  Q4T_CHECK(!reader->Gather(&row, 1, out.data(), nullptr).ok());
  return true;
}

Q4T_TEST(ple_health_request_size_error_and_padding_are_not_permanent) {
  File file;
  Q4T_CHECK(file.Fill());
  auto reader = Reader(file);
  Q4T_CHECK(reader);
  const int64_t row = -1;
  std::vector<uint8_t> out(kRowBytes, 123);
  Q4T_CHECK(!reader
                 ->Gather(&row, size_t{UINT32_MAX} / kRowBytes + 1, out.data(),
                          nullptr)
                 .ok());
  Q4T_CHECK(reader->HealthFault() == ModelFault::kNone);
  Q4T_CHECK(reader->Gather(&row, 1, out.data(), nullptr).ok());
  for (auto value : out) Q4T_CHECK(value == 0);
  Q4T_CHECK(reader->HealthFault() == ModelFault::kNone);
  return true;
}

Q4T_TEST(ple_health_incomplete_backing_table_is_permanent) {
  File file;
  Q4T_CHECK(file.Fill());
  Q4T_CHECK(ftruncate(file.fd, 1) == 0);
  auto reader = Reader(file);
  Q4T_CHECK(reader);
  const int64_t row = 0;
  std::vector<uint8_t> out(kRowBytes);
  Q4T_CHECK(!reader->Gather(&row, 1, out.data(), nullptr).ok());
  Q4T_CHECK(reader->HealthFault() == ModelFault::kPleRead);
  return true;
}

Q4T_TEST(ple_health_embedding_propagates_reader_failure_before_upload) {
  File file;
  Q4T_CHECK(file.Fill());
  auto embedding = Embedding(file);
  Q4T_CHECK(embedding);
  Q4T_CHECK(ftruncate(file.fd, 0) == 0);
  const int64_t row = 0;
  std::vector<uint16_t> out(kRowBytes);
  const int before = uploads;
  Q4T_CHECK(!embedding->GatherRows(&row, 1, out.data(), nullptr).ok());
  Q4T_CHECK(embedding->HealthFault() == ModelFault::kPleRead);
  Q4T_CHECK(uploads == before);
  ServiceHealth health;
  health.model_ready = true;
  health.model_fault = embedding->HealthFault();
  Q4T_CHECK(!health.Ready() && health.live && health.gpu_healthy);
  Q4T_CHECK(health.ReadinessJson() ==
            "{\"status\":\"unhealthy\",\"live\":true,\"ready\":false}");
  return true;
}

Q4T_TEST(ple_health_upload_completion_failure_remains_unusable) {
  File file;
  Q4T_CHECK(file.Fill());
  auto embedding = Embedding(file);
  Q4T_CHECK(embedding);
  const int64_t row = 0;
  std::vector<uint16_t> out(kRowBytes);
  Q4T_CHECK(embedding->GatherRows(&row, 1, out.data(), nullptr).ok());
  fail_event = true;
  const auto failed = embedding->GatherRows(&row, 1, out.data(), nullptr);
  fail_event = false;
  Q4T_CHECK(!failed.ok());
  Q4T_CHECK(embedding->HealthFault() == ModelFault::kPleUpload);
  const int before = uploads;
  Q4T_CHECK(!embedding->GatherRows(&row, 1, out.data(), nullptr).ok());
  Q4T_CHECK(uploads == before);
  return true;
}

Q4T_TEST(ple_progress_reaped_wave_counts_but_failure_does_not) {
  using namespace q4t::server;
  File file;
  Q4T_CHECK(file.Fill());
  auto reader = Reader(file);
  Q4T_CHECK(reader);
  RequestProgress progress;
  auto lease = progress.Acquire(ProgressNowNs() + 1000000000);
  lease.Handle().Stage(ProgressStage::kPrefill);
  ProgressContext context(lease.Handle());
  ProgressExecution execution(ProgressWork::kPrefill);
  const int64_t row = 0;
  std::vector<uint8_t> out(kRowBytes);
  {
    ShortReads short_reads("3");
    Q4T_CHECK(reader->Gather(&row, 1, out.data(), nullptr).ok());
  }
  auto value = progress.Read();
  Q4T_CHECK(value.complete && value.rows[0].completed == 1 &&
            value.rows[0].stage == ProgressStage::kPrefill &&
            value.rows[0].work_id == 1);
  Q4T_CHECK(ftruncate(file.fd, 0) == 0);
  Q4T_CHECK(!reader->Gather(&row, 1, out.data(), nullptr).ok());
  value = progress.Read();
  Q4T_CHECK(value.complete && value.rows[0].completed == 1 &&
            value.rows[0].stage == ProgressStage::kPrefill);
  return true;
}

Q4T_TEST(ple_progress_prior_request_upload_does_not_count_for_new_owner) {
  using namespace q4t::server;
  File file;
  Q4T_CHECK(file.Fill());
  auto embedding = Embedding(file);
  Q4T_CHECK(embedding);
  const int64_t row = 0;
  std::vector<uint16_t> out(kRowBytes);
  Q4T_CHECK(embedding->GatherRows(&row, 1, out.data(), nullptr).ok());
  RequestProgress progress;
  auto lease = progress.Acquire(ProgressNowNs() + 1000000000);
  ProgressContext context(lease.Handle());
  ProgressExecution execution(ProgressWork::kDecode);
  Q4T_CHECK(embedding->GatherRows(&row, 1, out.data(), nullptr).ok());
  // Only the new request's one completed read wave, not the old upload or
  // this request's newly submitted (uncompleted) upload.
  const auto value = progress.Read();
  Q4T_CHECK(value.complete && value.rows[0].completed == 1);
  return true;
}


namespace {
using q4t::ple::internal::DecodeCompletions;
using q4t::ple::internal::Kernel;
using q4t::ple::internal::LinuxReadRing;
using q4t::ple::internal::Read;

// Keep the real kernel and file descriptor. Only change the outcomes needed
// to exercise rejected registration, interrupted and partial submission.
struct LimitedKernel {
  static inline int registration;
  static inline int interruptions;
  static inline int calls;
  static int Register(int, const iovec&) { return registration; }
  static int Enter(int fd, unsigned submit, unsigned wait) {
    if (submit) {
      ++calls;
      if (interruptions > 0) {
        --interruptions;
        return -EINTR;
      }
      submit = 1;
    }
    return Kernel::Enter(fd, submit, wait);
  }
};

size_t DescriptorCount() {
  size_t count = 0;
  for ([[maybe_unused]] const auto& entry :
       std::filesystem::directory_iterator("/proc/self/fd"))
    ++count;
  return count;
}
}  // namespace

Q4T_TEST(ple_ring_registered_pool_and_bounds) {
  File file;
  Q4T_CHECK(file.Fill());
  std::vector<uint8_t> pool(4096);
  LinuxReadRing<> ring;
  Q4T_CHECK(ring.Open(pool.data(), pool.size()).ok() && ring.fixed());
  Q4T_CHECK(!ring.Open(pool.data(), pool.size()).ok());
  std::vector<Read> too_many(q4t::ple::kDefaultQueueDepth + 1);
  Q4T_CHECK(!ring.Run(file.fd, {}).ok());
  Q4T_CHECK(!ring.Run(file.fd, too_many).ok());
  Read reads[] = {{pool.data() + 9, 12, 33, 0, 0}};
  Q4T_CHECK(ring.Run(file.fd, reads).ok() && reads[0].result == 33);
  for (size_t i = 0; i < 33; ++i)
    Q4T_CHECK(pool[9 + i] == (((12 + i) * 7 + 13) & 255));
  ring.Close();
  Q4T_CHECK(!ring.Run(file.fd, reads).ok());
  return true;
}

Q4T_TEST(ple_ring_plain_reads_partial_submit_and_cleanup) {
  File file;
  Q4T_CHECK(file.Fill());
  const auto before = DescriptorCount();
  std::vector<uint8_t> pool(4096);
  for (int rc : {-ENOMEM, -EPERM, -EAGAIN}) {
    LinuxReadRing<LimitedKernel> ring;
    LimitedKernel::registration = rc;
    LimitedKernel::interruptions = 2;
    LimitedKernel::calls = 0;
    Q4T_CHECK(ring.Open(pool.data(), pool.size()).ok() && !ring.fixed());
    std::fill(pool.begin(), pool.end(), 0);
    Read reads[] = {{pool.data(), 333, 100, 0, 0},
                    {pool.data() + 100, 917, 37, 1, 0}};
    Q4T_CHECK(ring.Run(file.fd, reads).ok());
    Q4T_CHECK(LimitedKernel::calls == 4);
    Q4T_CHECK(reads[0].result == 100 && reads[1].result == 37);
    for (size_t i = 0; i < 137; ++i) {
      const size_t offset = (i < 100 ? 333 : 917 - 100) + i;
      Q4T_CHECK(pool[i] == ((offset * 7 + 13) & 255));
    }
  }
  LinuxReadRing<LimitedKernel> ring;
  LimitedKernel::registration = -EINVAL;
  Q4T_CHECK(!ring.Open(pool.data(), pool.size()).ok());
  Q4T_CHECK(DescriptorCount() == before);
  LimitedKernel::registration = -ENOMEM;
  LimitedKernel::interruptions = 100;
  LimitedKernel::calls = 0;
  Q4T_CHECK(ring.Open(pool.data(), pool.size()).ok());
  Read reads[] = {{pool.data(), 0, 1, 0, 0}};
  Q4T_CHECK(!ring.Run(file.fd, reads).ok() && LimitedKernel::calls == 9);
  ring.Close();
  Q4T_CHECK(DescriptorCount() == before);
  return true;
}

Q4T_TEST(ple_ring_validate_out_of_order_wrapped_completions) {
  constexpr uint64_t first = UINT32_MAX;
  Read reads[] = {{nullptr, 0, 4, 0, 0}, {nullptr, 0, 8, 1, 0}};
  io_uring_cqe cq[4]{};
  cq[3].user_data = first + 1;
  cq[3].res = 7;
  cq[0].user_data = first;
  cq[0].res = -EAGAIN;
  Q4T_CHECK(DecodeCompletions(reads, cq, 3, first, 1, 0).ok());
  Q4T_CHECK(reads[0].result == -EAGAIN && reads[1].result == 7);
  Q4T_CHECK(!DecodeCompletions(reads, cq, 3, first, 0, 0).ok());
  Q4T_CHECK(!DecodeCompletions(reads, cq, 3, first, 2, 0).ok());
  Q4T_CHECK(!DecodeCompletions(reads, cq, 3, first, 1, 1).ok());
  for (uint64_t tag : {first - 1, first + 1, first + 2}) {
    cq[0].user_data = tag;
    Q4T_CHECK(!DecodeCompletions(reads, cq, 3, first, 1, 0).ok());
  }
  cq[0].user_data = first;
  cq[0].res = 5;
  Q4T_CHECK(!DecodeCompletions(reads, cq, 3, first, 1, 0).ok());
  cq[0].res = 4;
  cq[0].flags = IORING_CQE_F_MORE;
  Q4T_CHECK(!DecodeCompletions(reads, cq, 3, first, 1, 0).ok());
  return true;
}

Q4T_TEST(ple_ring_gather_multiple_batches_exact_tail_and_duplicates) {
  File file;
  constexpr size_t pages = q4t::ple::kDefaultMaxBatchPages + 1;
  constexpr size_t count = (pages - 1) * q4t::ple::kPageSize / kRowBytes + 2;
  std::vector<uint8_t> data(count * kRowBytes);
  for (size_t i = 0; i < data.size(); ++i)
    data[i] = static_cast<uint8_t>(i * 7 + (i >> 12) * 11 + (i >> 20));
  Q4T_CHECK(pwrite(file.fd, data.data(), data.size(), 0) ==
            static_cast<ssize_t>(data.size()));
  PlePageReader* raw = nullptr;
  Q4T_CHECK(
      PlePageReader::Create(file.path, kRowBytes, 0, 0, count, &raw).ok());
  std::unique_ptr<PlePageReader> reader(raw);
  std::vector<int64_t> ids;
  for (size_t i = count; i > 0; --i) ids.push_back(i - 1);
  ids.push_back(9);
  ids.push_back(-1);
  std::vector<uint8_t> out(ids.size() * kRowBytes, 123);
  q4t::ple::ReadStats stats;
  {
    ShortReads fault("7");
    Q4T_CHECK(reader->Gather(ids.data(), ids.size(), out.data(), &stats).ok());
  }
  Q4T_CHECK(stats.unique_pages == pages && stats.valid_rows == count + 1);
  Q4T_CHECK(stats.peak_queue_depth == q4t::ple::kDefaultQueueDepth);
  Q4T_CHECK(stats.read_batches ==
            1 + (pages - 1) / q4t::ple::kDefaultQueueDepth);
  for (size_t i = 0; i + 1 < ids.size(); ++i)
    Q4T_CHECK(std::memcmp(out.data() + i * kRowBytes,
                          data.data() + ids[i] * kRowBytes, kRowBytes) == 0);
  for (size_t i = out.size() - kRowBytes; i < out.size(); ++i)
    Q4T_CHECK(out[i] == 0);
  return true;
}


Q4T_TEST(ple_ring_partial_wakes_wait_for_the_whole_wave) {
  using q4t::ple::internal::WaitForWave;
  struct Woken {
    static int Enter(int, unsigned submit, unsigned wait) {
      if (submit != 0 || wait != 2) return -EINVAL;
      ++calls();
      if (calls() == 1) return 0;
      if (calls() == 2) return -EINTR;
      if (calls() == 3) ++tail();
      return 0;
    }
    static uint32_t& tail() {
      static uint32_t value;
      return value;
    }
    static unsigned& calls() {
      static unsigned value;
      return value;
    }
  };
  uint32_t overflow = 0;
  // CQ head UINT32_MAX, one CQE already visible at the first wake.
  Woken::tail() = 0;
  Woken::calls() = 0;
  Q4T_CHECK(WaitForWave<Woken>(-1, UINT32_MAX, 2, &Woken::tail(), &overflow));
  Q4T_CHECK(Woken::calls() == 3);
  // Subsequent wakes keep returning zero without the second CQE.
  Woken::tail() = 0;
  Q4T_CHECK(!WaitForWave<Woken>(-1, UINT32_MAX, 2, &Woken::tail(), &overflow));
  Q4T_CHECK(Woken::calls() == 12);
  overflow = 1;
  Q4T_CHECK(!WaitForWave<Woken>(-1, UINT32_MAX, 2, &Woken::tail(), &overflow));
  Q4T_CHECK(Woken::calls() == 12);
  return true;
}
