#pragma once

#include <cuda_runtime.h>

#include <cstddef>
#include <cstdint>

#include "q4t/status.h"

namespace q4t::model::gdn_storage {

// Prepare all three matrices or leave the layer dense (stored_bytes == 0).
// Scratch is borrowed only on the load stream, before model publication.
Status Prepare(uint16_t* qkv, uint16_t* z, uint16_t* output, void* scratch,
               size_t available, size_t& stored_bytes, cudaStream_t stream);

bool Expand(const uint16_t* stored, uint16_t* dense, int n, int k,
            cudaStream_t stream);

bool Project(const uint16_t* x, const uint16_t* w, uint16_t* y, int m, int n,
             int k, uint16_t* scratch, cudaStream_t stream);

bool InputRow(const uint16_t* x, const uint16_t* qkv_w, const uint16_t* z_w,
              const uint16_t* a_w, const uint16_t* b_w, uint16_t* qkv,
              uint16_t* z, uint16_t* a, uint16_t* b, cudaStream_t stream);

bool OutputRow(const uint16_t* x, const uint16_t* w, uint16_t* y,
               cudaStream_t stream);

}  // namespace q4t::model::gdn_storage
