// Check the same text-only tensor contract used at startup. This does not
// establish weight integrity, CUDA availability, or inference correctness.
#include <charconv>
#include <cstdio>
#include <memory>
#include <string_view>

#include "q4t/io/flash_checkpoint.h"
#include "q4t/model/model.h"
#include "q4t/runtime/startup_plan.h"
#include "q4t/server/server_options.h"
#include "q4t/text/tokenizer.h"

namespace {
bool Positive(std::string_view arg, int* value) {
  auto [end, ec] = std::from_chars(arg.data(), arg.data() + arg.size(), *value);
  return ec == std::errc{} && end == arg.data() + arg.size() && *value > 0;
}

q4t::Status Inspect(const q4t::model::ModelConfig& cfg) {
  using namespace q4t;
  server::ServerOptions options;
  options.no_mtp = true;
  runtime::StartupPlan plan;
  auto s = runtime::BuildStartupPlan(cfg, options, &plan);
  if (!s.ok()) return s;
  std::unique_ptr<text::Tokenizer> tokenizer;
  s = text::Tokenizer::Load(cfg.TokenizerPath(), {}, &tokenizer,
                            cfg.IsQwen4Moe35B()
                                ? text::TokenizerProfile::kQwen4Moe
                                : text::TokenizerProfile::kQwen4Exp);
  if (!s.ok()) return s;
  io::WeightIndex* raw = nullptr;
  s = io::WeightIndex::Open(cfg.index_path, &raw);
  if (!s.ok()) return s;
  std::unique_ptr<io::WeightIndex> index(raw);
  io::FlashLayout layout;
  s = io::ResolveFlashLayout(*index, cfg.model_dir, cfg.ple_sidecar, &layout,
                             cfg.family);
  if (!s.ok()) return s;
  size_t charged = 0;
  s = io::FlashMainBytes(*index, cfg.model_dir, layout, &charged);
  if (!s.ok()) return s;
  size_t kv = 0, idx = 0, state = 0, workspace = 0;
  for (const auto& entry : plan.entries()) {
    if (entry.name.ends_with(".state.kv_cache")) kv += entry.bytes;
    if (entry.name.ends_with(".state.idx_raw") ||
        entry.name.ends_with(".state.idx_comp"))
      idx += entry.bytes;
    if (entry.name.contains(".state.")) state += entry.bytes;
    if (entry.name == "model.workspace") workspace += entry.bytes;
  }
  std::printf(
      "metadata_only=1 mtp=0 layers=%d hidden=%d topk=%d shards=%zu "
      "tensors=%zu indexed_bytes=%zu charged_weights=%zu ple_bytes=%zu "
      "len=%d prefill=%d seq=%d kv=%zu index=%zu layer_state=%zu "
      "workspace=%zu planned_device=%zu\n",
      cfg.num_layers, cfg.hs, cfg.topk, index->num_shards(),
      index->num_tensors(), size_t(index->total_size()), charged,
      cfg.ple_total_rows * cfg.ple_row_bytes, cfg.max_len, cfg.max_prefill,
      cfg.max_seq, kv, idx, state, workspace, plan.device_bytes());
  return {};
}
}  // namespace

int main(int argc, char** argv) {
  q4t::model::ModelConfig cfg;
  if (argc != 5 || !Positive(argv[2], &cfg.max_len) ||
      !Positive(argv[3], &cfg.max_prefill) ||
      !Positive(argv[4], &cfg.max_seq)) {
    std::fprintf(stderr, "usage: q4t_text_plan MODEL_DIR LEN PREFILL SEQ\n");
    return 2;
  }
  auto s = q4t::runtime::ConfigureTextModel(argv[1], &cfg);
  if (s.ok()) s = Inspect(cfg);
  if (!s.ok()) std::fprintf(stderr, "text plan: %s\n", s.message().c_str());
  return s.ok() ? 0 : 1;
}
