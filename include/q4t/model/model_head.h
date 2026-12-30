// Model head/tail — embedding lookup, trunk expansion, and the closing
// hyper-connection mixer + lm_head.
//
// The qwen4_exp model forward is:
//   1. emb   = embed_tokens(input_ids)            [T, hs]
//   2. trunk = replicate(emb, hc)                 [T, hc*hs]  (hc identical branches)
//   3. for each of 48 layers: trunk = DecoderLayerForward(trunk, ...)
//   4. mixed = hyper_connection_mixer.mix(trunk)  [T, hs]     (use_combine=false)
//   5. logits = lm_head(mixed)                    [T, vocab]
//
// This module provides steps 1, 2, 4, and 5 (step 3 is the decoder-layer loop,
// see decoder_layer.h). The mixer is a GatedResidual with use_combine=false
// (no block_inject); it mixes the hc branches back to a single [T, hs] vector.
// lm_head is a plain BF16 GEMM (vocab x hs).
#pragma once

#include <cuda_runtime.h>

#include <cstdint>
#include <span>
#include <string>

#include "q4t/io/weight_loader.h"
#include "q4t/model/gemv.h"
#include "q4t/model/hyperconnection.h"
#include "q4t/status.h"

namespace q4t {
namespace model {

// Device weights of the model head/tail. Only one vocabulary layout owns
// the allocation. The 35B layout stores reversible groups when space allows.
struct ModelHeadWeights {
  int vocab = 248320;
  int hs = 2560;
  int hc = 4;
  int hc_dim = 10240;

  uint16_t* embed_tokens = nullptr;  // [vocab, hs]
  uint16_t* lm_head = nullptr;  // [vocab, hs]
  uint16_t* stored_lm_head = nullptr;  // 35B row table and reversible groups
  Fp8Shadow lm_head_fp8;  // decode FP8 shadow (embed_tokens is a gather, no GEMV)
  HyperConnectionWeights mixer;  // use_combine=false (no block_inject)

  void Free();
};

// Load the model head/tail weights from `loader`:
//   model.language_model.embed_tokens.weight   [vocab, hs]
//   lm_head.weight                             [vocab, hs]
//   model.language_model.hyper_connection_mixer.{hc_norm,
//     input_mix_weight_down, input_mix_weight_up}.weight   (GatedResidual)
Status LoadModelHead(const io::WeightLoader& loader, int vocab, int hs, int hc,
                     int lowrank, float eps, ModelHeadWeights* out,
                     cudaStream_t stream);

// token_ids [T] (device int32) -> emb [T, hs] BF16 (row gather).
Status EmbedLookup(const ModelHeadWeights& w, const int32_t* token_ids,
                   uint16_t* emb, int T, cudaStream_t stream);

// emb [T, hs] -> trunk [T, hc*hs] BF16; each of the hc branches is a copy of
// emb (the trunk residual starts as hc identical branches).
Status ExpandTrunk(const ModelHeadWeights& w, const uint16_t* emb,
                   uint16_t* trunk, int T, cudaStream_t stream);

// trunk [T, hc*hs] -> logits [T, vocab] BF16: mixer.mix(trunk) -> [T, hs],
// then lm_head GEMM. A stored vocabulary requires room to restore the
// dense matrix for multi-row calls. Supply a disjoint expansion buffer or
// provide additional space after the standard head workspace.
Status HeadForward(const ModelHeadWeights& w, const uint16_t* trunk,
                   uint16_t* logits, int T, void* workspace,
                   size_t workspace_bytes, cudaStream_t stream,
                   std::span<uint16_t> expansion = {});

// The same final mixer before lm_head, returning actual [T, hs] BF16 states.
// Caller owns the output and ModelHeadWorkspaceBytes(T, hs) scratch; no logits
// or sampling are produced. Output must not alias trunk or scratch.
Status HeadHidden(const ModelHeadWeights& w, const uint16_t* trunk,
                  uint16_t* hidden, int T, void* workspace,
                  size_t workspace_bytes, cudaStream_t stream);

// Device bytes for the HeadForward `workspace` (mixer GEMM + lm_head GEMM).
size_t ModelHeadWorkspaceBytes(int T, int hs);

// Partial values and indices for one launch. Returns 0 for empty/invalid
// shapes. No process-global buffers are allocated or retained.
size_t ArgmaxBf16WorkspaceBytes(int rows, int vocab);

// Greedy argmax over each of B BF16 logits rows [B, vocab] on the GPU, writing
// the B token ids to `out_tokens` (device int32 [B]). Lowest-index tie-break
// (matches the CPU ArgmaxBf16Row). This keeps the per-step D2H at B ints
// instead of B*vocab logits and moves the 248320-wide reduction off the CPU
// (the continuous-batching scheduler's dominant per-step cost). Supply a
// separate, 4-byte-aligned workspace until stream completion. A preceding
// forward on the same stream can lend its scratch once logits are written.
Status ArgmaxBf16Rows(const uint16_t* logits, int B, int vocab,
                      int32_t* out_tokens, void* workspace,
                      size_t workspace_bytes, cudaStream_t stream);

}  // namespace model
}  // namespace q4t
