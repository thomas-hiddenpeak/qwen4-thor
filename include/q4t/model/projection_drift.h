// Two-request diagnostic. Not a production arithmetic policy.
#pragma once

#include <cuda_runtime.h>

#include <cstdint>

namespace q4t::model::drift {

struct Scope {
  Scope() = default;
  Scope(const Scope&) = delete;
  Scope& operator=(const Scope&) = delete;
  bool Begin(const int64_t* ids, const int* positions, int rows);
  ~Scope();
};

void Layer(int index);
bool ComparePass();
enum Boundary { kAttentionInput, kAttention, kMoeInput, kMoe, kResidual };
bool Sample(Boundary point, const uint16_t* data, int rows, int width,
            cudaStream_t stream);
bool Experts(const int32_t* ids, int rows, int k, cudaStream_t stream);
bool Local(const uint16_t* x, const uint16_t* w, const uint16_t* y, int rows,
           int n, int k, cudaStream_t stream);

}  // namespace q4t::model::drift
