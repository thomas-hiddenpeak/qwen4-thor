// Included beside SparseAttentionKernel. With many independent rows, keep
// the entire recurrence in a single CTA. Iteration i scores chunk i while
// consuming the probabilities and V of chunk i-1. Only K gets a head start.
__global__ void QsaPrefillPipeline(const u16* queries, const u16* cache,
                                   const int* pages, const int* selected,
                                   const int* counts, u16* out, const u16* gate,
                                   const int* sequence, size_t kv_stride,
                                   int page_stride) {
  constexpr int kStride = qsa_row::kStride;
  __shared__ __align__(16) u16 q[8][kStride];
  __shared__ __align__(16) u16 keys[2][16][kStride];
  __shared__ __align__(16) u16 values[2][16][kStride];
  __shared__ int slots[kMaxTopk];
  __shared__ float scores[8][16];
  __shared__ float probabilities[8][16];
  __shared__ u16 weights[8][16];
  __shared__ float alpha[8], denominator[8];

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
  *reinterpret_cast<uint4*>(&q[warp][lane * 8]) =
      *reinterpret_cast<const uint4*>(queries + (head + warp) * 256 + lane * 8);
  if (tid < 8) denominator[tid] = 0.f;
  __syncthreads();

  // All threads commit one group per stage. The drain issues V only.
  auto stage = [&](int index) {
    const int slot = index & 1;
#pragma unroll
    for (int i = 0; i < 16; i += 8) {
      const int row = i + warp;
      const int key = index * 16 + row;
      const int value = key - 16;
      if (index < chunks) {
        auto* dst = &keys[slot][row][lane * 8];
        if (key < count) {
          const size_t pos = static_cast<size_t>(slots[key]) * 2 + blockIdx.y;
          CpAsync16(dst, kv + pos * 512 + lane * 8);
        } else {
          *reinterpret_cast<uint4*>(dst) = {};
        }
      }
      if (index > 0) {
        auto* dst = &values[slot][row][lane * 8];
        if (value < count) {
          const size_t pos = static_cast<size_t>(slots[value]) * 2 + blockIdx.y;
          CpAsync16(dst, kv + pos * 512 + 256 + lane * 8);
        } else {
          *reinterpret_cast<uint4*>(dst) = {};
        }
      }
    }
    CpAsyncCommit();
  };

  float maximum = -1e30f;
  float sum = 0;
  float acc[4][4] = {};
  if (chunks) stage(0);
  for (int index = 0; index <= chunks; ++index) {
    if (index < chunks) {
      stage(index + 1);
      CpAsyncWait<1>();
    } else {
      CpAsyncWait<0>();
    }
    // Publish the staged K,V and the preceding iteration's probabilities.
    __syncthreads();
    const int slot = index & 1;
    if (warp < 2 && index < chunks) {
      float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
#pragma unroll
      for (int k = 0; k < 256; k += 16) {
        const auto* a = reinterpret_cast<const uint32_t*>(&q[group][k + pair]);
        const auto* b = reinterpret_cast<const uint32_t*>(
            &keys[slot][8 * warp + group][k + pair]);
        MmaBf16(c0, c1, c2, c3, a[0], 0, a[4], 0, b[0], b[4]);
      }
      scores[group][warp * 8 + pair] = c0 * 0.0625f;
      scores[group][warp * 8 + pair + 1] = c1 * 0.0625f;
    } else if (warp >= 2 && warp < 6 && index) {
      // V^T times P, still reducing the same set of 16 positions in order.
      const u16* b = &weights[group][pair];
      const auto b0 = qsa_row::Pair(b, 1);
      const auto b1 = qsa_row::Pair(b + 8, 1);
      const float even = alpha[pair];
      const float odd = alpha[pair + 1];
#pragma unroll
      for (int j = 0; j < 4; ++j) {
        const int dim = (warp - 2 + 4 * j) * 16 + group;
        auto packed = [&](int p, int d) {
          return uint32_t{values[slot][p][d]} |
                 (uint32_t{values[slot][p + 1][d]} << 16);
        };
        float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
        MmaBf16(c0, c1, c2, c3, packed(pair, dim), packed(pair, dim + 8),
                packed(pair + 8, dim), packed(pair + 8, dim + 8), b0, b1);
        acc[j][0] = acc[j][0] * even + c0;
        acc[j][1] = acc[j][1] * odd + c1;
        acc[j][2] = acc[j][2] * even + c2;
        acc[j][3] = acc[j][3] * odd + c3;
      }
    } else if (warp == 6 && lane < 8 && index) {
      sum = __fmul_rn(sum, alpha[lane]);
#pragma unroll
      for (int j = 0; j < 16; ++j) sum = __fadd_rn(sum, probabilities[lane][j]);
      if (index == chunks) denominator[lane] = sum;
    }

    // Finish all consumers before reusing either the probabilities or
    // the old K,V slot. Half a warp now owns one complete probability row.
    __syncthreads();
    if (index < chunks && tid < 128) {
      const int h = tid / 16;
      const int col = tid % 16;
      const bool active = index * 16 + col < count;
      const float score = scores[h][col];
      const float old = maximum;
      if (active) maximum = fmaxf(old, score);
#pragma unroll
      for (int mask = 8; mask; mask >>= 1)
        maximum = fmaxf(maximum, __shfl_xor_sync(0xffffffffu, maximum, mask));
      if (col == 0) alpha[h] = expf(old - maximum);
      const float p = active ? expf(score - maximum) : 0.f;
      probabilities[h][col] = p;
      weights[h][col] = FloatToBf16(p);
    }
  }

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
