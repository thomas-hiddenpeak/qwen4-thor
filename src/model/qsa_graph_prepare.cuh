// One-token graph only. The main and index heads have different block
// reduction orders, so give each its original block size.
__global__ void PrepareMain35(
    const u16* qg, const u16* k, const u16* v, const u16* q_norm,
    const u16* k_norm, u16* q, u16* gate, u16* kv, const int* pages,
    const int* positions, const int* rope, const int* sequence,
    size_t kv_stride, int max_len, int rot_d, float theta, float eps) {
  __shared__ u16 normalized[256];
  const int h = blockIdx.x;
  const int d = threadIdx.x;
  const int p = positions[0];
  const size_t seq = sequence[0];
  const bool query = h < 16;
  const u16* source = query ? qg + h * 512 : k + (h - 16) * 256;
  const float x = Bf16ToFloat(source[d]);
  const float w = Bf16ToFloat((query ? q_norm : k_norm)[d]);
  const float scale = rsqrtf(BlockSum(x * x) / 256 + eps);
  const u16 rounded = FloatToBf16(x * scale * (1.f + w));
  normalized[d] = rounded;
  u16* dst;
  if (query) {
    dst = q + h * 256;
    gate[h * 256 + d] = source[256 + d];
  } else {
    const size_t slot =
        pages[seq * max_len + p] * kKvPageSize + p % kKvPageSize;
    dst = kv + seq * kv_stride + (slot * 2 + h - 16) * 512;
    dst[d + 256] = v[(h - 16) * 256 + d];
  }
  __syncthreads();
  const int half = rot_d / 2;
  if (d < half) {
    const float pos = float(rope[(seq * 3 + d % 3) * max_len + p]);
    const float a = Bf16ToFloat(normalized[d]);
    const float b = Bf16ToFloat(normalized[d + half]);
    const float angle = pos * powf(theta, -2.f * d / rot_d);
    const float c = cosf(angle), s = sinf(angle);
    dst[d] = FloatToBf16(a * c - b * s);
    dst[d + half] = FloatToBf16(a * s + b * c);
  } else if (d >= 2 * half) {
    dst[d] = rounded;
  }
}

// The current raw row is complete before this CTA can pool it. Other
// rows of the group were written by earlier launches on the same stream.
// Prefill keeps the separate cross-CTA publication boundary.
__global__ void PrepareIndex35(
    u16* iq, const u16* ik, const u16* iq_norm, const u16* ik_norm,
    u16* raw, u16* comp, const int* positions, const int* rope,
    const int* sequence, IndexerSequenceStride stride, int max_len, int rot_d,
    float theta, float eps) {
  if (blockIdx.x < 4) {
    IndexerQueryNormRope(iq, iq_norm, positions, rope, max_len, 4, 128,
                         rot_d, theta, eps, sequence, 3 * max_len);
    return;
  }
  const int d = threadIdx.x;
  const size_t base = stride.Offset(sequence[0]);
  raw[base + size_t(positions[0]) * 128 + d] = ik[d];
  __syncthreads();
  BuildCompressedKey(ik_norm, raw, comp, positions, rope, 1, max_len, 128, 4,
                     theta, eps, sequence, stride, max_len * 3, 0);
}

struct alignas(16) IndexPack {
  u16 x[8];
};

__device__ __forceinline__ IndexPack IndexLoad(const u16* p) {
  if (reinterpret_cast<uintptr_t>(p) % alignof(IndexPack) == 0)
    return *reinterpret_cast<const IndexPack*>(p);
  IndexPack pack;
#pragma unroll
  for (int i = 0; i < 8; ++i) pack.x[i] = p[i];
  return pack;
}

// The short path has one serial dot per head. The long path has one
// lane per channel modulo 32 and must preserve the original shuffle tree.
template <bool Long>
__global__ void IndexScores35(
    const u16* iq, const u16* ck, f32* scores, const int* positions,
    const int* sequence, IndexerSequenceStride stride, int extent, int hd) {
  const int tid = blockIdx.x * blockDim.x + threadIdx.x;
  const int lane = tid % 32;
  const int group = tid / (Long ? 32 : 4);
  if (group >= extent) return;
  const bool visible = group < (positions[0] + 1) / 4;
  const u16* keys = ck + stride.Offset(sequence[0]);
  const float inv = 1.f / sqrtf(float(hd));
  float sum = 0;
  if constexpr (Long) {
    if (visible) {
      float key[4];
#pragma unroll
      for (int i = 0; i < 4; ++i)
        key[i] = Bf16ToFloat(keys[group * 128 + 32 * i + lane]);
#pragma unroll
      for (int h = 0; h < 4; ++h) {
        float dot = 0;
#pragma unroll
        for (int i = 0; i < 4; ++i)
          dot += Bf16ToFloat(iq[h * 128 + 32 * i + lane]) * key[i];
#pragma unroll
        for (int off = 16; off; off >>= 1)
          dot += __shfl_down_sync(0xffffffffu, dot, off);
        if (!lane) sum += fmaxf(dot, 0.f);
      }
    }
    if (!lane) scores[group] = visible ? sum * inv : -1e30f;
  } else {
    const int head = lane % 4;
    float dot = 0.f;
    if (visible) {
#pragma unroll 4
      for (int d = 0; d < 128; d += 8) {
        const IndexPack q = IndexLoad(iq + head * 128 + d);
        const IndexPack k = IndexLoad(keys + group * 128 + d);
#pragma unroll
        for (int i = 0; i < 8; ++i)
          dot += Bf16ToFloat(q.x[i]) * Bf16ToFloat(k.x[i]);
      }
    }
    const float positive = fmaxf(dot, 0.f);
#pragma unroll
    for (int h = 0; h < 4; ++h)
      sum += __shfl_sync(0xffffffffu, positive, h, 4);
    if (!head) scores[group] = visible ? sum * inv : -1e30f;
  }
}
