// Flash PLE on-disk constants shared with the CUDA-free service inventory.
#pragma once

namespace q4t::io::flash_ple {
inline constexpr char kTable[] =
    "model.language_model.layers.1.ple.ple_embedding.ngram_embedding.";
inline constexpr int kParts = 128;
inline constexpr int kRows = 2500012;
inline constexpr int kWidth = 160;
}  // namespace q4t::io::flash_ple
