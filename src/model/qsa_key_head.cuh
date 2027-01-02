// One warp forms all 16x8 scores with K as the left operand. Its two
// columns are independent query heads. Preserve both the order of the
// selected positions and the order of the sixteen channel fragments.
namespace key_head {

struct alignas(16) Tile {
  u16 data[16][qsa_row::kStride];

  template <bool Transpose>
  __device__ __forceinline__ uint4 Load(int start) const {
    const int lane = threadIdx.x % 32;
    const int row = Transpose ? (lane & 7) + (lane >> 4) * 8 : lane % 16;
    const int col = Transpose ? lane & 8 : (lane >> 4) * 8;
    const unsigned ptr = __cvta_generic_to_shared(&data[row][start + col]);
    uint4 f;
    if constexpr (Transpose) {
      asm volatile(
          "ldmatrix.sync.aligned.m8n8.x4.trans.shared.b16 "
          "{%0,%1,%2,%3}, [%4];"
          : "=r"(f.x), "=r"(f.y), "=r"(f.z), "=r"(f.w)
          : "r"(ptr)
          : "memory");
    } else {
      asm volatile(
          "ldmatrix.sync.aligned.m8n8.x4.shared.b16 "
          "{%0,%1,%2,%3}, [%4];"
          : "=r"(f.x), "=r"(f.y), "=r"(f.z), "=r"(f.w)
          : "r"(ptr)
          : "memory");
    }
    return f;
  }
};

struct alignas(16) Step {
  float probabilities[8][16];
  u16 weights[8][16];
  float alpha[8];
};

__global__ void Attention(const u16* queries, const u16* cache,
                          const int* pages, const int* selected,
                          const int* counts, u16* out, const u16* gate,
                          const int* sequence, size_t kv_stride,
                          int page_stride) {
  __shared__ Tile keys[2], values[2];
  __shared__ Step steps[2];
  __shared__ int slots[kMaxTopk];
  __shared__ float denominator[8];
  const int t = blockIdx.x;
  const int id = sequence ? sequence[t] : 0;
  const int head = t * 16 + blockIdx.y * 8;
  const int tid = threadIdx.x;
  const int warp = tid / 32;
  const int lane = tid % 32;
  const int group = lane / 4;
  const int pair = (lane % 4) * 2;
  const int count = counts[t];
  const int chunks = (count + 15) / 16;
  const int* table = pages + static_cast<size_t>(id) * page_stride;
  const u16* kv = cache + static_cast<size_t>(id) * kv_stride;
  for (int i = tid; i < count; i += 256) {
    const int p = max(0, selected[t * kMaxTopk + i]);
    slots[i] = table[p] * kKvPageSize + p % kKvPageSize;
  }
  uint2 query[16];
  if (warp == 0) {
#pragma unroll
    for (int k = 0; k < 16; ++k) {
      const u16* src = queries + (head + group) * 256 + k * 16 + pair;
      query[k] = make_uint2(qsa_row::Pair(src, 1), qsa_row::Pair(src + 8, 1));
    }
  }
  __syncthreads();

  // Each warp gathers two positions. Retain the page lookup for V until
  // the next step. A partial final chunk must not read any stale lanes.
  int previous[2] = {};
  auto stage = [&](int i) {
    const int slot = i & 1;
#pragma unroll
    for (int r = 0; r < 2; ++r) {
      const int row = warp + r * 8;
      const int index = i * 16 + row;
      if (i > 0) {
        auto* dst = &values[slot].data[row][lane * 8];
        if (index - 16 < count) {
          const size_t pos = static_cast<size_t>(previous[r]) * 2 + blockIdx.y;
          CpAsync16(dst, kv + pos * 512 + 256 + lane * 8);
        } else {
          *reinterpret_cast<uint4*>(dst) = {};
        }
      }
      if (i < chunks) {
        auto* dst = &keys[slot].data[row][lane * 8];
        if (index < count) {
          previous[r] = slots[index];
          const size_t pos = static_cast<size_t>(previous[r]) * 2 + blockIdx.y;
          CpAsync16(dst, kv + pos * 512 + lane * 8);
        } else {
          *reinterpret_cast<uint4*>(dst) = {};
        }
      }
    }
    CpAsyncCommit();
  };

  float maximum[2] = {-1e30f, -1e30f};
  float sum = 0;
  float acc[4][4] = {};
  if (chunks) stage(0);
  for (int i = 0; i <= chunks; ++i) {
    CpAsyncWait<0>();
    // Publish both the gathered tiles and the previous probabilities.
    // The other tile has no readers left when the next copy starts.
    __syncthreads();
    if (i < chunks) stage(i + 1);
    const int slot = i & 1;
    const Step& prev = steps[slot ^ 1];
    if (warp == 0 && i < chunks) {
      float c[4] = {};
#pragma unroll
      for (int k = 0; k < 16; ++k) {
        const uint4 a = keys[slot].Load<false>(16 * k);
        MmaBf16(c[0], c[1], c[2], c[3], a.x, a.y, a.z, a.w, query[k].x,
                query[k].y);
      }
      Step& next = steps[slot];
      const int remaining = count - 16 * i;
#pragma unroll
      for (int h = 0; h < 2; ++h) {
        const float old = maximum[h];
        const float a = c[h] * 0.0625f;
        const float b = c[h + 2] * 0.0625f;
        // The first XOR level (positions eight apart) is now local.
        float mx = fmaxf(group < remaining ? fmaxf(old, a) : old,
                         group + 8 < remaining ? fmaxf(old, b) : old);
#pragma unroll
        for (int bit = 16; bit >= 4; bit >>= 1)
          mx = fmaxf(mx, __shfl_xor_sync(0xffffffffu, mx, bit));
        maximum[h] = mx;
        const int col = pair + h;
        if (group == 0) next.alpha[col] = expf(old - mx);
        const float p = group < remaining ? expf(a - mx) : 0.f;
        const float q = group + 8 < remaining ? expf(b - mx) : 0.f;
        next.probabilities[col][group] = p;
        next.probabilities[col][group + 8] = q;
        next.weights[col][group] = FloatToBf16(p);
        next.weights[col][group + 8] = FloatToBf16(q);
      }
    } else if (warp == 1 && lane < 8 && i) {
      sum = __fmul_rn(sum, prev.alpha[lane]);
#pragma unroll
      for (int j = 0; j < 16; ++j)
        sum = __fadd_rn(sum, prev.probabilities[lane][j]);
    } else if (warp >= 2 && warp < 6 && i) {
      const u16* b = &prev.weights[group][pair];
      const auto b0 = qsa_row::Pair(b, 1);
      const auto b1 = qsa_row::Pair(b + 8, 1);
      const float even = prev.alpha[pair];
      const float odd = prev.alpha[pair + 1];
#pragma unroll
      for (int j = 0; j < 4; ++j) {
        const uint4 a = values[slot].Load<true>((warp - 2 + 4 * j) * 16);
        float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
        MmaBf16(c0, c1, c2, c3, a.x, a.y, a.z, a.w, b0, b1);
        acc[j][0] = acc[j][0] * even + c0;
        acc[j][1] = acc[j][1] * odd + c1;
        acc[j][2] = acc[j][2] * even + c2;
        acc[j][3] = acc[j][3] * odd + c3;
      }
    }
  }
  if (warp == 1 && lane < 8) denominator[lane] = sum;
  __syncthreads();
  if (warp >= 2 && warp < 6) {
#pragma unroll
    for (int j = 0; j < 4; ++j) {
      const int dim = (warp - 2 + 4 * j) * 16 + group;
#pragma unroll
      for (int k = 0; k < 4; ++k) {
        const int h = pair + (k & 1);
        const int offset = (head + h) * 256 + dim + (k / 2) * 8;
        const float s = denominator[h];
        const float v = s > 0.f ? acc[j][k] / s : acc[j][k];
        const float g = 1.f / (1.f + expf(-Bf16ToFloat(gate[offset])));
        out[offset] = FloatToBf16(Bf16ToFloat(FloatToBf16(v)) * g);
      }
    }
  }
}
}  // namespace key_head
