// Study path beside QsaPrefillPipeline for 35B. A stage barrier publishes
// K/V, the previous scores and the probabilities from two steps ago.
// Scores, softmax and ordered value accumulation run in independent warps.
__global__ void QsaStaggered(const u16* queries, const u16* cache,
                             const int* pages, const int* selected,
                             const int* counts, u16* out, const u16* gate,
                             const int* sequence, size_t kv_stride,
                             int page_stride) {
  constexpr int kStride = qsa_row::kStride;
  __shared__ __align__(16) u16 q[8][kStride];
  __shared__ __align__(16) u16 keys[2][16][kStride];
  __shared__ __align__(16) u16 values[2][16][kStride];
  __shared__ int slots[kMaxTopk];
  __shared__ float scores[2][8][16];
  __shared__ float probabilities[2][8][16];
  __shared__ u16 weights[2][8][16];
  __shared__ float alpha[2][8], denominator[8];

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

  // At step i read K for scoring chunk i and V for accumulating chunk
  // i-2. First and last steps may issue only one kind of copy.
  auto stage = [&](int index) {
    const int slot = index & 1;
#pragma unroll
    for (int i = 0; i < 16; i += 8) {
      const int row = i + warp;
      const int key = index * 16 + row;
      const int value = key - 32;
      if (index < chunks) {
        auto* dst = &keys[slot][row][lane * 8];
        if (key < count) {
          const size_t pos = static_cast<size_t>(slots[key]) * 2 + blockIdx.y;
          CpAsync16(dst, kv + pos * 512 + lane * 8);
        } else {
          *reinterpret_cast<uint4*>(dst) = {};
        }
      }
      if (index >= 2) {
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
  static_assert(kStride % 8 == 0);
  if (chunks) stage(0);
  for (int index = 0; index < chunks + 2; ++index) {
    CpAsyncWait<0>();
    __syncthreads();
    // The other K/V slot was consumed before this barrier. Do not begin
    // overwriting it before the slowest warp has finished reading it.
    if (index <= chunks) stage(index + 1);
    const int slot = index & 1;
    if (warp < 2 && index < chunks) {
      // Four 8x8 matrices. First the two halves of Q, then the two
      // halves of K. The upper eight query heads remain zero.
      float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
      const int row = lane & 7;
      const auto* src =
          (lane < 16 ? q[row] : keys[slot][warp * 8 + row]) + (lane & 8);
#pragma unroll
      for (int k = 0; k < 256; k += 16) {
        const unsigned ptr = __cvta_generic_to_shared(src + k);
        uint4 f;
        asm volatile(
            "ldmatrix.sync.aligned.m8n8.x4.shared.b16 "
            "{%0,%1,%2,%3}, [%4];"
            : "=r"(f.x), "=r"(f.y), "=r"(f.z), "=r"(f.w)
            : "r"(ptr)
            : "memory");
        MmaBf16(c0, c1, c2, c3, f.x, 0, f.y, 0, f.z, f.w);
      }
      scores[slot][group][warp * 8 + pair] = c0 * 0.0625f;
      scores[slot][group][warp * 8 + pair + 1] = c1 * 0.0625f;
    } else if (warp >= 2 && warp < 6 && index >= 2) {
      const u16* b = &weights[slot][group][pair];
      const auto b0 = qsa_row::Pair(b, 1);
      const auto b1 = qsa_row::Pair(b + 8, 1);
      const float even = alpha[slot][pair];
      const float odd = alpha[slot][pair + 1];
#pragma unroll
      for (int j = 0; j < 4; ++j) {
        // Transpose within each 8x8 matrix. Consecutive registers vary
        // the dimension by eight before varying the position by eight.
        const int base = (warp - 2 + 4 * j) * 16;
        const int pos = (lane & 7) + (lane >> 4) * 8;
        const unsigned ptr =
            __cvta_generic_to_shared(&values[slot][pos][base + (lane & 8)]);
        uint4 f;
        asm volatile(
            "ldmatrix.sync.aligned.m8n8.x4.trans.shared.b16 "
            "{%0,%1,%2,%3}, [%4];"
            : "=r"(f.x), "=r"(f.y), "=r"(f.z), "=r"(f.w)
            : "r"(ptr)
            : "memory");
        float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
        MmaBf16(c0, c1, c2, c3, f.x, f.y, f.z, f.w, b0, b1);
        acc[j][0] = acc[j][0] * even + c0;
        acc[j][1] = acc[j][1] * odd + c1;
        acc[j][2] = acc[j][2] * even + c2;
        acc[j][3] = acc[j][3] * odd + c3;
      }
    } else if (warp == 6 && lane < 8 && index >= 2) {
      sum = __fmul_rn(sum, alpha[slot][lane]);
#pragma unroll
      for (int j = 0; j < 16; ++j)
        sum = __fadd_rn(sum, probabilities[slot][lane][j]);
      if (index == chunks + 1) denominator[lane] = sum;
    } else if (warp == 7 && index > 0 && index <= chunks) {
      const int prior = slot ^ 1;
      const int col = lane % 4;
      const int left = count - (index - 1) * 16;
      float s[4], candidates[4];
#pragma unroll
      for (int j = 0; j < 4; ++j) {
        const int c = col + 4 * j;
        s[j] = scores[prior][group][c];
        candidates[j] = c < left ? fmaxf(maximum, s[j]) : maximum;
      }
      const float old = maximum;
      // The old XOR 8 and XOR 4 levels are local to this lane.
      maximum = fmaxf(fmaxf(candidates[0], candidates[2]),
                      fmaxf(candidates[1], candidates[3]));
#pragma unroll
      for (int mask = 2; mask; mask >>= 1)
        maximum = fmaxf(maximum, __shfl_xor_sync(0xffffffffu, maximum, mask));
      if (col == 0) alpha[prior][group] = expf(old - maximum);
#pragma unroll
      for (int j = 0; j < 4; ++j) {
        const int c = col + 4 * j;
        const float p = c < left ? expf(s[j] - maximum) : 0.f;
        probabilities[prior][group][c] = p;
        weights[prior][group][c] = FloatToBf16(p);
      }
    }
  }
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
