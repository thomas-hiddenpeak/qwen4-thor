#pragma once

#include <cuda_runtime.h>

#include <cstddef>
#include <cstdint>

#include "q4t/status.h"

namespace q4t::model::gdn_storage {

// Borrowed for one attention read. The two disjoint destinations each hold
// 32 MiB. The first lives through QKV, the second through output projection.
struct RestoreJob {
  const uint16_t* qkv;
  const uint16_t* z;
  const uint16_t* out;
  uint16_t* dense_qkv;
  uint16_t* dense_z_out;
};

bool DownAndRestore(const uint16_t* x, const uint16_t* w, uint16_t* down,
                    int rows, const RestoreJob& job, cudaStream_t stream);

// Prepare all three matrices or leave the layer dense (stored_bytes == 0).
// Scratch is borrowed only on the load stream, before model publication.
Status Prepare(uint16_t* qkv, uint16_t* z, uint16_t* output, void* scratch,
               size_t available, size_t& stored_bytes, cudaStream_t stream);

bool Expand(const uint16_t* stored, uint16_t* dense, int n, int k,
            cudaStream_t stream);

bool InputRow(const uint16_t* x, const uint16_t* qkv_w, const uint16_t* z_w,
              const uint16_t* a_w, const uint16_t* b_w, uint16_t* qkv,
              uint16_t* z, uint16_t* a, uint16_t* b, cudaStream_t stream);

bool OutputRow(const uint16_t* x, const uint16_t* w, uint16_t* y,
               cudaStream_t stream);

}  // namespace q4t::model::gdn_storage
