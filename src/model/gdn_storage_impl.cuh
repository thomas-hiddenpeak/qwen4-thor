// Included in q4t::model by ordered_projection.cu. Each group spans
// 32 output rows at the same eight input channels. Besides the header,
// all groups have a 384-byte body. Only groups outside the four-bit
// exponent window need an additional 128-byte plane.
namespace gdn_storage {
namespace {

constexpr unsigned kRaw = 0x80000000u;
struct alignas(16) Body {
  uint2 low[32];
  unsigned high[32];
};
static_assert(sizeof(Body) == 384);

// One warp, eight adjacent BF16 values per lane. HC down uses the same
// encoding with a different mapping of channels to lanes.
__device__ __forceinline__ void StoreGroup(
    uint4 raw, unsigned* table, int groups, int group, int lane,
    unsigned* extra, int capacity) {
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
    // offset. Count even the excess groups. The consumer checks the
    // final count before touching any part of this matrix's table.
    unsigned index = lane == 0 ? atomicAdd(extra, 1u) : 0;
    index = __shfl_sync(0xffffffffu, index, 0);
    if (index >= static_cast<unsigned>(capacity)) return;
    desc = kRaw | index;
    data = {raw.x, raw.y, raw.z};
    reinterpret_cast<unsigned*>(body + groups)[index * 32 + lane] = raw.w;
  }
  if (lane == 0) table[group] = desc;
  body[group].low[lane] = make_uint2(data.x, data.y);
  body[group].high[lane] = data.z;
}

__global__ void Store(const uint4* input, unsigned* table, int groups,
                      int packs, unsigned* extra, int capacity) {
  const int group = blockIdx.x * 8 + threadIdx.x / 32;
  const int lane = threadIdx.x % 32;
  // Load 32 x 64 BF16 with consecutive eight-pack row fragments,
  // then let each warp choose the exponent window for one column.
  __shared__ uint4 tile[8][33];
  const int column = threadIdx.x % 8;
  const int row = (group / packs) * 32 + threadIdx.x / 8;
  tile[column][threadIdx.x / 8] =
      input[row * packs + (blockIdx.x * 8) % packs + column];
  __syncthreads();
  const uint4 raw = tile[threadIdx.x / 32][lane];
  StoreGroup(raw, table, groups, group, lane, extra, capacity);
}

__device__ __forceinline__ uint4 Decode(uint2 low, unsigned high,
                                        unsigned desc, const unsigned* tail,
                                        int lane) {
  if (desc & kRaw)
    return {low.x, low.y, high, tail[(desc ^ kRaw) * 32 + lane]};
  return vocab::Decode({low.x, low.y, high}, desc);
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

template <bool Compact>
__global__ void Input(const Pack* x, Projection qkv, Projection z,
                      Projection a, Projection b, const unsigned* counts,
                      const Pack* raw_qkv, const Pack* raw_z) {
  const int block = blockIdx.x;
  const bool first = block < 2 + 8192 / 32;
  const int warp = block - 2 - (first ? 0 : 8192 / 32);
  if (block >= 2) {
    const Projection p = first ? qkv : z;
    const int groups = first ? kQkvGroups : kZGroups;
    // All lanes own one matrix. The stream orders both stores before
    // this launch, including the counters on the overflow path.
    if (!Compact || counts[first ? 0 : 1] <=
                        static_cast<unsigned>(groups / kTailRatio)) {
      p.output[warp * 32 + threadIdx.x] =
          Dot<256, 2>(x, reinterpret_cast<const unsigned*>(p.weights),
                      groups, warp);
      return;
    }
  }
  Projection dense = block == 0 ? a : b;
  if constexpr (Compact) {
    if (block >= 2) {
      dense = first ? qkv : z;
      dense.weights = (first ? raw_qkv : raw_z) + warp * 32 * 256;
      dense.output += warp * 32;
    }
  }
  dense.output[threadIdx.x] = WideDot(x, dense.weights, 256);
}

constexpr size_t kZOffset = kHeader + kQkvGroups * kGroup;
static_assert(kZOffset % 256 == 0 && kCompactQ % 256 == 0);
static_assert(kGroup == sizeof(unsigned) + sizeof(Body) + 32 * sizeof(unsigned));
static_assert(kCompactGroup == sizeof(unsigned) + sizeof(Body) +
                                   32 * sizeof(unsigned) / kTailRatio);

}  // namespace

bool Build(View view, const uint16_t* qkv, const uint16_t* z,
           cudaStream_t stream) {
  if (!view.Valid() || !ValidInput(qkv) || !ValidInput(z)) return false;
  const int ratio = view.Compact() ? kTailRatio : 1;
  auto* base = view.qkv.data();
  auto* table_z = view.Compact() ? view.z.data() : base + kZOffset;
  auto* counts = reinterpret_cast<unsigned*>(base);
  if (cudaMemsetAsync(counts, 0, 2 * sizeof(unsigned), stream) != cudaSuccess)
    return false;
  Store<<<kQkvGroups / 8, 256, 0, stream>>>(
      reinterpret_cast<const uint4*>(qkv),
      reinterpret_cast<unsigned*>(base + kHeader), kQkvGroups, 256, counts,
      kQkvGroups / ratio);
  if (cudaGetLastError() != cudaSuccess) return false;
  Store<<<kZGroups / 8, 256, 0, stream>>>(
      reinterpret_cast<const uint4*>(z),
      reinterpret_cast<unsigned*>(table_z), kZGroups, 256, counts + 1,
      kZGroups / ratio);
  return cudaGetLastError() == cudaSuccess;
}

bool InputRow(const uint16_t* x, View view, const uint16_t* a_w,
              const uint16_t* b_w, uint16_t* qkv, uint16_t* z, uint16_t* a,
              uint16_t* b, cudaStream_t stream, const uint16_t* raw_qkv,
              const uint16_t* raw_z) {
  if (!view.Valid() || !ValidInput(x) || !ValidInput(a_w) || !ValidInput(b_w) ||
      !qkv || !z || !a || !b)
    return false;
  const auto* base = view.qkv.data();
  const auto launch = [&]<bool Compact>() {
    const auto* table_z = Compact ? view.z.data() : base + kZOffset;
    Input<Compact><<<2 + (8192 + 4096) / 32, 32, 0, stream>>>(
        reinterpret_cast<const Pack*>(x),
        Pair(reinterpret_cast<const uint16_t*>(base + kHeader), qkv),
        Pair(reinterpret_cast<const uint16_t*>(table_z), z),
        Pair(a_w, a), Pair(b_w, b), reinterpret_cast<const unsigned*>(base),
        reinterpret_cast<const Pack*>(raw_qkv),
        reinterpret_cast<const Pack*>(raw_z));
  };
  if (!view.Compact()) {
    launch.operator()<false>();
  } else if (ValidInput(raw_qkv) && ValidInput(raw_z)) {
    launch.operator()<true>();
  } else {
    return false;
  }
  return cudaGetLastError() == cudaSuccess;
}

}  // namespace gdn_storage
