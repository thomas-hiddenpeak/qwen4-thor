#pragma once

#include <cuda_runtime.h>

#include <cstddef>
#include <cstdint>
#include <span>

namespace q4t::model::hc_storage {

constexpr size_t kElements = 256 * 8192;
constexpr size_t kBytes = kElements * sizeof(uint16_t);

// For the 35B study only. Replace a device copy if the entire matrix
// shrinks. Zero stored bytes on success means the input is still dense.
bool PackDown(std::span<uint16_t> matrix, void* scratch, size_t available,
              size_t& stored, cudaStream_t stream);
bool RestoreDown(const uint16_t* packed, std::span<uint16_t> dense,
                 cudaStream_t stream);

}  // namespace q4t::model::hc_storage
