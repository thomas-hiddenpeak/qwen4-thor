#pragma once

#include <cuda_runtime.h>

#include <cstddef>
#include <cstdint>

#include "q4t/model/model_head.h"

namespace q4t::model::vocab {

constexpr int kRows = 248320;
constexpr int kWidth = 2048;
constexpr size_t kDenseBytes = size_t{kRows} * kWidth * sizeof(uint16_t);

Status Prepare(ModelHeadWeights& head, int max_rows, void*& workspace,
               size_t bytes, std::span<char>& head_scratch,
               cudaStream_t stream);
bool Expand(const uint16_t* packed, uint16_t* dense, cudaStream_t stream);
bool Project(const uint16_t* packed, const uint16_t* x, uint16_t* logits,
             cudaStream_t stream);

}  // namespace q4t::model::vocab
