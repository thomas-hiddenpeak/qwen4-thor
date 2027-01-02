// Included in q4t::model after the common reversible BF16 codec.
namespace {

constexpr int kHcGroups = hc_storage::kElements / 256;
static_assert(kHcGroups == 256 * 32);

// One group spans 256 consecutive input channels in a single output
// row, matching the producer warp's read in ProjectHcFeed.
__global__ void StoreHc(const uint4* input, unsigned* table, unsigned* extra) {
  const int i = blockIdx.x * blockDim.x + threadIdx.x;
  gdn_storage::StoreGroup(input[i], table, kHcGroups, i / 32, i % 32,
                          extra, kHcGroups);
}

__device__ __forceinline__ Pack ReadHc(const unsigned* table, int group,
                                       int lane, unsigned descriptor) {
  const auto* body =
      reinterpret_cast<const gdn_storage::Body*>(table + kHcGroups);
  const auto* tail = reinterpret_cast<const unsigned*>(body + kHcGroups);
  const auto raw = gdn_storage::Decode(body[group].low[lane],
                                       body[group].high[lane], descriptor,
                                       tail, lane);
  Pack result;
  std::memcpy(&result, &raw, sizeof(result));
  return result;
}

__global__ void RestoreHc(const unsigned* table, Pack* output) {
  const int i = blockIdx.x * blockDim.x + threadIdx.x;
  output[i] = ReadHc(table, i / 32, i % 32, table[i / 32]);
}

bool DisjointHc(const void* a, const void* b, size_t bytes) {
  const auto x = reinterpret_cast<uintptr_t>(a);
  const auto y = reinterpret_cast<uintptr_t>(b);
  return (x < y ? y - x : x - y) >= bytes;
}

}  // namespace

namespace hc_storage {

bool PackDown(std::span<uint16_t> matrix, void* scratch, size_t available,
              size_t& stored, cudaStream_t stream) {
  stored = 0;
  constexpr size_t needed =
      gdn_storage::kHeader + kHcGroups * gdn_storage::kGroup;
  if (matrix.size() != kElements || !ValidInput(matrix.data())) return false;
  if (available < needed) return true;
  if (!scratch || (reinterpret_cast<uintptr_t>(scratch) & 15u) ||
      !DisjointHc(matrix.data(), scratch, needed))
    return false;
  auto* count = static_cast<unsigned*>(scratch);
  auto* table = count + gdn_storage::kHeader / sizeof(unsigned);
  if (cudaMemsetAsync(count, 0, sizeof(unsigned), stream) != cudaSuccess)
    return false;
  StoreHc<<<kHcGroups / 8, 256, 0, stream>>>(
      reinterpret_cast<const uint4*>(matrix.data()), table, count);
  // Loading only. Do not expose a partial matrix on overflow.
  unsigned extra = 0;
  if (cudaGetLastError() != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess ||
      cudaMemcpy(&extra, count, sizeof(extra), cudaMemcpyDeviceToHost) !=
          cudaSuccess ||
      extra > kHcGroups)
    return false;
  const size_t bytes =
      kHcGroups * (sizeof(unsigned) + sizeof(gdn_storage::Body)) +
      extra * 32 * sizeof(unsigned);
  if (bytes >= kBytes) return true;
  if (cudaMemcpyAsync(matrix.data(), table, bytes, cudaMemcpyDeviceToDevice,
                      stream) != cudaSuccess)
    return false;
  stored = bytes;
  return true;
}

bool RestoreDown(const uint16_t* packed, std::span<uint16_t> dense,
                 cudaStream_t stream) {
  if (!ValidInput(packed) || !ValidInput(dense.data()) ||
      dense.size() != kElements || !DisjointHc(packed, dense.data(), kBytes))
    return false;
  RestoreHc<<<kHcGroups / 8, 256, 0, stream>>>(
      reinterpret_cast<const unsigned*>(packed),
      reinterpret_cast<Pack*>(dense.data()));
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace hc_storage
