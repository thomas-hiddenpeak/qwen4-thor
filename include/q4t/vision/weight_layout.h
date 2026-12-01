// BF16 checkpoint tensors allocated while starting the vision tower.
#pragma once

#include <cstdint>
#include <initializer_list>
#include <string>
#include <vector>

#include "q4t/status.h"
#include "q4t/vision/vision.h"

namespace q4t::vision {

template <class Member>
struct VisionWeightField {
  const char* suffix;
  Member member;
  std::initializer_list<int64_t> shape;
};

// Group boundaries preserve the loader's allocation and upload order.
// Request-specific workspaces and position tables are allocated later.
template <class Visit>
Status VisitVisionWeightGroups(const VisionConfig& cfg, Visit visit) {
  if (cfg.depth < 0) return Status::Fail("negative vision block count");
  using Single = VisionWeightField<uint16_t * VisionWeights::*>;
  using Block = VisionWeightField<std::vector<uint16_t*> VisionWeights::*>;
  const int64_t h = cfg.hidden_size;
  const int64_t mlp = cfg.intermediate_size;
  const int64_t merged = 4 * h;
  const Single patch[] = {
      {"proj.weight",
       &VisionWeights::d_patch_w,
       {h, cfg.in_channels, cfg.temporal_patch_size, cfg.patch_size,
        cfg.patch_size}},
      {"proj.bias", &VisionWeights::d_patch_b, {h}},
  };
  const Single position[] = {
      {"weight", &VisionWeights::d_pos_embed, {cfg.num_position_embeddings, h}},
  };
  const Block block[] = {
      {"norm1.weight", &VisionWeights::d_ln1_w, {h}},
      {"norm1.bias", &VisionWeights::d_ln1_b, {h}},
      {"attn.qkv.weight", &VisionWeights::d_qkv_w, {3 * h, h}},
      {"attn.qkv.bias", &VisionWeights::d_qkv_b, {3 * h}},
      {"attn.proj.weight", &VisionWeights::d_attn_proj_w, {h, h}},
      {"attn.proj.bias", &VisionWeights::d_attn_proj_b, {h}},
      {"norm2.weight", &VisionWeights::d_ln2_w, {h}},
      {"norm2.bias", &VisionWeights::d_ln2_b, {h}},
      {"mlp.linear_fc1.weight", &VisionWeights::d_fc1_w, {mlp, h}},
      {"mlp.linear_fc1.bias", &VisionWeights::d_fc1_b, {mlp}},
      {"mlp.linear_fc2.weight", &VisionWeights::d_fc2_w, {h, mlp}},
      {"mlp.linear_fc2.bias", &VisionWeights::d_fc2_b, {h}},
  };
  const Single merger[] = {
      {"norm.weight", &VisionWeights::d_merger_ln_w, {h}},
      {"norm.bias", &VisionWeights::d_merger_ln_b, {h}},
      {"linear_fc1.weight", &VisionWeights::d_merger_fc1_w, {merged, merged}},
      {"linear_fc1.bias", &VisionWeights::d_merger_fc1_b, {merged}},
      {"linear_fc2.weight",
       &VisionWeights::d_merger_fc2_w,
       {cfg.out_hidden_size, merged}},
      {"linear_fc2.bias",
       &VisionWeights::d_merger_fc2_b,
       {cfg.out_hidden_size}},
  };
  if (auto s = visit("model.visual.patch_embed.", 0, patch); !s) return s;
  if (auto s = visit("model.visual.pos_embed.", 0, position); !s) return s;
  for (int i = 0; i < cfg.depth; ++i) {
    auto s = visit("model.visual.blocks." + std::to_string(i) + ".", i, block);
    if (!s) return s;
  }
  return visit("model.visual.merger.", 0, merger);
}

}  // namespace q4t::vision
