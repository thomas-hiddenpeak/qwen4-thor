// Model configuration parser implementation.
#include "q4t/io/model_config.h"

#include <fstream>
#include <set>
#include <sstream>

#include "q4t/io/json.h"
#include "q4t/io/text_profile.h"

namespace q4t {
namespace io {

int ModelConfig::num_full_attention_layers() const {
  int n = 0;
  for (const auto& t : layer_types) {
    if (t == "full_attention") ++n;
  }
  return n;
}

bool ModelConfig::IsFullAttention(int layer_id) const {
  if (layer_id < 0 || layer_id >= static_cast<int>(layer_types.size())) {
    return false;
  }
  return layer_types[layer_id] == "full_attention";
}

namespace {

Status ReadFile(const std::string& path, std::string* out) {
  std::ifstream in(path, std::ios::binary);
  if (!in) {
    return Status::Fail("cannot open " + path);
  }
  std::ostringstream ss;
  ss << in.rdbuf();
  *out = ss.str();
  return Status();
}

Status ParseLayerTypes(const Json* value, int num_layers,
                       std::vector<std::string>* out) {
  if (!value || !value->IsArray()) {
    return Status::Fail("text_config.layer_types must be an array");
  }
  if (num_layers <= 0 ||
      value->array.size() != static_cast<size_t>(num_layers)) {
    return Status::Fail("text_config.layer_types size (" +
                        std::to_string(value->array.size()) +
                        ") != positive num_hidden_layers (" +
                        std::to_string(num_layers) + ")");
  }
  for (size_t i = 0; i < value->array.size(); ++i) {
    const Json& layer = value->array[i];
    const std::string field =
        "text_config.layer_types[" + std::to_string(i) + "]";
    if (!layer.IsString()) return Status::Fail(field + " must be a string");
    // Qwen4-Exp checkpoints and Transformers use these names for the same
    // indexed attention layer. Keep the internal dispatch name unchanged.
    if (layer.str == "full_attention" ||
        layer.str == "qwen_sparse_attention" ||
        layer.str == "indexed_attention") {
      out->push_back("full_attention");
    } else if (layer.str == "linear_attention") {
      out->push_back(layer.str);
    } else {
      return Status::Fail(field + ": unsupported layer type '" + layer.str +
                          "'");
    }
  }
  return Status();
}

bool QuantGroup(const Json* group, int bits, std::set<std::string> targets) {
  if (!group) return false;
  const Json* names = group->GetArray("targets");
  if (!names) return false;
  for (const auto& name : names->array) {
    if (!name.IsString() || targets.erase(name.str) != 1) return false;
  }
  for (const char* key : {"weights", "input_activations"}) {
    const auto* q = group->Find(key);
    if (!q || q->GetBool("dynamic", true) || q->GetString("type") != "float" ||
        q->GetInt("num_bits") != bits ||
        (bits == 4 && q->GetInt("group_size") != 16))
      return false;
  }
  return targets.empty();
}

// Validate the raw numbers before narrowing them to kernel parameters.
Status CheckMoe35(const Json& root, const Json& text) {
  const auto& p = kQwen4Moe35BText;
  const auto* arch = root.GetArray("architectures");
  if (!arch || arch->array.size() != 1 ||
      arch->array[0].str != "Qwen4MoeForConditionalGeneration" ||
      text.GetString("model_type") != "qwen4_moe_text" ||
      text.GetString("dtype") != "bfloat16" ||
      text.GetString("mamba_ssm_dtype") != "float32" ||
      text.GetString("hidden_act") != "silu" ||
      text.GetString("output_gate_type") != "sigmoid" ||
      text.GetBool("attention_bias", true) ||
      text.GetBool("tie_word_embeddings", true) ||
      root.GetBool("tie_word_embeddings", true) ||
      text.GetNumber("rms_norm_eps") != 1e-6) {
    return Status::Fail("unsupported Qwen4 MoE text architecture");
  }
  const std::pair<const char*, int> fields[] = {
      {"num_hidden_layers", p.layers},
      {"hidden_size", p.hidden},
      {"hc_count", 4},
      {"hc_lowrank", p.lowrank},
      {"num_experts", p.experts},
      {"num_experts_per_tok", p.topk},
      {"moe_intermediate_size", p.intermediate},
      {"shared_expert_intermediate_size", p.intermediate},
      {"full_attention_interval", 4},
      {"num_attention_heads", p.query_heads},
      {"num_key_value_heads", 2},
      {"head_dim", 256},
      {"indexer_n_heads", 4},
      {"indexer_kv_heads", 1},
      {"indexer_compress_ratio", 4},
      {"indexer_budget", 2048},
      {"indexer_head_dim", 128},
      {"linear_num_value_heads", p.value_heads},
      {"linear_num_key_heads", 16},
      {"linear_key_head_dim", 128},
      {"linear_value_head_dim", 128},
      {"linear_conv_kernel_dim", 4},
      {"ngram_size", 3},
      {"heads_per_ngram", 8},
      {"split_ngram_parts", 128},
      {"make_ngram_vocab_size_divisible_by", 512},
      {"ngram_vocab_size_base", 10000000},
      {"ple_embed_dim", p.hidden},
      {"ple_conv_kernel_size", 4},
      {"max_position_embeddings", 1048576},
      {"vocab_size", 248320},
      {"bos_token_id", 248044},
      {"eos_token_id", 248044}};
  for (const auto& [name, value] : fields) {
    if (text.GetInt(name) != value)
      return Status::Fail(std::string("Qwen4 MoE mismatch: ") + name);
  }
  const auto* ids = text.GetArray("ple_layer_ids");
  const auto* rope = text.Find("rope_parameters");
  const auto* sections = rope ? rope->GetArray("mrope_section") : nullptr;
  if (!ids || ids->array.size() != 1 || ids->array[0].AsInt() != 2 ||
      !sections || sections->array.size() != 3 ||
      sections->array[0].AsInt() != 11 || sections->array[1].AsInt() != 11 ||
      sections->array[2].AsInt() != 10 || !rope->GetBool("mrope_interleaved") ||
      rope->GetInt("rope_theta") != 10000000 ||
      rope->GetString("rope_type") != "default" ||
      rope->GetNumber("partial_rotary_factor") != 0.25 ||
      text.GetNumber("partial_rotary_factor") != 0.25) {
    return Status::Fail("Qwen4 MoE PLE or RoPE mismatch");
  }
  const auto* quant = root.Find("quantization_config");
  const auto* groups = quant ? quant->Find("config_groups") : nullptr;
  const auto* layers = quant ? quant->Find("quantized_layers") : nullptr;
  const std::string prefix = "model.language_model.layers.";
  const auto table = prefix + "1.ple.ple_embedding.ngram_embedding";
  const auto* ple = layers ? layers->Find(table) : nullptr;
  if (!groups || groups->object.size() != 2 || !ple ||
      quant->GetString("quant_algo") != "MIXED_PRECISION" ||
      quant->GetString("quant_method") != "modelopt" ||
      layers->object.size() != static_cast<size_t>(p.layers + 1) ||
      ple->GetString("quant_algo") != "FP8" ||
      !QuantGroup(groups->Find("group_1"), 8, {table})) {
    return Status::Fail("expected Qwen4 MoE ModelOpt NVFP4/FP8 layout");
  }
  std::set<std::string> experts;
  for (int i = 0; i < p.layers; ++i) {
    auto key = prefix + std::to_string(i) + ".mlp.experts";
    const auto* layer = layers->Find(key);
    if (!layer || layer->GetString("quant_algo") != "NVFP4" ||
        layer->GetInt("group_size") != 16)
      return Status::Fail("Qwen4 MoE quantization mismatch: " + key);
    experts.insert(key);
  }
  if (!QuantGroup(groups->Find("group_0"), 4, std::move(experts)))
    return Status::Fail("Qwen4 MoE experts require static W4A4, group 16");
  return {};
}

}  // namespace

Status ParseModelConfig(const std::string& path, ModelConfig* out) {
  std::string text;
  Status s = ReadFile(path, &text);
  if (!s.ok()) return s;

  Json root;
  s = ParseJson(text, &root, false, {.reject_duplicate_keys = true});
  if (!s.ok()) return s;
  if (!root.IsObject()) return Status::Fail("config.json is not an object");

  const Json* text_cfg = root.Find("text_config");
  if (!text_cfg || !text_cfg->IsObject()) {
    return Status::Fail("config.json missing text_config");
  }

  ModelConfig cfg;
  cfg.model_type = root.GetString("model_type");
  if (cfg.model_type == "qwen4_moe") {
    s = CheckMoe35(root, *text_cfg);
    if (!s.ok()) return s;
  } else if (cfg.model_type != "qwen4_exp") {
    return Status::Fail("unsupported model_type '" + cfg.model_type +
                        "' (expected qwen4_exp or qwen4_moe)");
  }

  cfg.num_hidden_layers = static_cast<int>(text_cfg->GetInt("num_hidden_layers"));
  cfg.hidden_size = static_cast<int>(text_cfg->GetInt("hidden_size"));
  cfg.vocab_size = static_cast<int>(text_cfg->GetInt("vocab_size"));
  cfg.max_position_embeddings = static_cast<int>(
      text_cfg->GetInt("max_position_embeddings"));

  // Reject unknown entries before any layer can fall through to GDN.
  s = ParseLayerTypes(text_cfg->Find("layer_types"), cfg.num_hidden_layers,
                      &cfg.layer_types);
  if (!s.ok()) return s;
  if (cfg.model_type == "qwen4_moe") {
    for (int i = 0; i < cfg.num_hidden_layers; ++i) {
      if (cfg.IsFullAttention(i) != (i % 4 == 3))
        return Status::Fail("Qwen4 MoE attention layout mismatch");
    }
  }

  // Full attention.
  cfg.num_attention_heads =
      static_cast<int>(text_cfg->GetInt("num_attention_heads"));
  cfg.num_key_value_heads =
      static_cast<int>(text_cfg->GetInt("num_key_value_heads"));
  cfg.head_dim = static_cast<int>(text_cfg->GetInt("head_dim"));
  cfg.full_attention_interval =
      static_cast<int>(text_cfg->GetInt("full_attention_interval", 4));

  // MoE.
  cfg.num_experts = static_cast<int>(text_cfg->GetInt("num_experts"));
  cfg.num_experts_per_tok =
      static_cast<int>(text_cfg->GetInt("num_experts_per_tok"));
  cfg.moe_intermediate_size =
      static_cast<int>(text_cfg->GetInt("moe_intermediate_size"));
  cfg.shared_expert_intermediate_size = static_cast<int>(
      text_cfg->GetInt("shared_expert_intermediate_size"));
  cfg.router_aux_loss_coef = text_cfg->GetNumber("router_aux_loss_coef");

  // Linear (DeltaNet) attention.
  cfg.linear_num_key_heads =
      static_cast<int>(text_cfg->GetInt("linear_num_key_heads"));
  cfg.linear_num_value_heads =
      static_cast<int>(text_cfg->GetInt("linear_num_value_heads"));
  cfg.linear_key_head_dim =
      static_cast<int>(text_cfg->GetInt("linear_key_head_dim"));
  cfg.linear_value_head_dim =
      static_cast<int>(text_cfg->GetInt("linear_value_head_dim"));
  cfg.linear_conv_kernel_dim =
      static_cast<int>(text_cfg->GetInt("linear_conv_kernel_dim"));

  // QSA indexer.
  cfg.indexer_budget = static_cast<int>(text_cfg->GetInt("indexer_budget"));
  cfg.indexer_compress_ratio =
      static_cast<int>(text_cfg->GetInt("indexer_compress_ratio"));
  cfg.indexer_head_dim = static_cast<int>(text_cfg->GetInt("indexer_head_dim"));
  cfg.indexer_kv_heads =
      static_cast<int>(text_cfg->GetInt("indexer_kv_heads"));
  cfg.indexer_n_heads = static_cast<int>(text_cfg->GetInt("indexer_n_heads"));

  // PLE.
  cfg.ngram_size = static_cast<int>(text_cfg->GetInt("ngram_size", 3));
  cfg.heads_per_ngram =
      static_cast<int>(text_cfg->GetInt("heads_per_ngram", 8));
  cfg.ple_embed_dim = static_cast<int>(text_cfg->GetInt("ple_embed_dim"));
  cfg.ple_conv_kernel_size =
      static_cast<int>(text_cfg->GetInt("ple_conv_kernel_size", 4));
  const Json* ple_ids = text_cfg->GetArray("ple_layer_ids");
  if (ple_ids) {
    for (const Json& v : ple_ids->array) {
      cfg.ple_layer_ids.push_back(v.AsInt());
    }
  }
  cfg.ngram_vocab_size_base =
      text_cfg->GetInt("ngram_vocab_size_base");
  cfg.make_ngram_vocab_size_divisible_by = static_cast<int>(
      text_cfg->GetInt("make_ngram_vocab_size_divisible_by", 128));
  cfg.split_ngram_parts =
      static_cast<int>(text_cfg->GetInt("split_ngram_parts", 128));

  // Hyper-connection.
  cfg.hc_count = static_cast<int>(text_cfg->GetInt("hc_count", 4));
  cfg.hc_lowrank = static_cast<int>(text_cfg->GetInt("hc_lowrank"));

  // Rope.
  const Json* rope = text_cfg->Find("rope_parameters");
  if (rope && rope->IsObject()) {
    cfg.rope.rope_theta = rope->GetNumber("rope_theta", 10000000.0);
    cfg.rope.partial_rotary_factor =
        rope->GetNumber("partial_rotary_factor", 0.25);
    cfg.rope.mrope_interleaved = rope->GetBool("mrope_interleaved", true);
    cfg.rope.rope_type = rope->GetString("rope_type", "default");
    const Json* section = rope->GetArray("mrope_section");
    if (section) {
      for (const Json& v : section->array) {
        cfg.rope.mrope_section.push_back(v.AsInt());
      }
    }
  }

  // MTP.
  const Json* mtp = text_cfg->Find("mtp");
  if (mtp && mtp->IsObject()) {
    cfg.mtp.num_hidden_layers =
        static_cast<int>(mtp->GetInt("num_hidden_layers", 1));
    cfg.mtp.rope_theta = mtp->GetNumber("rope_theta", 10000000.0);
    cfg.mtp.hybrid = mtp->GetBool("hybrid", true);
    const Json* mtp_lt = mtp->GetArray("layer_types");
    const Json* hidden = mtp->Find("mtp_use_hidden_state_from_layer");
    cfg.mtp.supports_35b_draft =
        cfg.model_type == "qwen4_moe" && mtp_lt && mtp_lt->array.size() == 1 &&
        mtp_lt->array[0].str == "full_attention" &&
        mtp->GetNumber("num_hidden_layers") == 1 &&
        mtp->GetNumber("rope_theta") == 1e7 && mtp->GetBool("hybrid") &&
        !text_cfg->GetBool("mtp_use_dedicated_embeddings", true) &&
        (!hidden || hidden->IsNull());
    if (mtp_lt) {
      for (const Json& v : mtp_lt->array) {
        if (v.IsString()) cfg.mtp.layer_types.push_back(v.str);
      }
    }
  }

  // Quantization.
  const Json* quant = root.Find("quantization_config");
  if (quant && quant->IsObject()) {
    cfg.quant.quant_algo = quant->GetString("quant_algo");
    const Json* ignore = quant->GetArray("ignore");
    if (ignore) {
      for (const Json& v : ignore->array) {
        if (v.IsString()) cfg.quant.ignore.push_back(v.str);
      }
    }
  }

  // Tokens.
  cfg.bos_token_id = text_cfg->GetInt("bos_token_id");
  cfg.eos_token_id = text_cfg->GetInt("eos_token_id");
  const Json* pad = text_cfg->Find("pad_token_id");
  cfg.pad_token_id = (pad && pad->IsNumber()) ? pad->AsInt() : -1;
  cfg.image_token_id = static_cast<int>(root.GetInt("image_token_id"));
  cfg.video_token_id = static_cast<int>(root.GetInt("video_token_id"));
  cfg.vision_start_token_id =
      static_cast<int>(root.GetInt("vision_start_token_id"));
  cfg.vision_end_token_id =
      static_cast<int>(root.GetInt("vision_end_token_id"));

  // Misc.
  cfg.rms_norm_eps = text_cfg->GetNumber("rms_norm_eps", 1e-6);
  cfg.hidden_act = text_cfg->GetString("hidden_act", "silu");
  cfg.output_gate_type = text_cfg->GetString("output_gate_type", "sigmoid");
  cfg.tie_word_embeddings = text_cfg->GetBool("tie_word_embeddings", false);

  // Invariants.
  if (cfg.hidden_size <= 0 || cfg.vocab_size <= 0) {
    return Status::Fail("invalid hidden_size/vocab_size");
  }
  if (cfg.num_attention_heads <= 0 || cfg.num_key_value_heads <= 0) {
    return Status::Fail("invalid attention head counts");
  }
  if (cfg.num_full_attention_layers() == 0) {
    return Status::Fail("no full_attention layers in layer_types");
  }
  // ple_embed_dim must be a multiple of ngram_heads (row_bytes is a file
  // property, checked when the sidecar is opened).
  const int ngram_heads = (cfg.ngram_size - 1) * cfg.heads_per_ngram;
  if (ngram_heads > 0 && cfg.ple_embed_dim % ngram_heads != 0) {
    return Status::Fail("ple_embed_dim not a multiple of ngram_heads");
  }

  *out = cfg;
  return Status();
}

}  // namespace io
}  // namespace q4t
