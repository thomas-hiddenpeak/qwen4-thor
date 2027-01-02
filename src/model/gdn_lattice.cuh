// Read-only study of how many repairs an oracle could avoid on actual
// operands. No change to any outputs, masks or compute policy.
#pragma once

#include "gdn_pair_screen.cuh"

namespace q4t::model::gdn_pair {

struct LatticeStats {
  unsigned dots, selected, raw, invalid, changed;
  unsigned half, residual, grid, split, misses, witness;
  Mask rounded, off_grid, separated;
};

// Nonzero values used here must have a normal representation and an
// unbiased exponent in [-48,48]. The smallest nonzero exact product or
// cancellation residue is then at least 2^-110. The sum cannot overflow.
__device__ inline int LatticeExponent(__nv_bfloat16 value) {
  const int v = __bfloat16_as_ushort(value) & 0x7fff;
  if (!v) return 256;
  return (v >> 7) - 127 - 7 + __ffs(128 | (v & 127)) - 1;
}

__device__ inline int Scale(float x) {
  return ((__float_as_uint(x) >> 23) & 255) - 127;
}

__device__ inline bool Covers(float center, double error) {
  const float r = __double2float_ru(1.25 * error);
  const auto lo = __float2bfloat16_rn(__fsub_rd(center, r));
  const auto hi = __float2bfloat16_rn(__fadd_ru(center, r));
  return isfinite(r) && r >= 0x1p-126f &&
         __bfloat16_as_ushort(lo) == __bfloat16_as_ushort(hi);
}

// One thread per sampled output, replaying the full ordered trajectory.
// At a fixed spacing Q at least as coarse as every addition's output
// spacing, an off-grid term can cost Q/2 at most. Aligned terms after it
// can round only at successively coarser spacings until the next off-grid
// term. The geometric series including the initial step costs at most Q.
__global__ void Lattice(const Pack* x, const Pack* qkv, const Pack* z,
                        const uint16_t* strict, const uint16_t* gate,
                        const Mask* flags, const float4* trace, int rows,
                        LatticeStats* stats) {
  const int first = blockIdx.y * kSide;
  const int row = first + TraceRow(blockIdx.y, min(kSide, rows - first));
  const int col = blockIdx.x * blockDim.x + threadIdx.x;
  const bool is_z = col >= kQkv;
  const Pack* a = x + row * kPacks;
  const Pack* b = is_z ? z + (col - kQkv) * kPacks : qkv + col * kPacks;
  const auto target = is_z ? gate[row * kZ + col - kQkv]
                           : strict[row * kQkv + col];
  const auto sample = trace[blockIdx.y * kOutputs + col];
  const bool selected = (flags[(col / 64) * rows + row] >> (col % 64)) & 1;
  const bool raw = __bfloat16_as_ushort(__float2bfloat16_rn(sample.x)) != target;
  bool bad = !isfinite(sample.x) || !isfinite(sample.z) ||
             sample.w != float(selected);
  float acc = 0, peak = 0, ax = 0, bw = 0;
  double ref = 0, mass = 0, all = 0, rounded = 0;
  int inexact = 0;
#pragma unroll 1
  for (int k = 0; k < kPacks; ++k) {
    const Pack left = a[k];
    const Pack right = b[k];
#pragma unroll
    for (int i = 0; i < 8; ++i) {
      const float l = __bfloat162float(left.v[i]);
      const float r = __bfloat162float(right.v[i]);
      bad |= (l != 0 && abs(Scale(l)) > 48) ||
             (r != 0 && abs(Scale(r)) > 48);
      ax = fmaxf(ax, fabsf(l));
      bw = fmaxf(bw, fabsf(r));
      const float p = __fmul_rn(l, r);
      const float next = __fmaf_rn(l, r, acc);
      // Knuth TwoSum with explicit RN operations, including cancellation.
      const float v = __fsub_rn(next, acc);
      const float residue = __fadd_rn(
          __fsub_rn(acc, __fsub_rn(next, v)), __fsub_rn(p, v));
      const double half = __uint_as_float(__float_as_uint(next) & 0x7f800000u)
                          * 0x1p-24;
      bad |= fabs(double(residue)) > half;
      inexact += residue != 0;
      all = __dadd_ru(all, half);
      if (residue != 0) rounded = __dadd_ru(rounded, half);
      peak = fmaxf(peak, fabsf(next));
      acc = next;
      ref = __dadd_rn(ref, double(p));
      mass = __dadd_ru(mass, fabs(double(p)));
    }
  }
  const int q = Scale(peak) - 23;
  const double unit = ldexp(1.0, q);
  // Five splits close to the ratio of the largest operands. An exact
  // product below spacing q must have at least one deficient operand.
  const int pivot = (q + Scale(ax) - Scale(bw)) >> 1;
  int deficient[5] = {};
  int off = 0;
#pragma unroll 1
  for (int k = 0; k < kPacks; ++k) {
    const Pack left = a[k];
    const Pack right = b[k];
#pragma unroll
    for (int i = 0; i < 8; ++i) {
      const int u = LatticeExponent(left.v[i]);
      const int v = LatticeExponent(right.v[i]);
      off += u + v < q;
#pragma unroll
      for (int j = 0; j < 5; ++j) {
        const int t = pivot + j - 2;
        deficient[j] += int(u < t) + int(v < q - t);
      }
    }
  }
  int split = kInputs;
#pragma unroll
  for (int j = 0; j < 5; ++j) split = min(split, deficient[j]);
  // Twice the FP64 unit roundoff per addition covers reference error.
  const double slack = mass * 0x1p-41;
  const double center = __dadd_ru(fabs(double(sample.x) - ref), slack);
  const double delta = fabs(double(acc) - ref);
  bad |= !isfinite(acc) || !isfinite(ref) || split < off ||
         delta > __dadd_ru(rounded, slack) ||
         delta > __dadd_ru(off * unit, slack);
  const bool half_ok = Covers(sample.x, __dadd_ru(center, all));
  const bool residual_ok = Covers(sample.x, __dadd_ru(center, rounded));
  const bool grid_ok = Covers(sample.x, __dadd_ru(center, off * unit));
  const bool split_ok = Covers(sample.x, __dadd_ru(center, split * unit));
  const bool miss = raw && (half_ok || residual_ok || grid_ok || split_ok);
  auto* s = stats + int(is_z);
  atomicAdd(&s->dots, 1);
  atomicAdd(&s->selected, unsigned(selected));
  atomicAdd(&s->raw, unsigned(raw));
  atomicAdd(&s->invalid, unsigned(bad || (raw && !selected)));
  atomicAdd(&s->changed,
            unsigned(__bfloat16_as_ushort(__float2bfloat16_rn(acc)) != target));
  atomicAdd(&s->half, unsigned(selected && half_ok));
  atomicAdd(&s->residual, unsigned(selected && residual_ok));
  atomicAdd(&s->grid, unsigned(selected && grid_ok));
  atomicAdd(&s->split, unsigned(selected && split_ok));
  atomicAdd(&s->misses, unsigned(miss));
  atomicAdd(&s->rounded, Mask(inexact));
  atomicAdd(&s->off_grid, Mask(off));
  atomicAdd(&s->separated, Mask(split));
  if (rows == 4074 && row == 3240 && col == 3232)
    s->witness = 4u | (unsigned(selected) << 1) | unsigned(raw);
}

}  // namespace q4t::model::gdn_pair
