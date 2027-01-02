// Isolated, single-threaded forward diagnostic. No tensor values leave the
// process. The reference is only read by the host reductions below.
#pragma once

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstdio>
#include <vector>

#include "q4t/model/ordered_projection.h"
#include "q4t/model/projection_drift.h"

namespace q4t::model::drift {
namespace {

struct Frame {
  std::array<std::vector<uint16_t>, 5> points;
  std::vector<int32_t> experts;
};

struct Audit {
  std::vector<int64_t> tokens;
  std::array<Frame, 40> frames;
  int pass = 0;
  int layer = -1;
  bool active = false;
};

thread_local Audit run;

template <typename T>
bool Read(std::vector<T>& data, const T* pointer, int count,
          cudaStream_t stream) {
  data.resize(count);
  return cudaMemcpyAsync(data.data(), pointer, count * sizeof(T),
                         cudaMemcpyDeviceToHost, stream) == cudaSuccess &&
         cudaStreamSynchronize(stream) == cudaSuccess;
}

double Decode(uint16_t x) {
  return std::bit_cast<float>(static_cast<uint32_t>(x) << 16);
}

bool Report(const char* label, const std::vector<uint16_t>& ref,
            const std::vector<uint16_t>& actual, int n, int k) {
  if (ref.size() != actual.size() || actual.empty()) return false;
  int changed = 0, rows = 0, nonfinite = 0;
  double delta = 0, norm = 0, tail_delta = 0, tail_norm = 0;
  for (size_t i = 0; i < actual.size(); i += n) {
    const int before = changed;
    double error = 0, energy = 0;
    for (int j = 0; j < n; ++j) {
      const uint16_t a = ref[i + j], b = actual[i + j];
      changed += a != b;
      if ((a & 0x7f80) == 0x7f80 || (b & 0x7f80) == 0x7f80) {
        ++nonfinite;
        continue;
      }
      const double x = Decode(a), d = Decode(b) - x;
      error += d * d;
      energy += x * x;
    }
    rows += before != changed;
    delta += error;
    norm += energy;
    tail_delta = error;
    tail_norm = energy;
  }
  std::fprintf(stderr,
               "[drift] layer=%d op=%s n=%d k=%d diff=%d rows_changed=%d "
               "nonfinite=%d delta=%.17g norm=%.17g tail_delta=%.17g "
               "tail_norm=%.17g\n",
               run.layer, label, n, k, changed, rows, nonfinite, delta, norm,
               tail_delta, tail_norm);
  return !nonfinite;
}

}  // namespace

bool Scope::Begin(const int64_t* ids, const int* positions, int rows) {
  if (!ids || !positions || rows < 128 || rows > 1024 || run.active ||
      run.pass >= 2)
    return false;
  for (int i = 0; i < rows; ++i)
    if (positions[i] != i) return false;
  if (!run.pass)
    run.tokens.assign(ids, ids + rows);
  else if (!std::equal(run.tokens.begin(), run.tokens.end(), ids, ids + rows))
    return false;
  run.active = true;
  std::fprintf(stderr, "[drift] pass=%d rows=%d\n", ++run.pass, rows);
  return true;
}

Scope::~Scope() {
  if (!run.active) return;
  if (run.pass == 2) {
    for (auto& frame : run.frames) frame = Frame{};
    run.tokens.clear();
  }
  run.active = false;
}

void Layer(int index) { run.layer = index; }

bool ComparePass() { return run.active && run.pass == 2; }

bool Sample(Boundary point, const uint16_t* data, int rows, int width,
            cudaStream_t stream) {
  if (!run.active) return true;
  if (static_cast<size_t>(rows) != run.tokens.size() ||
      width != (point == kResidual ? 8192 : 2048))
    return false;
  auto& ref = run.frames.at(run.layer).points.at(point);
  if (run.pass == 1)
    return ref.empty() && Read(ref, data, rows * width, stream);
  constexpr const char* labels[]{"attn_in", "attn_out", "moe_in", "moe_out",
                                 "residual"};
  std::vector<uint16_t> actual;
  return Read(actual, data, rows * width, stream) &&
         Report(labels[point], ref, actual, width, 0);
}

bool Experts(const int32_t* ids, int rows, int k, cudaStream_t stream) {
  if (!run.active) return true;
  if (k != 8 || static_cast<size_t>(rows) != run.tokens.size()) return false;
  auto& ref = run.frames.at(run.layer).experts;
  if (run.pass == 1) return ref.empty() && Read(ref, ids, rows * k, stream);
  std::vector<int32_t> actual;
  if (!Read(actual, ids, rows * k, stream) || ref.size() != actual.size())
    return false;
  int ordered = 0, sets = 0, replaced = 0, first = -1, tail = 0;
  for (int row = 0; row < rows; ++row) {
    const int* a = &ref[row * k];
    const int* b = &actual[row * k];
    ordered += !std::equal(a, a + k, b);
    tail = 0;
    for (int i = 0; i < k; ++i) {
      if (a[i] < 0 || a[i] >= 256 || b[i] < 0 || b[i] >= 256 ||
          std::find(a, a + i, a[i]) != a + i ||
          std::find(b, b + i, b[i]) != b + i)
        return false;
      tail += std::find(a, a + k, b[i]) == a + k;
    }
    if (tail && first < 0) first = row;
    sets += tail != 0;
    replaced += tail;
  }
  std::fprintf(stderr,
               "[drift] layer=%d op=experts ordered=%d sets=%d replaced=%d "
               "first=%d tail=%d\n",
               run.layer, ordered, sets, replaced, first, tail);
  return true;
}

bool Local(const uint16_t* x, const uint16_t* w, const uint16_t* y, int rows,
           int n, int k, cudaStream_t stream) {
  // Use a disjoint temporary, never the model workspace. The output at y
  // and all subsequent inputs remain those produced by the dense plan.
  const int count = rows * n;
  uint16_t* tmp = nullptr;
  if (cudaMalloc(&tmp, count * sizeof(*tmp)) != cudaSuccess) return false;
  std::vector<uint16_t> reference, actual;
  const bool ok = OrderedProjection(x, w, tmp, rows, n, k, stream) &&
                  Read(reference, tmp, count, stream) &&
                  Read(actual, y, count, stream);
  return cudaFree(tmp) == cudaSuccess && ok &&
         Report("local", reference, actual, n, k);
}

}  // namespace q4t::model::drift
