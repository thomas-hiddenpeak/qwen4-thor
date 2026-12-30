// Qwen3.8-Flash-Next checkpoint layout, shared by preflight and loading.
#pragma once

#include <cstddef>
#include <cstdint>
#include <span>
#include <string>
#include <vector>

#include "q4t/io/text_profile.h"
#include "q4t/io/weight_loader.h"

namespace q4t::io {

struct FlashLayout {
  std::string ple_path;
  std::vector<uint64_t> ple_offsets;  // Indexed by logical shard ID.
  std::string mtp_dir;
  // Empty for a single file. Otherwise one path per logical PLE part.
  std::vector<std::string> ple_files = {};
  bool embedded() const { return !ple_offsets.empty(); }
};

Status ResolveFlashLayout(const WeightIndex& index, const std::string& root,
                          const std::string& sidecar, FlashLayout* layout,
                          TextFamily family = TextFamily::kFlash);

// Charge embedded PLE to the existing streaming budget, and MTP only to
// the draft budget. Other tensors (including vision) remain charged.
Status FlashMainBytes(const WeightIndex& index, const std::string& root,
                      const FlashLayout& layout, size_t* bytes);

struct DraftExpertLayout {
  bool block_fp8 = false;
  size_t device_bytes = 0;
  size_t staging_bytes = 0;
};

Status InspectDraftExperts(const WeightLoader& loader,
                           const std::string& prefix, int experts, int hidden,
                           int intermediate, DraftExpertLayout* layout);
Status DraftWeightBytes(const WeightIndex& index, const WeightLoader& loader,
                        size_t* device_bytes, size_t* staging_bytes,
                        TextFamily family = TextFamily::kFlash);

// Convert one row-major projection. Scale coordinates index 128x128 blocks.
Status ExpandDraftProjection(std::span<const uint8_t> weights,
                             std::span<const uint16_t> scales, int rows,
                             int cols, std::span<uint16_t> output);
Status UploadDraftExperts(const WeightLoader& loader, const std::string& prefix,
                          int experts, int hidden, int intermediate,
                          uint16_t* gate_up, uint16_t* down,
                          cudaStream_t stream);

}  // namespace q4t::io
