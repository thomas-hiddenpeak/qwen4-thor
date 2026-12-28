#include "q4t/io/flash_checkpoint.h"

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <vector>

#include "q4t/mtp/subset_head.h"
#include "q4t/ple/page_reader.h"
#include "q4t/test.h"

namespace {
using namespace q4t;
constexpr int kBlock = 128;
constexpr int kWidth = 160;
constexpr int64_t kRows = 320001536;

uint16_t Reference(uint8_t code, uint16_t scale) {
  const int exp = (code >> 3) & 15;
  const int frac = code & 7;
  double value =
      exp ? std::ldexp(1 + frac / 8.0, exp - 7) : std::ldexp(double(frac), -9);
  value *= std::bit_cast<float>(uint32_t(scale) << 16);
  const uint32_t bits = std::bit_cast<uint32_t>(float(value));
  uint16_t upper = bits >> 16;
  auto lower = bits & 0xffff;
  if (lower > 32768 || (lower == 32768 && (upper & 1))) ++upper;
  return upper | (code & 128 ? 0x8000 : 0);
}

Q4T_TEST(flash_draft_fp8_scale_grid) {
  constexpr int rows = 256, cols = 384;
  std::vector<uint8_t> w(rows * cols);
  std::vector<uint16_t> out(w.size());
  const uint16_t scales[] = {0x3f80, 0x3c43, 0x3d1f, 0x4021, 0x3e71, 0x3b41};
  for (size_t i = 0; i < w.size(); ++i) w[i] = ((i % 127) + (i % 2) * 128);
  Q4T_CHECK(io::ExpandDraftProjection(w, scales, rows, cols, out).ok());
  for (int i = 0; i < rows * cols; ++i) {
    const int block = (i / cols / kBlock) * 3 + (i % cols / kBlock);
    Q4T_CHECK(out[i] == Reference(w[i], scales[block]));
  }
  return true;
}

Q4T_TEST(flash_draft_rejects_invalid_projection) {
  std::vector<uint8_t> w(128 * 128, 126);
  std::vector<uint16_t> out(w.size());
  uint16_t scales[] = {0};
  for (uint16_t x : {0, 0xbf80, 0x7fc0, 0x7f80, 0x7f7f}) {
    scales[0] = x;
    Q4T_CHECK(!io::ExpandDraftProjection(w, scales, 128, 128, out).ok());
  }
  scales[0] = 0x3f80;
  Q4T_CHECK(!io::ExpandDraftProjection(w, {}, 128, 128, out).ok());
  Q4T_CHECK(!io::ExpandDraftProjection(w, scales, 64, 256, out).ok());
  Q4T_CHECK(!io::ExpandDraftProjection(w, scales, 128, 128, {}).ok());
  for (uint8_t code : {127, 255}) {
    w.back() = code;
    Q4T_CHECK(!io::ExpandDraftProjection(w, scales, 128, 128, out).ok());
  }
  return true;
}

Q4T_TEST(flash_reject_incomplete_or_duplicate_ple) {
  const std::string key =
      "model.language_model.layers.1.ple.ple_embedding.ngram_embedding."
      "shard_0.weight";
  const std::string field = "\"" + key + "\":\"ple.safetensors\"";
  for (bool duplicate : {false, true}) {
    std::unique_ptr<FILE, int (*)(FILE*)> f(tmpfile(), fclose);
    Q4T_CHECK(f);
    const std::string data =
        "{\"weight_map\":{" + field + (duplicate ? "," + field : "") + "}}";
    Q4T_CHECK(fputs(data.c_str(), f.get()) >= 0 && fflush(f.get()) == 0);
    io::WeightIndex* raw = nullptr;
    auto s = io::WeightIndex::Open(
        "/proc/self/fd/" + std::to_string(fileno(f.get())), &raw);
    std::unique_ptr<io::WeightIndex> index(raw);
    if (duplicate) {
      Q4T_CHECK(!s.ok() && !raw);
    } else {
      Q4T_CHECK(s.ok());
      io::FlashLayout layout;
      Q4T_CHECK(!io::ResolveFlashLayout(*index, ".", "sidecar", &layout).ok());
    }
  }
  return true;
}

bool CheckProjections(const io::WeightLoader& loader) {
  constexpr size_t n = 640 * 2560;
  std::vector<uint8_t> weights(n);
  std::vector<uint16_t> output(n), scales(n / 128 / 128);
  for (int expert : {0, 256, 511}) {
    for (const std::string part : {"gate", "up", "down"}) {
      const std::string key = "mtp.layers.0.mlp.experts." +
                              std::to_string(expert) + "." + part +
                              "_proj.weight";
      const int cols = part == "down" ? 640 : 2560;
      Q4T_CHECK(loader.ReadTensor(key, weights.data(), n).ok());
      Q4T_CHECK(loader
                    .ReadTensor(key + "_scale_inv", scales.data(),
                                scales.size() * sizeof(uint16_t))
                    .ok());
      Q4T_CHECK(
          io::ExpandDraftProjection(weights, scales, n / cols, cols, output)
              .ok());
      for (size_t i = 0; i < n; ++i) {
        const size_t block = (i / cols / 128) * (cols / 128) + (i % cols / 128);
        Q4T_CHECK(Reference(weights[i], scales[block]) == output[i]);
      }
    }
  }
  return true;
}

bool CheckReal(const char* variable, bool embedded) {
  const char* dir = std::getenv(variable);
  if (!dir) Q4T_SKIP(variable);
  const std::string root = dir;
  const auto path = root + "/model.safetensors.index.json";
  io::WeightIndex* raw = nullptr;
  Q4T_CHECK(io::WeightIndex::Open(path, &raw).ok());
  std::unique_ptr<io::WeightIndex> index(raw);
  const auto sidecar = root + "/ple/qwen3.8-flash-next-ple-fp8.bin";
  io::FlashLayout layout;
  Q4T_CHECK(io::ResolveFlashLayout(*index, root, sidecar, &layout).ok());
  Q4T_CHECK(layout.embedded() == embedded);
  Q4T_CHECK(layout.mtp_dir == (embedded ? root : root + "/mtp"));
  size_t main = 0;
  Q4T_CHECK(io::FlashMainBytes(*index, root, layout, &main).ok());
  Q4T_CHECK(main == (embedded ? 78741574138ULL : 83995036096ULL));

  // Include the complete source shard, not just the lm_head byte range.
  const auto* source = index->ShardOf("lm_head.weight");
  Q4T_CHECK(source);
  const auto size = std::filesystem::file_size(root + "/" + *source);
  const size_t limit = mtp::SubsetReadCacheBudget(layout.embedded());
  Q4T_CHECK(limit == ((embedded ? 6ULL : 4ULL) << 30));
  Q4T_CHECK((size > mtp::kSubsetReadCacheBudget) == embedded);
  size_t subset = size + mtp::kSubsetWeightBytes + mtp::kSubsetIdBytes;
  for (const char* file : {"model.safetensors.index.json", "tokenizer.json",
                           "tokenizer_config.json", "generation_config.json"})
    subset += std::filesystem::file_size(root + "/" + file);
  Q4T_CHECK(subset < limit);

  // Compare the first, interior and last rows of every PLE shard with ordinary
  // bounded file reads.
  const char* legacy = std::getenv("Q4T_FLASH_LEGACY_MODEL");
  if (!legacy) Q4T_SKIP("Q4T_FLASH_LEGACY_MODEL");
  std::ifstream input(
      std::string(legacy) + "/ple/qwen3.8-flash-next-ple-fp8.bin",
      std::ios::binary);
  Q4T_CHECK(input && layout.ple_offsets.size() == (embedded ? 128 : 0));
  ple::PlePageReader* reader = nullptr;
  Q4T_CHECK(ple::PlePageReader::Create(layout.ple_path, kWidth, 0, 0, kRows,
                                       &reader, layout.ple_offsets)
                .ok());
  std::unique_ptr<ple::PlePageReader> handle(reader);
  std::vector<int64_t> ids;
  for (int i = 0; i < 128; ++i) {
    ids.push_back(i * (kRows / 128));
    ids.push_back(i * (kRows / 128) + 583201);
    ids.push_back((i + 1) * (kRows / 128) - 1);
  }
  std::vector<uint8_t> bytes(kWidth * ids.size());
  ple::ReadStats stats{};
  Q4T_CHECK(reader->Gather(ids.data(), ids.size(), bytes.data(), &stats).ok());
  Q4T_CHECK(stats.valid_rows == ids.size());
  for (size_t i = 0; i < ids.size(); ++i) {
    std::array<uint8_t, kWidth> ref{};
    input.seekg(ids[i] * kWidth);
    input.read(reinterpret_cast<char*>(ref.data()), ref.size());
    Q4T_CHECK(input &&
              std::equal(ref.begin(), ref.end(), bytes.begin() + i * kWidth));
  }
  io::WeightIndex* mtp = nullptr;
  Q4T_CHECK(io::WeightIndex::Open(
                layout.mtp_dir + "/model.safetensors.index.json", &mtp)
                .ok());
  std::unique_ptr<io::WeightIndex> draft(mtp);
  io::WeightLoader* loader = nullptr;
  Q4T_CHECK(io::WeightLoader::Create(layout.mtp_dir, *draft, 8, &loader).ok());
  std::unique_ptr<io::WeightLoader> keep(loader);
  size_t device = 0, staging = 0;
  Q4T_CHECK(io::DraftWeightBytes(*draft, *loader, &device, &staging).ok());
  if (embedded) Q4T_CHECK(CheckProjections(*loader));
  Q4T_CHECK(device == 5214301696ULL);
  Q4T_CHECK(staging == (embedded ? 62914560ULL : 3355443200ULL));
  return true;
}

Q4T_TEST(flash_checkpoint_standard) {
  return CheckReal("Q4T_FLASH_STANDARD_MODEL", true);
}
Q4T_TEST(flash_checkpoint_legacy) {
  return CheckReal("Q4T_FLASH_LEGACY_MODEL", false);
}
}  // namespace
