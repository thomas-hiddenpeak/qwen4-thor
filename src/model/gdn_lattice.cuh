// Read-only study of how many repairs an oracle could avoid on actual
// operands. No change to any outputs, masks or compute policy.
#pragma once

#include "gdn_pair_screen.cuh"

namespace q4t::model::gdn_pair {

struct LatticeStats {
  unsigned dots, selected, raw, invalid, changed;
  unsigned half, residual, grid, split, misses, witness;
  Mask rounded, off_grid, separated;
  unsigned local, independent, three, enclosed, escaped, faults;
  Mask products, split_terms, three_terms, enclosed_terms;
  unsigned rank1, rank2, rank3, live, perfect, old_bound, center_only;
  unsigned slips, unbounded, outside, errors;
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

// Partition the left operand's least-bit exponents at t-2, t, t+2.
// In each bin assume the smallest possible exponent for the left side.
// If the product can fall off the q grid, count it. A zero has exponent
// 256 and need not be counted, regardless of which side contains it.
__device__ inline bool ThreeCuts(int u, int v, int q, int t) {
  if (u == 256 || v == 256) return false;
  if (u < t - 2) return true;
  const int low = u < t ? t - 2 : (u < t + 2 ? t : t + 2);
  return low + v < q;
}

// One independent profile per vector and interval. Precompute the eighth,
// sixteenth and twenty-fourth smallest exponents. Zero sorts last.
struct Profile {
  int cut[3];
  float norm16, square;
};

__global__ void Profiles(const __nv_bfloat16* x, const __nv_bfloat16* qkv,
                         const __nv_bfloat16* z, Profile* profiles) {
  const int r = blockIdx.x / kIntervals;
  const int i = threadIdx.x;
  const int a = (blockIdx.x % kIntervals) * kInterval + i;
  const auto v = r < kQkv       ? qkv[r * kInputs + a]
                 : r < kOutputs ? z[(r - kQkv) * kInputs + a]
                                : x[(r - kOutputs) * kInputs + a];
  __shared__ int keys[kInterval];
  __shared__ float sums[kInterval / 16];
  constexpr int half = kInterval / 2;
  keys[i] = LatticeExponent(v);
  const float f = __bfloat162float(v);
  float part = __fmul_ru(f, f);
#pragma unroll
  for (int d = 8; d; d /= 2)
    part = __fadd_ru(part, __shfl_xor_sync(0xffffffffu, part, d, 16));
  if (i % 16 == 0) sums[i / 16] = part;
  __syncthreads();
  for (int n = 2; n <= kInterval; n *= 2) {
    for (int d = n / 2; d; d /= 2) {
      if (i < half) {
        const int l = i + i / d * d;
        const int low = min(keys[l], keys[l + d]);
        const int high = max(keys[l], keys[l + d]);
        keys[l] = (l & n) ? high : low;
        keys[l + d] = (l & n) ? low : high;
      }
      __syncthreads();
    }
  }
  if (i == 0) {
    float largest = 0, total = 0;
    for (float s : sums) {
      largest = fmaxf(largest, s);
      total = __fadd_ru(total, s);
    }
    profiles[blockIdx.x] = {{keys[7], keys[15], keys[23]},
                            __fsqrt_ru(largest), total};
  }
}

struct SegmentBounds {
  double local, independent, three, enclosed;
  unsigned products, split_terms, three_terms, enclosed_terms;
  bool invalid;
  float rank1, rank2, rank3, live, center;
  bool outside, errors;
};

// The four float bounds use input summaries and real MMA endpoints only.
// The sequential and FP64 replays below are controls for this diagnostic.
__device__ inline SegmentBounds Estimate(const Pack* a, const Pack* b,
                                         float expected, const Profile* x,
                                         const Profile* w, float area,
                                         const __nv_bfloat16* peaks) {
  constexpr int segment = 128;
  constexpr int packs = segment / 8;
  static_assert(kInputs % segment == 0 && packs % 2 == 0);
  SegmentBounds total{};
  static_assert(segment == kInterval);
  float xx_all = 0, yy_all = 0;
  for (int i = 0; i < kIntervals; ++i) {
    xx_all = __fadd_ru(xx_all, x[i].square);
    yy_all = __fadd_ru(yy_all, w[i].square);
  }
  const float mass = __fmul_ru(__fsqrt_ru(xx_all), __fsqrt_ru(yy_all));
  total.center = __fadd_ru(mass, area) * 0x1p-22f;
  float acc = 0;
#pragma unroll 1
  for (int base = 0; base < kPacks; base += packs) {
    float peak = 0, left = 0, right = 0;
    double envelope = 0;
#pragma unroll 1
    for (int k = base; k < base + packs; k += 2) {
      const double before = fabs(double(acc));
      double xx = 0, yy = 0;
#pragma unroll
      for (int j = k; j < k + 2; ++j) {
        const Pack x = a[j];
        const Pack y = b[j];
#pragma unroll
        for (int i = 0; i < 8; ++i) {
          const float l = __bfloat162float(x.v[i]);
          const float r = __bfloat162float(y.v[i]);
          left = fmaxf(left, fabsf(l));
          right = fmaxf(right, fabsf(r));
          xx = __dadd_ru(xx, double(l) * l);
          yy = __dadd_ru(yy, double(r) * r);
          acc = __fmaf_rn(l, r, acc);
          peak = fmaxf(peak, fabsf(acc));
        }
      }
      // Twice any intermediate partial is the sum of the two endpoints
      // plus the difference of the two subinterval increments. Bound the
      // products by Cauchy and the sum of absolute FP32 rounding errors
      // by gamma(16) * (before + mass), with gamma(16) < 2^-19.
      const double mass = __dsqrt_ru(__dmul_ru(xx, yy));
      const double slack = __dadd_ru(before, mass) * 0x1p-19;
      const double endpoints = __dadd_ru(before, fabs(double(acc)));
      const double top = __dadd_ru(endpoints, __dadd_ru(mass, slack));
      envelope = fmax(envelope, top * 0.5);
    }
    const int q = Scale(peak) - 23;
    const int upper = Scale(__double2float_ru(envelope)) - 23;
    const int balance = Scale(left) - Scale(right);
    const int pivot = (q + balance) >> 1;
    const int wide = (upper + balance) >> 1;
    const int id = base / packs;
    const Profile l = x[id], r = w[id];
    const float near = __bfloat162float(peaks[id * kOutputs]);
    const float pair = __fmul_ru(l.norm16, r.norm16);
    const float bound = __fadd_ru(__fadd_ru(near, 0.5f * pair),
                                 mass * 0x1p-12f);
    const int coarse = Scale(bound) - 23;
    const int point = (coarse + balance) >> 1;
    const bool low = l.cut[0] + r.cut[0] >= coarse;
    const bool mid = l.cut[1] + r.cut[1] >= coarse;
    const bool top = l.cut[2] + r.cut[2] >= coarse;
    const int one = mid ? 31 : 64;
    const int two = low ? 15 : one;
    const int all = mid ? two : (top ? 47 : 64);
    const float spacing = ldexpf(1.f, coarse);
    total.rank1 = __fmaf_ru(float(one), spacing, total.rank1);
    total.rank2 = __fmaf_ru(float(two), spacing, total.rank2);
    total.rank3 = __fmaf_ru(float(all), spacing, total.rank3);
    total.outside |= bound < peak || !isfinite(bound) || !isfinite(near);
    int possible = 0, needed = 0;
    int exact = 0, three = 0, enclosed = 0;
    int split[5] = {};
#pragma unroll 1
    for (int k = base; k < base + packs; ++k) {
      const Pack x = a[k];
      const Pack y = b[k];
#pragma unroll
      for (int i = 0; i < 8; ++i) {
        const int u = LatticeExponent(x.v[i]);
        const int v = LatticeExponent(y.v[i]);
        const bool fine = u + v < q;
        const bool paired = ThreeCuts(u, v, q, pivot);
        const bool guarded = ThreeCuts(u, v, upper, wide);
        needed += u + v < coarse;
        possible += ThreeCuts(u, v, coarse, point);
        total.invalid |= (fine && !paired) || (u + v < upper && !guarded);
        exact += fine;
        three += paired;
        enclosed += guarded;
#pragma unroll
        for (int j = 0; j < 5; ++j) {
          const int t = pivot + j - 2;
          split[j] += int(u < t) + int(v < q - t);
        }
      }
    }
    int independent = segment;
#pragma unroll
    for (int j = 0; j < 5; ++j) independent = min(independent, split[j]);
    total.invalid |= envelope < double(peak) || upper < q ||
                     independent < exact || three < exact;
    total.products += exact;
    total.split_terms += independent;
    total.three_terms += three;
    total.enclosed_terms += enclosed;
    // One extra grid unit covers an unaligned incoming state. Every step
    // also costs at most half a unit, hence the cap at 64.
    const double unit = ldexp(1.0, q);
    constexpr int cap = segment / 2;
    total.live = __fmaf_ru(float(min(possible + 1, cap)), spacing, total.live);
    total.errors |= possible < needed || all < min(needed + 1, cap) ||
                    one < two || two < all || !isfinite(total.center);
    total.local = __dadd_ru(total.local, min(exact + 1, cap) * unit);
    total.independent = __dadd_ru(total.independent,
                                 min(independent + 1, cap) * unit);
    total.three = __dadd_ru(total.three, min(three + 1, cap) * unit);
    total.enclosed = __dadd_ru(total.enclosed,
                              min(enclosed + 1, cap) * ldexp(1.0, upper));
  }
  total.invalid |= __float_as_uint(acc) != __float_as_uint(expected);
  return total;
}

// One thread per sampled output, replaying the full ordered trajectory.
// At a fixed spacing Q at least as coarse as every addition's output
// spacing, an off-grid term can cost Q/2 at most. Aligned terms after it
// can round only at successively coarser spacings until the next off-grid
// term. The geometric series including the initial step costs at most Q.
__global__ void Lattice(const Pack* x, const Pack* qkv, const Pack* z,
                        const uint16_t* strict, const uint16_t* gate,
                        const Mask* flags, const float4* trace, int rows,
                        LatticeStats* stats, const Profile* profiles,
                        const __nv_bfloat16* peaks) {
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
  if (selected) {
    const auto e = Estimate(a, b, acc, profiles + (kOutputs + row) * kIntervals,
                            profiles + col * kIntervals, sample.y,
                            peaks + blockIdx.y * kIntervals * kOutputs + col);
    const bool hit = Covers(sample.x, __dadd_ru(center, e.local));
    const bool apart = Covers(sample.x, __dadd_ru(center, e.independent));
    const bool paired = Covers(sample.x, __dadd_ru(center, e.three));
    const bool guarded = Covers(sample.x, __dadd_ru(center, e.enclosed));
    const bool escaped = raw && (hit || apart || paired || guarded);
    const bool fault = e.invalid || delta > __dadd_ru(e.local, slack) ||
                       delta > __dadd_ru(e.independent, slack) ||
                       delta > __dadd_ru(e.three, slack) ||
                       delta > __dadd_ru(e.enclosed, slack);
    atomicAdd(&s->local, unsigned(hit));
    atomicAdd(&s->independent, unsigned(apart));
    atomicAdd(&s->three, unsigned(paired));
    atomicAdd(&s->enclosed, unsigned(guarded));
    atomicAdd(&s->escaped, unsigned(escaped));
    atomicAdd(&s->faults, unsigned(fault));
    atomicAdd(&s->products, Mask(e.products));
    atomicAdd(&s->split_terms, Mask(e.split_terms));
    atomicAdd(&s->three_terms, Mask(e.three_terms));
    atomicAdd(&s->enclosed_terms, Mask(e.enclosed_terms));
    const bool one = Covers(sample.x, __fadd_ru(e.center, e.rank1));
    const bool two = Covers(sample.x, __fadd_ru(e.center, e.rank2));
    const bool all = Covers(sample.x, __fadd_ru(e.center, e.rank3));
    const bool live = Covers(sample.x, __fadd_ru(e.center, e.live));
    const bool slip = raw && (one || two || all || live);
    const bool err = e.errors || delta > __dadd_ru(e.rank3, slack) ||
                     delta > __dadd_ru(e.live, slack) ||
                     (one && !two) || (two && !all);
    atomicAdd(&s->rank1, unsigned(one));
    atomicAdd(&s->rank2, unsigned(two));
    atomicAdd(&s->rank3, unsigned(all));
    atomicAdd(&s->live, unsigned(live));
    // Counterfactuals separate the contributions of the two estimates.
    atomicAdd(&s->perfect,
              unsigned(Covers(sample.x, __dadd_ru(center, e.rank3))));
    atomicAdd(&s->old_bound,
              unsigned(Covers(sample.x, __dadd_ru(e.center, e.enclosed))));
    atomicAdd(&s->center_only, unsigned(Covers(sample.x, e.center)));
    atomicAdd(&s->slips, unsigned(slip));
    atomicAdd(&s->unbounded, unsigned(center > e.center));
    atomicAdd(&s->outside, unsigned(e.outside));
    atomicAdd(&s->errors, unsigned(err));
  }
  if (rows == 4074 && row == 3240 && col == 3232)
    s->witness = 4u | (unsigned(selected) << 1) | unsigned(raw);
}

}  // namespace q4t::model::gdn_pair
