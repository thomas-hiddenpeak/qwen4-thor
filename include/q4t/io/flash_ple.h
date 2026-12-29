// Flash PLE on-disk constants shared with the CUDA-free service inventory.
#pragma once

#include "q4t/io/text_profile.h"

namespace q4t::io::flash_ple {
inline constexpr char kTable[] =
    "model.language_model.layers.1.ple.ple_embedding.ngram_embedding.";
inline constexpr int kParts = 128;
inline constexpr int kRows = kFlashText.ple_part_rows;
inline constexpr int kWidth = kFlashText.ple_width;
}  // namespace q4t::io::flash_ple
