// Closed set of native text architectures. Never infer one from a path,
// a single tensor dimension or the number of loaded layers.
#pragma once

namespace q4t::io {

enum class TextFamily { kFlash, kQwen4Moe35B };

struct TextProfile {
  int layers;
  int hidden;
  int lowrank;
  int experts;
  int intermediate;
  int topk;
  int query_heads;
  int value_heads;
  int ple_part_rows;
  int ple_width;

  constexpr int LinearValueWidth() const { return value_heads * 128; }
  constexpr int LinearQkvWidth() const {
    return 2 * 16 * 128 + LinearValueWidth();
  }
};

inline constexpr TextProfile kFlashText{48, 2560, 320, 512,     640,
                                        10, 24,   48,  2500012, 160};
inline constexpr TextProfile kQwen4Moe35BText{40, 2048, 256, 256,     512,
                                              8,  16,   32,  1250028, 128};

constexpr const TextProfile& Profile(TextFamily family) {
  return family == TextFamily::kQwen4Moe35B ? kQwen4Moe35BText : kFlashText;
}

}  // namespace q4t::io
