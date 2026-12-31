// Included beside SparseAttentionKernel in full_attention.cu. Each block
// computes one original 16-position chunk, including a zero-padded tail.
// The final kernel visits these results in exactly the original order.
namespace qsa_row {

constexpr int kChunks = (kMaxTopk + 15) / 16;
constexpr int kStride = 256 + 8;

struct alignas(16) Chunk {
  float scores[8][16];
  float probabilities[8][16];
  float alpha[8];
  float product[8][256];
};

struct Workspace {
  float maxima[16][kChunks];
  Chunk chunks[2][kChunks];
};

struct Selection {
  const u16* kv;
  const int* pages;
  const int* topk;
  const int* count;
  const int* sequence;
  size_t kv_stride;
  int page_stride;
};

template <int Threads, bool Value>
__device__ __forceinline__ void Gather(const Selection& s, int count,
                                       u16* dest) {
  const int id = s.sequence ? *s.sequence : 0;
  const u16* kv = s.kv + static_cast<size_t>(id) * s.kv_stride;
  const int* pages = s.pages + static_cast<size_t>(id) * s.page_stride;
  // The whole warp reads one selected position. Do not sort or merge
  // repeated slots. The original kernel maps negative indices to zero.
  const int lane = threadIdx.x % 32;
#pragma unroll
  for (int i = 0; i < 16; i += Threads / 32) {
    const int row = i + threadIdx.x / 32;
    u16* dst = dest + row * kStride + lane * 8;
    if (row < count) {
      const int p = max(s.topk[blockIdx.x * 16 + row], 0);
      const int slot = pages[p] * kKvPageSize + p % kKvPageSize;
      const size_t offset = (static_cast<size_t>(slot) * 2 + blockIdx.y) * 512;
      CpAsync16(dst, kv + offset + (Value ? 256 : 0) + lane * 8);
    } else {
      *reinterpret_cast<uint4*>(dst) = {};
    }
  }
}

__global__ void Scores(const u16* q, Selection selection, Workspace* ws) {
  const int index = blockIdx.x;
  const int count = min(16, *selection.count - index * 16);
  if (count <= 0) return;
  const int base = blockIdx.y * 8;
  __shared__ u16 keys[16 * kStride];
  __shared__ u16 queries[8 * kStride];
  __shared__ float scores[8][16];
  const int tid = threadIdx.x;
  const int warp = tid / 32;
  const int lane = tid % 32;
  Gather<128, false>(selection, count, keys);
#pragma unroll
  for (int i = 0; i < 8; i += 4) {
    CpAsync16(queries + (warp + i) * kStride + lane * 8,
              q + (base + warp + i) * 256 + lane * 8);
  }
  CpAsyncCommit();
  CpAsyncWait<0>();
  __syncthreads();

  Chunk& tile = ws->chunks[blockIdx.y][index];
  if (warp < 2) {
    const int group = lane / 4;
    const int pair = (lane % 4) * 2;
    float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
#pragma unroll
    for (int k = 0; k < 256; k += 16) {
      const auto* a = reinterpret_cast<const uint32_t*>(
          queries + group * kStride + k + pair);
      const auto* b = reinterpret_cast<const uint32_t*>(
          keys + (8 * warp + group) * kStride + k + pair);
      MmaBf16(c0, c1, c2, c3, a[0], 0, a[4], 0, b[0], b[4]);
    }
    const int col = warp * 8 + pair;
    // The original scale for head dimension 256 is exactly 1/16.
    scores[group][col] = tile.scores[group][col] = c0 * 0.0625f;
    scores[group][col + 1] = tile.scores[group][col + 1] = c1 * 0.0625f;
  }
  __syncthreads();
  if (tid < 8) {
    float m = -1e30f;
#pragma unroll
    for (int i = 0; i < 16; ++i)
      if (i < count) m = fmaxf(m, scores[tid][i]);
    ws->maxima[base + tid][index] = m;
  }
}

__device__ __forceinline__ uint32_t Pair(const u16* x, int stride) {
  return static_cast<uint32_t>(x[0]) | (static_cast<uint32_t>(x[stride]) << 16);
}

__global__ void Products(Selection selection, Workspace* ws) {
  const int index = blockIdx.x;
  const int count = min(16, *selection.count - index * 16);
  if (count <= 0) return;
  Chunk& tile = ws->chunks[blockIdx.y][index];
  __shared__ u16 values[16 * kStride];
  __shared__ u16 probability[8][16];
  const int warp = threadIdx.x / 32;
  const int lane = threadIdx.x % 32;
  Gather<256, true>(selection, count, values);
  CpAsyncCommit();

  // Only the maximum can be reduced independently. The non-NaN initial
  // floor also applies to each chunk. Never reduce the FP32 sums here.
  const float* maxima = ws->maxima[blockIdx.y * 8 + warp];
  float old = -1e30f;
  for (int i = lane; i < index; i += 32) old = fmaxf(old, maxima[i]);
#pragma unroll
  for (int delta = 16; delta; delta >>= 1)
    old = fmaxf(old, __shfl_xor_sync(0xffffffffu, old, delta));
  const float mx = fmaxf(old, maxima[index]);
  if (!lane) tile.alpha[warp] = expf(old - mx);
  if (lane < 16) {
    const float p = lane < count ? expf(tile.scores[warp][lane] - mx) : 0.f;
    tile.probabilities[warp][lane] = p;
    probability[warp][lane] = FloatToBf16(p);
  }
  CpAsyncWait<0>();
  __syncthreads();
  const int group = lane / 4;
  const int pair = (lane % 4) * 2;
  const u16* a = probability[group] + pair;
#pragma unroll
  for (int j = 0; j < 4; ++j) {
    const int dim = (warp + 8 * j) * 8;
    const u16* b = values + pair * kStride + dim + group;
    float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
    MmaBf16(c0, c1, c2, c3, Pair(a, 1), 0, Pair(a + 8, 1), 0, Pair(b, kStride),
            Pair(b + 8 * kStride, kStride));
    tile.product[group][dim + pair] = c0;
    tile.product[group][dim + pair + 1] = c1;
  }
}

__global__ void Finish(const Workspace* ws, const int* length, const u16* gate,
                       u16* output) {
  const int n = (*length + 15) / 16;
  const int h = blockIdx.x;
  const int group = h % 8;
  const int dim = threadIdx.x;
  const Chunk* tiles = ws->chunks[h / 8];
  __shared__ float probs[kChunks][16];
  __shared__ float alpha[kChunks];
  __shared__ float denominator;
  for (int i = dim; i < n * 16; i += 256)
    probs[i / 16][i % 16] = tiles[i / 16].probabilities[group][i % 16];
  if (dim < n) alpha[dim] = tiles[dim].alpha[group];
  __syncthreads();
  // Round after the multiply and after every addition. The numerator
  // instead preserves the original contraction and BF16 gate boundary.
  if (dim == 0) {
    float sum = 0;
    for (int i = 0; i < n; ++i) {
      sum = __fmul_rn(sum, alpha[i]);
#pragma unroll
      for (int j = 0; j < 16; ++j) sum = __fadd_rn(sum, probs[i][j]);
    }
    denominator = sum;
  }
  float acc = 0;
#pragma unroll 8
  for (int i = 0; i < n; ++i)
    acc = acc * alpha[i] + tiles[i].product[group][dim];
  __syncthreads();
  const int offset = h * 256 + dim;
  const float v = denominator > 0.f ? acc / denominator : acc;
  const float g = 1.f / (1.f + expf(-Bf16ToFloat(gate[offset])));
  output[offset] = FloatToBf16(Bf16ToFloat(FloatToBf16(v)) * g);
}

Status Run(const u16* q, Selection selection, u16* out, const u16* gate,
           void* storage, size_t bytes, cudaStream_t stream) {
  static_assert(sizeof(Workspace) <= 32u * 1024u * 1024u);
  if (!storage || bytes < sizeof(Workspace) ||
      reinterpret_cast<uintptr_t>(storage) % alignof(Workspace))
    return Status::Fail("35B QSA row workspace");
  auto* ws = static_cast<Workspace*>(storage);
  const dim3 grid(kChunks, 2);
  Scores<<<grid, 128, 0, stream>>>(q, selection, ws);
  if (cudaGetLastError() != cudaSuccess) return Status::Fail("35B QSA scores");
  Products<<<grid, 256, 0, stream>>>(selection, ws);
  if (cudaGetLastError() != cudaSuccess)
    return Status::Fail("35B QSA products");
  Finish<<<16, 256, 0, stream>>>(ws, selection.count, gate, out);
  if (cudaGetLastError() != cudaSuccess) return Status::Fail("35B QSA finish");
  return {};
}

}  // namespace qsa_row
