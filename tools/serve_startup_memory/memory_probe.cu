// Bounded allocation accounting probe. Never a physical RAM limit or benchmark.
#include <cuda_runtime.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

namespace {
constexpr size_t kBytes = size_t{256} << 20;
constexpr size_t kWords = kBytes / sizeof(uint32_t);
constexpr uint32_t kMask = 0x5a5a5a5a;
constexpr uint32_t kDeviceMask = 0x3c781f29;

void Check(cudaError_t status) {
  if (status != cudaSuccess) throw std::runtime_error(cudaGetErrorString(status));
}

__global__ void Touch(uint32_t* data, size_t words) {
  for (size_t i = blockIdx.x * blockDim.x + threadIdx.x; i < words;
       i += size_t{gridDim.x} * blockDim.x)
    data[i] = static_cast<uint32_t>(i) ^ kMask;
}

__global__ void TransformPageable(uint32_t* data, size_t words) {
  for (size_t i = blockIdx.x * blockDim.x + threadIdx.x; i < words;
       i += size_t{gridDim.x} * blockDim.x)
    data[i] ^= kDeviceMask;
}

__global__ void CheckWeightWords(const uint32_t* data, size_t words,
                                 unsigned* mismatches) {
  for (size_t i = blockIdx.x * blockDim.x + threadIdx.x; i < words;
       i += size_t{gridDim.x} * blockDim.x) {
    if (data[i] != (static_cast<uint32_t>(i) ^ kMask)) atomicAdd(mismatches, 1);
  }
}

void CpuTouch(void* pointer, size_t words = kWords) {
  auto* data = static_cast<volatile uint32_t*>(pointer);
  for (size_t i = 0; i < words; ++i)
    data[i] = static_cast<uint32_t>(i) ^ kMask;
  if (data[0] != kMask ||
      data[words - 1] != (static_cast<uint32_t>(words - 1) ^ kMask))
    throw std::runtime_error("host payload verification failed");
}

void GpuTouch(void* pointer) {
  auto* data = static_cast<uint32_t*>(pointer);
  Touch<<<256, 256>>>(data, kWords);
  Check(cudaGetLastError());
  Check(cudaDeviceSynchronize());
  uint32_t first = 0, last = 0;
  Check(cudaMemcpy(&first, data, sizeof(first), cudaMemcpyDeviceToHost));
  Check(cudaMemcpy(&last, data + kWords - 1, sizeof(last),
                   cudaMemcpyDeviceToHost));
  if (first != kMask || last != (static_cast<uint32_t>(kWords - 1) ^ kMask))
    throw std::runtime_error("device payload verification failed");
}

void Publish(const std::filesystem::path& path, const std::string& text) {
  const std::string temporary = path.string() + ".tmp";
  const int fd = open(temporary.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600);
  if (fd < 0) throw std::runtime_error("probe receipt open failed");
  const bool okay = write(fd, text.data(), text.size()) ==
                        static_cast<ssize_t>(text.size()) && fsync(fd) == 0;
  close(fd);
  if (!okay || rename(temporary.c_str(), path.c_str()) != 0)
    throw std::runtime_error("probe receipt publication failed");
}

// The pool belongs to this short-lived process and device. Keep its backing
// and live allocation counters separate from both CUDA free and host memcg.
std::string PoolCounters(cudaMemPool_t pool) {
  if (!pool) return {};
  uint64_t used = 0, reserved = 0, threshold = 0;
  Check(cudaMemPoolGetAttribute(pool, cudaMemPoolAttrUsedMemCurrent, &used));
  Check(cudaMemPoolGetAttribute(pool, cudaMemPoolAttrReservedMemCurrent,
                                &reserved));
  Check(cudaMemPoolGetAttribute(pool, cudaMemPoolAttrReleaseThreshold,
                                &threshold));
  return ",\"pool_used_bytes\":" + std::to_string(used) +
         ",\"pool_reserved_bytes\":" + std::to_string(reserved) +
         ",\"pool_release_threshold_bytes\":" + std::to_string(threshold);
}

void Checkpoint(const std::filesystem::path& folder, const std::string& phase,
                const std::string& kind, const std::string& touch,
                cudaMemPool_t pool = nullptr, size_t bytes = kBytes) {
  size_t free = 0, total = 0;
  Check(cudaMemGetInfo(&free, &total));
  Publish(folder / (phase + ".json"),
          "{\"kind\":\"" + kind + "\",\"phase\":\"" + phase +
              "\",\"bytes\":" + std::to_string(bytes) +
              ",\"touch\":\"" + touch + "\",\"cuda_free_bytes\":" +
              std::to_string(free) + ",\"cuda_total_bytes\":" +
              std::to_string(total) + PoolCounters(pool) + "}\n");
  const auto deadline = std::chrono::steady_clock::now() +
                        std::chrono::seconds(30);
  const auto acknowledge = folder / (phase + ".continue");
  while (!std::filesystem::exists(acknowledge)) {
    if (std::chrono::steady_clock::now() >= deadline)
      throw std::runtime_error("probe observation acknowledgement timed out");
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
  }
}

struct Allocation {
  std::string kind;
  void* pointer = nullptr;
  size_t bytes = kBytes;
  void Release() {
    void* current = pointer;
    pointer = nullptr;  // Never retry an allocation release of unknown outcome.
    if (!current) return;
    if (kind == "anonymous" || kind == "pageable") {
      if (munmap(current, bytes)) throw std::runtime_error("munmap failed");
    } else if (kind == "async" || kind == "async-retained") {
      Check(cudaFreeAsync(current, nullptr));
    } else if (kind == "pinned") {
      Check(cudaFreeHost(current));
    } else {
      Check(cudaFree(current));
    }
  }
  ~Allocation() {
    try {
      Release();
    } catch (const std::exception& error) {
      std::fprintf(stderr, "probe cleanup failed: %s\n", error.what());
    }
  }
};

void ProbeWeightUpload(const std::filesystem::path& folder, size_t bytes,
                       const std::string& kind) {
  // The serving ASR loader drains each 4 MiB upload before the next chunk.
  // Keep the ordinary host source bounded so it cannot cause the large-case OOM.
  constexpr size_t kChunk = 4u << 20;
  const auto phase = [&](const char* name, const char* touch) {
    Checkpoint(folder, name, kind, touch, nullptr, bytes);
  };
  std::vector<uint32_t> source(kChunk / sizeof(uint32_t));
  CpuTouch(source.data(), source.size());
  Allocation errors{"device"}, weights{"managed"};
  Check(cudaMalloc(&errors.pointer, sizeof(unsigned)));
  Check(cudaMemset(errors.pointer, 0, sizeof(unsigned)));
  Check(cudaDeviceSynchronize());
  phase("baseline", "bounded_source_initialized");
  Check(cudaMallocManaged(&weights.pointer, bytes, cudaMemAttachGlobal));
  phase("allocated", "managed_allocation_returned");
  auto* data = static_cast<uint32_t*>(weights.pointer);
  const size_t words = bytes / sizeof(uint32_t);
  for (size_t start = 0; start < words; start += source.size()) {
    for (size_t i = 0; i < source.size(); ++i)
      source[i] = static_cast<uint32_t>(start + i) ^ kMask;
    if (kind == "weight-h2d") {
      Check(cudaMemcpyAsync(data + start, source.data(), kChunk,
                            cudaMemcpyHostToDevice, nullptr));
      Check(cudaStreamSynchronize(nullptr));
    } else {
      std::memcpy(data + start, source.data(), kChunk);
    }
  }
  phase("uploaded", "all_chunks_written");
  CheckWeightWords<<<256, 256>>>(data, words,
                                static_cast<unsigned*>(errors.pointer));
  Check(cudaGetLastError());
  Check(cudaDeviceSynchronize());
  unsigned mismatches = 1;
  Check(cudaMemcpy(&mismatches, errors.pointer, sizeof(mismatches),
                   cudaMemcpyDeviceToHost));
  if (mismatches) throw std::runtime_error("managed weight contents differ");
  phase("verified", "gpu_checked_every_weight_word");
  weights.Release();
  errors.Release();
  Check(cudaDeviceSynchronize());
  phase("freed", "release_returned_success");
  Publish(folder / "result.json",
          "{\"bytes\":" + std::to_string(bytes) +
              ",\"chunk_bytes\":" + std::to_string(kChunk) +
              ",\"verified_words\":" + std::to_string(words) +
              ",\"mismatches\":0,\"released\":true}\n");
}

void ProbePageable(const std::filesystem::path& folder, size_t bytes) {
  const auto phase = [&](const char* name, const char* touch) {
    Checkpoint(folder, name, "pageable", touch, nullptr, bytes);
  };
  const long page = sysconf(_SC_PAGESIZE);
  if (page <= 0 || bytes % page)
    throw std::runtime_error("invalid page size for bounded mapping");
  const size_t span = bytes + 2 * static_cast<size_t>(page);
  void* base = mmap(nullptr, span, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS,
                    -1, 0);
  if (base == MAP_FAILED) throw std::runtime_error("mmap failed");
  Allocation allocation{"pageable", base, span};
  // Guard pages distinguish this anonymous allocation from adjacent VMAs.
  auto* mapping = static_cast<char*>(base) + page;
  if (mprotect(mapping, bytes, PROT_READ | PROT_WRITE))
    throw std::runtime_error("cannot enable pageable mapping");
  Publish(folder / "mapping.json",
          "{\"address\":" + std::to_string(reinterpret_cast<uintptr_t>(mapping)) +
              ",\"bytes\":" + std::to_string(bytes) + "}\n");
  phase("baseline", "pageable_mapping_reserved_untouched");
  const size_t words = bytes / sizeof(uint32_t);
  CpuTouch(mapping, words);
  phase("host", "cpu_initialized_all_words");
  auto* data = reinterpret_cast<uint32_t*>(mapping);
  TransformPageable<<<256, 256>>>(data, words);
  Check(cudaGetLastError());
  Check(cudaDeviceSynchronize());
  // Let the observer inspect residency before the CPU reads the GPU's output.
  phase("transformed", "gpu_transform_synchronized");
  for (size_t i = 0; i < words; ++i)
    if (data[i] != (static_cast<uint32_t>(i) ^ kMask ^ kDeviceMask))
      throw std::runtime_error("pageable CPU readback differs");
  phase("verified", "cpu_verified_every_gpu_word");
  allocation.Release();
  phase("freed", "release_returned_success");
  Publish(folder / "result.json", "{\"passed\":true,\"bytes\":" +
              std::to_string(bytes) + ",\"verified_words\":" +
              std::to_string(words) + ",\"allocations\":1,\"releases\":1}\n");
}
}  // namespace

int main(int argc, char** argv) {
  try {
    if (argc < 3 || argc > 4)
      throw std::runtime_error("KIND EXISTING_OUTPUT_DIR [PAYLOAD_MIB]");
    const std::string kind = argv[1];
    const std::filesystem::path folder(argv[2]);
    const bool async = kind == "async" || kind == "async-retained";
    const bool pageable = kind == "pageable";
    const bool weights = kind == "weight-h2d" || kind == "weight-cpu";
    if ((pageable || weights) != (argc == 4) ||
        (argc == 4 && std::string_view(argv[3]) != "32" &&
         std::string_view(argv[3]) != "256"))
      throw std::runtime_error("sized probe requires 32 or 256 MiB");
    if ((kind != "anonymous" && kind != "device" && kind != "pinned" &&
         kind != "managed" && !async && !pageable && !weights) ||
        !folder.is_absolute() ||
        !std::filesystem::is_directory(folder))
      throw std::runtime_error("invalid bounded probe arguments");
    Check(cudaSetDevice(0));
    Check(cudaFree(nullptr));
    int driver = 0, runtime = 0;
    Check(cudaDriverGetVersion(&driver));
    Check(cudaRuntimeGetVersion(&runtime));
    cudaDeviceProp properties{};
    Check(cudaGetDeviceProperties(&properties, 0));
    Publish(folder / "device.json",
            "{\"driver\":" + std::to_string(driver) +
                ",\"runtime\":" + std::to_string(runtime) +
                ",\"major\":" + std::to_string(properties.major) +
                ",\"minor\":" + std::to_string(properties.minor) +
                ",\"integrated\":" + std::to_string(properties.integrated) +
                ",\"pageable_memory_access\":" +
                std::to_string(properties.pageableMemoryAccess) +
                ",\"concurrent_managed_access\":" +
                std::to_string(properties.concurrentManagedAccess) + "}\n");
    if (pageable || weights) {
      const size_t bytes = std::string_view(argv[3]) == "32" ? 32ul << 20
                                                            : kBytes;
      if (weights) {
        if (!properties.integrated || !properties.concurrentManagedAccess)
          throw std::runtime_error("integrated GPU lacks managed weight access");
        ProbeWeightUpload(folder, bytes, kind);
      } else {
        if (!properties.integrated || !properties.pageableMemoryAccess)
          throw std::runtime_error("integrated GPU lacks pageable access");
        ProbePageable(folder, bytes);
      }
      return 0;
    }
    cudaMemPool_t pool = nullptr;
    if (async) {
      Check(cudaDeviceGetMemPool(&pool, 0));
      if (kind == "async-retained") {
        uint64_t threshold = kBytes;
        Check(cudaMemPoolSetAttribute(pool, cudaMemPoolAttrReleaseThreshold,
                                      &threshold));
      }
    }
    Checkpoint(folder, "baseline", kind, "context_initialized", pool);
    Allocation allocation{kind, nullptr};
    if (kind == "anonymous") {
      allocation.pointer = mmap(nullptr, kBytes, PROT_READ | PROT_WRITE,
                                MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
      if (allocation.pointer == MAP_FAILED) {
        allocation.pointer = nullptr;
        throw std::runtime_error("mmap failed");
      }
      CpuTouch(allocation.pointer);
    } else if (async) {
      Check(cudaMallocAsync(&allocation.pointer, kBytes, nullptr));
      GpuTouch(allocation.pointer);
    } else if (kind == "device") {
      Check(cudaMalloc(&allocation.pointer, kBytes));
      GpuTouch(allocation.pointer);
    } else if (kind == "pinned") {
      Check(cudaMallocHost(&allocation.pointer, kBytes));
      CpuTouch(allocation.pointer);
    } else {
      Check(cudaMallocManaged(&allocation.pointer, kBytes));
      CpuTouch(allocation.pointer);
      Checkpoint(folder, "host", kind, "cpu_all_words_verified_edges");
      GpuTouch(allocation.pointer);
    }
    const std::string touch = async || kind == "device" || kind == "managed"
                                  ? "gpu_all_words_verified_edges"
                                  : "cpu_all_words_verified_edges";
    Checkpoint(folder, "held", kind, touch, pool);
    allocation.Release();
    Check(cudaDeviceSynchronize());
    Checkpoint(folder, "freed", kind, "release_returned_success", pool);
    if (pool) {
      Check(cudaMemPoolTrimTo(pool, 0));
      Checkpoint(folder, "trimmed", kind, "pool_trim_returned_success", pool);
    }
    Publish(folder / "result.json", "{\"passed\":true,\"bytes\":" +
                std::to_string(kBytes) + ",\"allocations\":1,\"releases\":1}\n");
    return 0;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "memory probe failed: %s\n", error.what());
    return 1;
  }
}
