// Included in q4t::model by ordered_projection.cu. Each group spans
// 32 output rows at the same eight input channels. Besides the header,
// all groups have a 384-byte body. Only groups outside the four-bit
// exponent window need an additional 128-byte plane.
namespace gdn_storage {
namespace {

constexpr unsigned kRaw = 0x80000000u;
constexpr int kQkvGroups = 8192 * 2048 / 256;
constexpr int kOtherGroups = kQkvGroups / 2;

struct alignas(16) Body {
  uint2 low[32];
  unsigned high[32];
};
static_assert(sizeof(Body) == 384);

__global__ void Store(const uint4* input, unsigned* table, int groups,
                      int packs, unsigned* extra) {
  const int group = blockIdx.x * 8 + threadIdx.x / 32;
  const int lane = threadIdx.x % 32;
  const int row = (group / packs) * 32 + lane;
  const uint4 raw = input[row * packs + group % packs];
  const unsigned pairs[4] = {raw.x, raw.y, raw.z, raw.w};
  unsigned lo = 255, hi = 0;
#pragma unroll
  for (unsigned v : pairs) {
    const unsigned a = (v >> 7) & 255;
    const unsigned b = (v >> 23) & 255;
    lo = min(lo, min(a, b));
    hi = max(hi, max(a, b));
  }
  lo = __reduce_min_sync(0xffffffffu, lo);
  hi = __reduce_max_sync(0xffffffffu, hi);
  Body* body = reinterpret_cast<Body*>(table + groups);
  unsigned desc = lo * 0x00800080u;
  uint3 data;
  if (hi - lo <= 15) {
    data = vocab::Encode(raw, desc);
  } else {
    // The order of these planes is immaterial. Each descriptor owns its
    // offset. Loading scratch admits even the all-raw representation.
    unsigned index = lane == 0 ? atomicAdd(extra, 1u) : 0;
    index = __shfl_sync(0xffffffffu, index, 0);
    desc = kRaw | index;
    data = {raw.x, raw.y, raw.z};
    reinterpret_cast<unsigned*>(body + groups)[index * 32 + lane] = raw.w;
  }
  if (lane == 0) table[group] = desc;
  body[group].low[lane] = make_uint2(data.x, data.y);
  body[group].high[lane] = data.z;
}

__device__ __forceinline__ uint4 Decode(uint2 low, unsigned high,
                                        unsigned desc, const unsigned* tail,
                                        int lane) {
  if (desc & kRaw)
    return {low.x, low.y, high, tail[(desc ^ kRaw) * 32 + lane]};
  return vocab::Decode({low.x, low.y, high}, desc);
}

// Transpose each 32 x 64 tile back to row major in a separate buffer.
// Both the body loads and the eight adjacent packs per row are coalesced.
using Transpose = uint4[8][33];

__device__ __forceinline__ void RestoreBlock(
    const unsigned* table, uint4* out, int groups, int packs, int block,
    Transpose& tile) {
  const int i = threadIdx.x;
  const int g = block * 8 + i / 32;
  const int lane = i % 32;
  const auto* body = reinterpret_cast<const Body*>(table + groups);
  const auto* tail = reinterpret_cast<const unsigned*>(body + groups);
  tile[i / 32][lane] = Decode(body[g].low[lane], body[g].high[lane], table[g],
                              tail, lane);
  __syncthreads();
  const int row = (block * 8 / packs) * 32 + i / 8;
  out[row * packs + block * 8 % packs + i % 8] = tile[i % 8][i / 8];
}

__global__ void Restore(const unsigned* table, uint4* out, int groups,
                        int packs) {
  __shared__ Transpose tile;
  RestoreBlock(table, out, groups, packs, blockIdx.x, tile);
}

constexpr int kQkvBlocks = kQkvGroups / 8;
constexpr int kSmallBlocks = kOtherGroups / 8;
constexpr int kRestoreBlocks = kQkvBlocks + 2 * kSmallBlocks;

// Projection CTAs read only HC inputs. Restore CTAs read only the immutable
// GDN weights. Consumers run after the entire grid on the caller stream.
__global__ __launch_bounds__(kThreads, 2) void DownRestoreGrid(
    const Pack* x, const Pack* w, __nv_bfloat16* down, int m, int tiles,
    RestoreJob job) {
  union Scratch {
    TileReader::Slice weights;
    Transpose tile;
  };
  static_assert(sizeof(Scratch) == sizeof(TileReader::Slice));
  __shared__ Scratch scratch;
  const int block = blockIdx.x;
  if (block < 2 * tiles) {
    const bool upper = block >= tiles;
    const int row = (upper ? block - tiles : block) * kSide;
    ProjectBlock<true>(x, w, down, m, 256, 8192 / 8, row,
                       upper ? kSide : 0, scratch.weights);
    return;
  }
  const int i = block - 2 * tiles;
  const bool qkv = i < kQkvBlocks;
  const bool out = i >= kQkvBlocks + kSmallBlocks;
  const auto* src = qkv ? job.qkv : (out ? job.out : job.z);
  auto* dst = qkv ? job.dense_qkv : job.dense_z_out + (out ? 4096 * 2048 : 0);
  const int offset = qkv ? 0 : kQkvBlocks + (out ? kSmallBlocks : 0);
  RestoreBlock(reinterpret_cast<const unsigned*>(src),
               reinterpret_cast<uint4*>(dst),
               qkv ? kQkvGroups : kOtherGroups, out ? 512 : 256, i - offset,
               scratch.tile);
}

__device__ __forceinline__ void Accumulate(float& acc, Pack x, uint4 bits) {
  Pack w;
  std::memcpy(&w, &bits, sizeof(w));
#pragma unroll
  for (int i = 0; i < 8; ++i)
    acc = __fmaf_rn(__bfloat162float(x.value[i]),
                    __bfloat162float(w.value[i]), acc);
}

// Eight adjacent groups occupy exactly six warp-wide 16-byte copies.
// Preload whole bodies without waiting for their exponent or tail index.
using Batch = Body[kBurst];
static_assert(kBurst == 8 && sizeof(Batch) == 6 * 32 * sizeof(uint4));

__device__ __forceinline__ void Fetch(Batch& dest, const Body* src) {
  auto* to = reinterpret_cast<uint4*>(&dest);
  const auto* from = reinterpret_cast<const uint4*>(src);
#pragma unroll
  for (int i = 0; i < 6; ++i) {
    const int slot = i * 32 + threadIdx.x;
    __pipeline_memcpy_async(to + slot, from + slot, sizeof(uint4));
  }
  __pipeline_commit();
}

template <int Packs, int Ahead>
__device__ __forceinline__ __nv_bfloat16 Dot(const Pack* x,
                                             const unsigned* table,
                                             int groups, int warp) {
  constexpr int steps = Packs / kBurst;
  __shared__ Batch ring[Ahead];
  const int lane = threadIdx.x;
  const auto* body = reinterpret_cast<const Body*>(table + groups);
  const auto* tail = reinterpret_cast<const unsigned*>(body + groups);
  body += warp * Packs;
  table += warp * Packs;
#pragma unroll
  for (int i = 0; i < Ahead; ++i) Fetch(ring[i], body + kBurst * i);

  float acc = 0;
#pragma unroll 1
  for (int s = 0; s < steps; ++s) {
    const int start = s * kBurst;
    const int slot = s % Ahead;
    Pack a[kBurst];
    unsigned desc[kBurst];
    uint2 low[kBurst];
    unsigned high[kBurst];
#pragma unroll
    for (int i = 0; i < kBurst; ++i) {
      a[i] = x[start + i];
      desc[i] = table[start + i];
    }
    __pipeline_wait_prior(Ahead - 1);
    // A warp cooperatively fills each batch, then consumes it in the
    // unpacking layout. All readers must finish before the slot is reused.
    __syncwarp();
#pragma unroll
    for (int i = 0; i < kBurst; ++i) {
      low[i] = ring[slot][i].low[lane];
      high[i] = ring[slot][i].high[lane];
    }
    __syncwarp();
    if (s + Ahead < steps)
      Fetch(ring[slot], body + start + Ahead * kBurst);
    else
      __pipeline_commit();
#pragma unroll
    for (int i = 0; i < kBurst; ++i)
      Accumulate(acc, a[i], Decode(low[i], high[i], desc[i], tail, lane));
  }
  return __float2bfloat16_rn(acc);
}

__global__ void Input(const Pack* x, Projection qkv, Projection z,
                      Projection a, Projection b) {
  const int block = blockIdx.x;
  if (block < 2) {
    const Projection gate = block == 0 ? a : b;
    gate.output[threadIdx.x] = WideDot(x, gate.weights, 256);
    return;
  }
  const bool first = block < 2 + 8192 / 32;
  const int warp = block - 2 - (first ? 0 : 8192 / 32);
  const Projection p = first ? qkv : z;
  p.output[warp * 32 + threadIdx.x] =
      Dot<256, 2>(x, reinterpret_cast<const unsigned*>(p.weights),
                  first ? kQkvGroups : kOtherGroups, warp);
}

__global__ void Output(const Pack* x, const unsigned* w, __nv_bfloat16* y) {
  y[blockIdx.x * 32 + threadIdx.x] =
      Dot<512, 4>(x, w, kOtherGroups, blockIdx.x);
}

}  // namespace

Status Prepare(uint16_t* qkv, uint16_t* z, uint16_t* output, void* scratch,
               size_t available, size_t& stored_bytes, cudaStream_t stream) {
  stored_bytes = 0;
  constexpr int groups[] = {kQkvGroups, kOtherGroups, kOtherGroups};
  constexpr size_t worst = 512 + sizeof(unsigned);
  constexpr size_t needed = 256 + 2 * kQkvGroups * worst;
  if (!scratch || available < needed) return {};
  if (!ValidInput(qkv) || !ValidInput(z) || !ValidInput(output) ||
      (reinterpret_cast<uintptr_t>(scratch) & 15u))
    return Status::Fail("invalid GDN storage");
  auto* counts = static_cast<unsigned*>(scratch);
  if (cudaMemsetAsync(counts, 0, 3 * sizeof(unsigned), stream) != cudaSuccess)
    return Status::Fail("GDN storage counters");
  uint16_t* weights[] = {qkv, z, output};
  unsigned* buffers[3];
  auto* next = counts + 64;
  for (int i = 0; i < 3; ++i) {
    buffers[i] = next;
    next += groups[i] * (worst / sizeof(unsigned));
    Store<<<groups[i] / 8, 256, 0, stream>>>(
        reinterpret_cast<const uint4*>(weights[i]), buffers[i], groups[i],
        i == 2 ? 512 : 256, counts + i);
    if (cudaGetLastError() != cudaSuccess)
      return Status::Fail("GDN storage launch");
  }

  unsigned extra[3];
  if (cudaMemcpyAsync(extra, counts, sizeof(extra), cudaMemcpyDeviceToHost,
                      stream) != cudaSuccess ||
      cudaStreamSynchronize(stream) != cudaSuccess)
    return Status::Fail("GDN storage sizing");
  size_t sizes[3];
  for (int i = 0; i < 3; ++i) {
    if (extra[i] > static_cast<unsigned>(groups[i]))
      return Status::Fail("GDN storage bounds");
    sizes[i] = groups[i] * (sizeof(unsigned) + sizeof(Body)) + extra[i] * 128;
    if (sizes[i] >= static_cast<size_t>(groups[i]) * 512) return {};
  }
  for (int i = 0; i < 3; ++i) {
    if (cudaMemcpyAsync(weights[i], buffers[i], sizes[i],
                        cudaMemcpyDeviceToDevice, stream) != cudaSuccess)
      return Status::Fail("GDN storage copy");
  }
  stored_bytes = sizes[0] + sizes[1] + sizes[2];
  return {};
}

bool DownAndRestore(const uint16_t* x, const uint16_t* w, uint16_t* down,
                    int rows, const RestoreJob& job, cudaStream_t stream) {
  if (rows < 128 || rows > 8192 || !ValidInput(x) || !ValidInput(w) ||
      !ValidInput(down) || !ValidInput(job.qkv) || !ValidInput(job.z) ||
      !ValidInput(job.out) || !ValidInput(job.dense_qkv) ||
      !ValidInput(job.dense_z_out) || job.dense_qkv == job.dense_z_out)
    return false;
  const int tiles = (rows + kSide - 1) / kSide;
  DownRestoreGrid<<<2 * tiles + kRestoreBlocks, kThreads, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), reinterpret_cast<const Pack*>(w),
      reinterpret_cast<__nv_bfloat16*>(down), rows, tiles, job);
  return cudaGetLastError() == cudaSuccess;
}

bool Expand(const uint16_t* stored, uint16_t* dense, int n, int k,
            cudaStream_t stream) {
  if (!ValidInput(stored) || !ValidInput(dense) || stored == dense ||
      !((k == 2048 && (n == 8192 || n == 4096)) || (k == 4096 && n == 2048)))
    return false;
  const int groups = n * k / 256;
  Restore<<<groups / 8, 256, 0, stream>>>(
      reinterpret_cast<const unsigned*>(stored),
      reinterpret_cast<uint4*>(dense), groups, k / 8);
  return cudaGetLastError() == cudaSuccess;
}

bool InputRow(const uint16_t* x, const uint16_t* qkv_w, const uint16_t* z_w,
              const uint16_t* a_w, const uint16_t* b_w, uint16_t* qkv,
              uint16_t* z, uint16_t* a, uint16_t* b, cudaStream_t stream) {
  if (!ValidInput(x) || !ValidInput(qkv_w) || !ValidInput(z_w) ||
      !ValidInput(a_w) || !ValidInput(b_w) || !qkv || !z || !a || !b)
    return false;
  Input<<<2 + (8192 + 4096) / 32, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), Pair(qkv_w, qkv), Pair(z_w, z),
      Pair(a_w, a), Pair(b_w, b));
  return cudaGetLastError() == cudaSuccess;
}

bool OutputRow(const uint16_t* x, const uint16_t* w, uint16_t* y,
               cudaStream_t stream) {
  if (!ValidInput(x) || !ValidInput(w) || !y) return false;
  Output<<<2048 / 32, 32, 0, stream>>>(
      reinterpret_cast<const Pack*>(x), reinterpret_cast<const unsigned*>(w),
      reinterpret_cast<__nv_bfloat16*>(y));
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace gdn_storage
