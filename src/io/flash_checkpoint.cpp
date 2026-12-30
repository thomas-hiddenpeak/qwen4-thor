#include "q4t/io/flash_checkpoint.h"

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <limits>
#include <memory>
#include <unordered_map>
#include <vector>

#include "q4t/io/flash_ple.h"
#include "q4t/io/pending_host_storage.h"

namespace q4t::io {
namespace {
using flash_ple::kParts;
using flash_ple::kTable;
constexpr int kBlock = 128;
constexpr char kExperts[] = "mtp.layers.0.mlp.experts.";
constexpr std::array<const char*, 3> kProjections = {"gate_proj", "up_proj",
                                                     "down_proj"};

bool Matches(const TensorInfo* t, Dtype dtype,
             const std::vector<int64_t>& shape) {
  return t && t->dtype == dtype && t->shape == shape;
}

bool ShardName(const std::string& name) {
  return !name.empty() && name != "." && name != ".." &&
         name.find('/') == std::string::npos &&
         name.find('\0') == std::string::npos;
}

Status Header(const std::string& root, const std::string& name,
              std::unique_ptr<SafetensorsFile>* file) {
  if (!ShardName(name)) return Status::Fail("invalid Flash shard path");
  SafetensorsFile* raw = nullptr;
  Status s = SafetensorsFile::Open(root + "/" + name, &raw);
  if (!s.ok()) return s;
  file->reset(raw);
  raw->SetKeepPageCache(true);
  return Status();
}

std::string Projection(const std::string& prefix, int expert, int part) {
  return prefix + ".experts." + std::to_string(expert) + "." +
         kProjections[part] + ".weight";
}

bool Add(size_t bytes, size_t* total) {
  if (bytes > std::numeric_limits<size_t>::max() - *total) return false;
  *total += bytes;
  return true;
}

}  // namespace

Status ResolveFlashLayout(const WeightIndex& index, const std::string& root,
                          const std::string& sidecar, FlashLayout* out,
                          TextFamily family) {
  const bool moe35 = family == TextFamily::kQwen4Moe35B;
  const auto& profile = Profile(family);
  const std::string prefix = std::string(kTable) + "shard_";
  const size_t parts = index.CountPrefix(prefix);
  if (!moe35 && parts == 0 &&
      !index.Has(Projection("mtp.layers.0.mlp", 0, 0))) {
    *out = {sidecar, {}, root + "/mtp"};
    return Status();
  }
  const auto* shard = index.ShardOf(prefix + "0.weight");
  if (!shard || parts != kParts ||
      index.Has(std::string(kExperts) + "gate_up_proj") != moe35 ||
      index.Has(std::string(kExperts) + "down_proj") != moe35 ||
      (moe35 && index.CountPrefix(kExperts) != 2)) {
    return Status::Fail("missing or mixed Flash PLE/MTP layout");
  }
  const std::string scale = std::string(kTable) + "weight_scale";
  const auto* scale_shard = index.ShardOf(scale);
  if (!scale_shard || (!moe35 && *scale_shard != *shard))
    return Status::Fail("invalid PLE scale shard");
  std::unordered_map<std::string, std::unique_ptr<SafetensorsFile>> files;
  Status s = Header(root, *scale_shard, &files[*scale_shard]);
  if (!s.ok()) return s;
  if (!Matches(files.at(*scale_shard)->Find(scale),
               moe35 ? Dtype::kF32 : Dtype::kBF16, {1})) {
    return Status::Fail("invalid Flash PLE scale");
  }
  std::vector<uint64_t> offsets(kParts);
  std::vector<std::string> paths;
  for (int i = 0; i < kParts; ++i) {
    const std::string name = prefix + std::to_string(i) + ".weight";
    const auto* mapped = index.ShardOf(name);
    if (!mapped || (!moe35 && *mapped != *shard))
      return Status::Fail("invalid PLE shard: " + name);
    auto& file = files[*mapped];
    if (!file) {
      s = Header(root, *mapped, &file);
      if (!s.ok()) return s;
    }
    const auto* t = file->Find(name);
    if (!Matches(t, Dtype::kF8E4M3,
                 {profile.ple_part_rows, profile.ple_width})) {
      return Status::Fail("invalid PLE tensor: " + name);
    }
    // Shard numbers define logical order. Physical extents are disjoint
    // (checked at Open) but e.g. 100 and 101 can precede 98 and 99.
    offsets[i] = file->data_offset() + t->data_start;
    if (*mapped != *shard && paths.empty())
      paths.resize(i, root + "/" + *shard);
    if (!paths.empty()) paths.push_back(root + "/" + *mapped);
  }
  *out = {root + "/" + *shard, std::move(offsets), root, std::move(paths)};
  return Status();
}

Status FlashMainBytes(const WeightIndex& index, const std::string& root,
                      const FlashLayout& layout, size_t* bytes) {
  *bytes = 0;
  if (!layout.embedded()) {
    *bytes = index.total_size();
    return *bytes ? Status() : Status::Fail("missing legacy weight total");
  }
  size_t total = 0;
  const std::string table = std::string(kTable) + "shard_";
  for (const auto& [shard, names] : index.ShardGroups()) {
    std::unique_ptr<SafetensorsFile> file;
    Status s = Header(root, shard, &file);
    if (!s.ok()) return s;
    for (const auto& name : names) {
      const auto* t = file->Find(name);
      if (!t || !Add(t->byte_size(), &total))
        return Status::Fail("invalid Flash budget tensor: " + name);
      if (!name.starts_with("mtp.") && !name.starts_with(table) &&
          !Add(t->byte_size(), bytes))
        return Status::Fail("Flash weight budget overflow");
    }
  }
  if (!*bytes || total != index.total_size())
    return Status::Fail("Flash index total differs from mapped tensors");
  return Status();
}

Status InspectDraftExperts(const WeightLoader& loader,
                           const std::string& prefix, int experts, int hidden,
                           int intermediate, DraftExpertLayout* out) {
  if (experts <= 0 || experts > 512 || hidden <= 0 || hidden > 2560 ||
      intermediate <= 0 || intermediate > 640)
    return Status::Fail("invalid draft expert dimensions");
  const size_t elements = size_t(hidden) * intermediate;
  const std::string gate_up = prefix + ".experts.gate_up_proj";
  const std::string down = prefix + ".experts.down_proj";
  const bool packed = loader.ShardOf(gate_up) || loader.ShardOf(down);
  const size_t device = elements * experts * 3 * sizeof(uint16_t);
  if (packed) {
    if (loader.ShardOf(Projection(prefix, 0, 0)) ||
        !Matches(loader.FindTensor(gate_up), Dtype::kBF16,
                 {experts, 2 * intermediate, hidden}) ||
        !Matches(loader.FindTensor(down), Dtype::kBF16,
                 {experts, hidden, intermediate}))
      return Status::Fail("invalid BF16 draft experts");
    *out = {false, device, elements * experts * 2 * sizeof(uint16_t)};
    return Status();
  }
  if (hidden % kBlock || intermediate % kBlock)
    return Status::Fail("unaligned FP8 draft dimensions");
  for (int e = 0; e < experts; ++e) {
    for (int j = 0; j < 3; ++j) {
      const std::string name = Projection(prefix, e, j);
      const int rows = j == 2 ? hidden : intermediate;
      const int cols = j == 2 ? intermediate : hidden;
      if (!Matches(loader.FindTensor(name), Dtype::kF8E4M3, {rows, cols}) ||
          !Matches(loader.FindTensor(name + "_scale_inv"), Dtype::kBF16,
                   {rows / kBlock, cols / kBlock}))
        return Status::Fail("invalid FP8 draft projection or scale: " + name);
    }
  }
  *out = {true, device, elements * 3 + (elements / kBlock / kBlock) * 2};
  return Status();
}

Status DraftWeightBytes(const WeightIndex& index, const WeightLoader& loader,
                        size_t* device_bytes, size_t* staging_bytes,
                        TextFamily family) {
  DraftExpertLayout experts;
  const auto& p = Profile(family);
  Status s = InspectDraftExperts(loader, "mtp.layers.0.mlp", p.experts,
                                 p.hidden, p.intermediate, &experts);
  if (!s.ok()) return s;
  if (experts.block_fp8 && family == TextFamily::kQwen4Moe35B)
    return Status::Fail("expected packed BF16 Qwen4-35B draft experts");
  if (index.CountPrefix(kExperts) != (experts.block_fp8 ? 3072 : 2))
    return Status::Fail("mixed or incomplete MTP expert index");
  size_t device = experts.device_bytes;
  size_t staging = experts.staging_bytes;
  for (const auto& group : index.ShardGroups()) {
    for (const auto& name : group.second) {
      if (!name.starts_with("mtp.") || name.starts_with(kExperts)) continue;
      const auto* t = loader.FindTensor(name);
      if (!t || t->dtype != Dtype::kBF16 || !Add(t->byte_size(), &device))
        return Status::Fail("invalid MTP budget tensor: " + name);
      staging = std::max(staging, static_cast<size_t>(t->byte_size()));
    }
  }
  if (!Add(device, device_bytes)) return Status::Fail("MTP budget overflow");
  *staging_bytes = std::max(*staging_bytes, staging);
  return Status();
}

Status ExpandDraftProjection(std::span<const uint8_t> weights,
                             std::span<const uint16_t> scales, int rows,
                             int cols, std::span<uint16_t> output) {
  if (rows <= 0 || cols <= 0 || rows % kBlock || cols % kBlock ||
      weights.size() != size_t(rows) * cols ||
      weights.size() != output.size() ||
      scales.size() != weights.size() / kBlock / kBlock)
    return Status::Fail("invalid FP8 projection dimensions");
  // E4M3FN has finite exponent-15 values up to 448 and two NaN codes.
  // Each product is rounded once to BF16, ties to even. Reuse the lookup
  // table for all 16,384 values of a block.
  static const auto values = [] {
    std::array<float, 127> result{};
    for (int i = 0; i < 127; ++i) {
      const int exp = i >> 3;
      result[i] =
          std::ldexp(float((i & 7) + (exp ? 8 : 0)), std::max(1, exp) - 10);
    }
    return result;
  }();
  for (int r = 0; r < rows; r += kBlock) {
    for (int c = 0; c < cols; c += kBlock) {
      const size_t block = size_t(r / kBlock) * (cols / kBlock) + c / kBlock;
      const float scale = std::bit_cast<float>(uint32_t(scales[block]) << 16);
      if (!(scale > 0) || !std::isfinite(scale))
        return Status::Fail("nonpositive or nonfinite MTP scale");
      std::array<uint16_t, 256> table{};
      for (size_t i = 0; i < values.size(); ++i) {
        const auto bits = std::bit_cast<uint32_t>(values[i] * scale);
        table[i] = (bits + 0x7fff + ((bits >> 16) & 1)) >> 16;
        table[i + 128] = table[i] | 0x8000;
      }
      table[127] = table[255] = 0x7fc0;
      for (int y = 0; y < kBlock; ++y) {
        const size_t start = size_t(r + y) * cols + c;
        for (int x = 0; x < kBlock; ++x) {
          const uint16_t b = table[weights[start + x]];
          if ((b & 0x7f80) == 0x7f80)
            return Status::Fail("invalid or overflowing MTP FP8 value");
          output[start + x] = b;
        }
      }
    }
  }
  return Status();
}

Status UploadDraftExperts(const WeightLoader& loader, const std::string& prefix,
                          int experts, int hidden, int intermediate,
                          uint16_t* gate_up, uint16_t* down,
                          cudaStream_t stream) {
  DraftExpertLayout layout;
  Status s = InspectDraftExperts(loader, prefix, experts, hidden, intermediate,
                                 &layout);
  if (!s.ok()) return s;
  const size_t n = size_t(hidden) * intermediate;
  if (!layout.block_fp8) {
    s = loader.LoadTensorToDevice(prefix + ".experts.gate_up_proj", gate_up,
                                  size_t(experts) * 2 * n * 2, stream);
    if (!s.ok()) return s;
    return loader.LoadTensorToDevice(prefix + ".experts.down_proj", down,
                                     size_t(experts) * n * 2, stream);
  }
  try {
    std::vector<uint8_t> weights(n);
    std::vector<uint16_t> scales(n / kBlock / kBlock);
    PendingHostStorage<std::vector<uint16_t>> stage(stream, n);
    for (int e = 0; e < experts; ++e) {
      for (int j = 0; j < 3; ++j) {
        const std::string name = Projection(prefix, e, j);
        s = loader.ReadTensor(name, weights.data(), n);
        if (!s.ok()) return s;
        s = loader.ReadTensor(name + "_scale_inv", scales.data(),
                              scales.size() * sizeof(uint16_t));
        if (!s.ok()) return s;
        s = ExpandDraftProjection(weights, scales,
                                  j == 2 ? hidden : intermediate,
                                  j == 2 ? intermediate : hidden, stage.Get());
        if (!s.ok()) return Status::Fail(name + ": " + s.message());
        uint16_t* dst = j == 2 ? down + e * n : gate_up + (2 * e + j) * n;
        stage.MarkPending();
        const auto error = cudaMemcpyAsync(dst, stage.Get().data(), n * 2,
                                           cudaMemcpyHostToDevice, stream);
        s = stage.Drain();
        if (!s.ok()) return s;
        if (error != cudaSuccess)
          return Status::Fail("draft expert upload failed: " + name);
      }
    }
  } catch (const std::bad_alloc&) {
    return Status::Fail("FP8 draft expert staging allocation");
  }
  return Status();
}

}  // namespace q4t::io
