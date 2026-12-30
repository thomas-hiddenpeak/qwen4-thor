// Bounded L2 diagnostic. Use only under the engine GPU lease. The companion
// CPU reference checks the input IDs, every BF16 residual and the last logits.
#include <algorithm>
#include <bit>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "q4t/model/gemv.h"
#include "q4t/model/model_owner.h"
#include "q4t/model/ordered_projection.h"
#include "q4t/quant/moe_gemm.h"
#include "q4t/runtime/prefill_kernels.h"
#include "q4t/runtime/startup_plan.h"
#include "q4t/server/server_options.h"
#include "q4t/text/tokenizer.h"

namespace {
using namespace q4t;
using namespace q4t::model;
using Path = std::filesystem::path;

void Check(Status s) {
  if (!s.ok()) throw std::runtime_error(s.message());
}

void Check(cudaError_t e) {
  if (e != cudaSuccess) throw std::runtime_error(cudaGetErrorString(e));
}

struct DeviceBuffer {
  uint16_t* data = nullptr;
  explicit DeviceBuffer(size_t elements) {
    Check(cudaMalloc(&data, elements * sizeof(*data)));
  }
  ~DeviceBuffer() { cudaFree(data); }
};

std::vector<uint16_t> Download(const DeviceBuffer& buffer, size_t count,
                               const Path& file) {
  std::vector<uint16_t> values(count);
  Check(cudaMemcpy(values.data(), buffer.data, count * 2,
                   cudaMemcpyDeviceToHost));
  for (auto v : values) {
    if ((v & 0x7f80) == 0x7f80) throw std::runtime_error("nonfinite BF16");
  }
  std::ofstream out(file, std::ios::binary);
  out.exceptions(std::ios::badbit | std::ios::failbit);
  out.write(reinterpret_cast<const char*>(values.data()), count * 2);
  out.close();
  return values;
}

int Best(const std::vector<uint16_t>& logits) {
  auto value = [](uint16_t v) {
    return std::bit_cast<float>(uint32_t(v) << 16);
  };
  return std::max_element(logits.begin(), logits.end(),
                          [&](auto a, auto b) { return value(a) < value(b); }) -
         logits.begin();
}

// Exercise both halves of the full 35B head on the actual BF16 weights.
// Turning off the scope selects the original single-output warp reduction.
void CheckHeadPair(const ModelHeadWeights& head) {
  if (head.hs != 2048 || head.vocab != 248320 || !head.lm_head)
    throw std::runtime_error("unexpected 35B head dimensions");
  constexpr int kGuard = 32;
  DeviceBuffer input(head.hs), output(head.vocab + kGuard);
  std::vector<uint16_t> x(head.hs);
  uint32_t state = 20261231;
  for (int seed = 0; seed < 3; ++seed) {
    for (auto& v : x) {
      state = state * 1664525u + 1013904223u;
      v = static_cast<uint16_t>((state & 0x8000) | (0x3a00 + (state >> 21)));
    }
    Check(cudaMemcpy(input.data, x.data(), x.size() * 2,
                     cudaMemcpyHostToDevice));
    auto score = [&](bool paired) {
      OrderedProjectionScope scope(paired);
      std::vector<uint16_t> scores(head.vocab + kGuard);
      Check(cudaMemset(output.data, paired ? 0xa5 : 0x5a, head.vocab * 2));
      Check(cudaMemset(output.data + head.vocab, 0xa5, kGuard * 2));
      if (!Bf16Gev(input.data, head.lm_head, output.data, head.vocab, head.hs,
                   1.0f, nullptr))
        throw std::runtime_error("35B head launch failed");
      Check(cudaMemcpy(scores.data(), output.data, scores.size() * 2,
                       cudaMemcpyDeviceToHost));
      if (!std::all_of(scores.end() - kGuard, scores.end(),
                       [](uint16_t v) { return v == 0xa5a5; }))
        throw std::runtime_error("35B head wrote past vocabulary");
      return scores;
    };
    if (score(false) != score(true))
      throw std::runtime_error("35B head changed a BF16 logit");
  }
  std::puts("head_pair=pass vectors=3 vocabulary=248320");
}

enum class ProjectionKind { kSingle, kHc, kGdn, kQsa };

// Check independent inputs, row/column tails and the single-row path. The
// leading cancellation distinguishes an ordered FP32 dot from a split sum.
void CheckProjection(int m, int n, int k,
                     ProjectionKind kind = ProjectionKind::kSingle) {
  constexpr int kGuard = 32;
  std::vector<uint16_t> x(m * k), w(n * k), result(m * n + kGuard);
  uint32_t state = 20261229;
  const auto sample = [&] {
    state = state * 1664525u + 1013904223u;
    return static_cast<uint16_t>((state & 0x8000) | (0x3a00 + (state >> 21)));
  };
  std::generate(x.begin(), x.end(), sample);
  std::generate(w.begin(), w.end(), sample);
  std::fill_n(x.begin(), k, 0x3f80);  // 1
  std::fill_n(w.begin(), k, 0);
  w[0] = 0x4b80;  // 2^24
  w[1] = 0x3f80;
  w[2] = 0xcb80;  // -2^24
  if (kind == ProjectionKind::kHc) {
    if (m != 1 || n != 260 || k != 8192)
      throw std::runtime_error("wrong HC pair test dimensions");
    std::copy_n(w.begin(), k, w.begin() + 256 * k);
  }
  DeviceBuffer a(x.size()), b(w.size()), out(result.size());
  Check(cudaMemset(out.data, 0xa5, result.size() * 2));
  Check(cudaMemcpy(a.data, x.data(), x.size() * 2, cudaMemcpyHostToDevice));
  Check(cudaMemcpy(b.data, w.data(), w.size() * 2, cudaMemcpyHostToDevice));
  if (kind == ProjectionKind::kGdn) {
    constexpr int z = 8192, a_row = z + 4096, b_row = a_row + 32;
    if (m != 1 || n != b_row + 32 || k != 2048)
      throw std::runtime_error("wrong GDN row test dimensions");
    auto project = [&](int offset, uint16_t* beta) {
      return OrderedGdnRow(a.data, b.data, b.data + z * k, b.data + a_row * k,
                           b.data + b_row * k + offset, out.data, out.data + z,
                           out.data + a_row, beta, nullptr);
    };
    if (project(1, out.data + b_row) || project(0, nullptr) ||
        !project(0, out.data + b_row))
      throw std::runtime_error("ordered GDN projection validation failed");
  } else if (kind == ProjectionKind::kQsa) {
    constexpr int key = 8192, value = key + 512;
    constexpr int iq = value + 512, ik = iq + 512;
    if (m != 1 || n != ik + 128 || k != 2048)
      throw std::runtime_error("wrong QSA row test dimensions");
    auto project = [&](int offset, uint16_t* ik_out) {
      return OrderedQsaRow(a.data, b.data, b.data + key * k, b.data + value * k,
                           b.data + iq * k + offset, out.data, out.data + key,
                           out.data + value, out.data + iq, ik_out, nullptr);
    };
    if (project(1, out.data + ik) || project(0, nullptr) ||
        !project(0, out.data + ik))
      throw std::runtime_error("ordered QSA projection validation failed");
  } else if (kind == ProjectionKind::kHc) {
    const auto* inject = b.data + 256 * k;
    auto* gate = out.data + 256;
    if (OrderedHcPair(a.data, b.data, inject + 1, out.data, gate, nullptr) ||
        OrderedHcPair(a.data, b.data, inject, out.data, nullptr, nullptr) ||
        !OrderedHcPair(a.data, b.data, inject, out.data, gate, nullptr))
      throw std::runtime_error("ordered HC pair validation failed");
  } else {
    if (OrderedProjection(a.data + 1, b.data, out.data, m, n, k, nullptr) ||
        OrderedProjection(a.data, b.data, out.data, m, n, k - 1, nullptr) ||
        !OrderedProjection(a.data, b.data, out.data, m, n, k, nullptr))
      throw std::runtime_error("ordered projection validation failed");
  }
  Check(cudaMemcpy(result.data(), out.data, result.size() * 2,
                   cudaMemcpyDeviceToHost));
  if (!std::all_of(result.end() - kGuard, result.end(),
                   [](uint16_t v) { return v == 0xa5a5; }))
    throw std::runtime_error("ordered projection wrote past the last row");
  const auto fp = [](uint16_t v) {
    return std::bit_cast<float>(uint32_t{v} << 16);
  };
  for (int i = 0; i < m; ++i) {
    for (int j = 0; j < n; ++j) {
      float acc = 0;
      for (int p = 0; p < k; ++p)
        acc = std::fma(fp(x[i * k + p]), fp(w[j * k + p]), acc);
      const uint32_t bits = std::bit_cast<uint32_t>(acc);
      const uint16_t expected = (bits + 0x7fff + ((bits >> 16) & 1)) >> 16;
      if (expected != result[i * n + j])
        throw std::runtime_error("ordered projection rounding changed");
    }
  }
}

// Compare all FP32 lanes against the generic per-expert GEMMs. Include both
// ends of the expert array, a nonmonotonic route and unequal slot weights.
void CheckExperts(const Model& model) {
  constexpr int kWidth = 2048;
  constexpr int kSlots = 8;
  const int32_t ids[kSlots] = {255, 0, 129, 33, 254, 14, 1, 128};
  const float probs[kSlots] = {.32f, .18f, .16f, .12f, .1f, .06f, .04f, .02f};
  std::vector<uint16_t> x(kWidth);
  for (int i = 0; i < kWidth; ++i)
    x[i] = ((i * 17 % 5) < 2 ? 0x8000 : 0) | (0x3c00 + i * 13 % 1024);
  DeviceBuffer in(kWidth), route(sizeof(ids) / 2), weights(sizeof(probs) / 2),
      out(kWidth * 2);
  Check(cudaMemcpy(in.data, x.data(), kWidth * 2, cudaMemcpyHostToDevice));
  Check(cudaMemcpy(route.data, ids, sizeof(ids), cudaMemcpyHostToDevice));
  Check(cudaMemcpy(weights.data, probs, sizeof(probs), cudaMemcpyHostToDevice));
  DeviceBuffer ws(quant::MoEWorkspace::RequiredBytes(1, kSlots, kWidth, 512) /
                  2);
  auto project = [&](const DecoderLayer& layer, bool generic) {
    runtime::PrefillKernelScope scope(generic);
    Check(cudaMemset(out.data, 0, kWidth * sizeof(float)));
    Check(quant::MoERoutedForward(
        in.data, reinterpret_cast<int32_t*>(route.data),
        reinterpret_cast<float*>(weights.data),
        reinterpret_cast<float*>(out.data), layer.routed, ws.data, model.d_ws,
        model.ws_bytes, 1, kSlots, nullptr));
    std::vector<uint32_t> bits(kWidth);
    Check(cudaMemcpy(bits.data(), out.data, kWidth * sizeof(float),
                     cudaMemcpyDeviceToHost));
    for (auto v : bits)
      if (!std::isfinite(std::bit_cast<float>(v)))
        throw std::runtime_error("nonfinite expert output");
    return bits;
  };
  for (int i : {0, 19, 39}) {
    const auto& layer = model.layers.at(i);
    const auto reference = project(layer, true);
    if (reference != project(layer, false) ||
        std::all_of(reference.begin(), reference.end(),
                    [](auto v) { return (v & 0x7fffffff) == 0; }))
      throw std::runtime_error("per-row expert output mismatch");
  }
  std::puts("expert_decode=pass layers=3 lanes=6144");
}

void Capture(const std::string& root, const Path& output) {
  // The dispatch treats even an empty value as an ablation. Comparing the
  // generic implementation with itself would give a false expert pass.
  if (std::getenv("Q4T_ABLATE_MOE_DECODE_T1"))
    throw std::runtime_error("unset Q4T_ABLATE_MOE_DECODE_T1 for capture");
  ModelConfig cfg;
  Check(runtime::ConfigureTextModel(root, &cfg));
  if (!cfg.IsQwen4Moe35B()) throw std::runtime_error("expected Qwen4-35B");
  cfg.max_len = 4096;
  cfg.max_prefill = 512;
  cfg.max_seq = 2;
  server::ServerOptions options;
  options.no_mtp = true;
  runtime::StartupPlan plan;
  Check(runtime::BuildStartupPlan(cfg, options, &plan));
  std::unique_ptr<text::Tokenizer> tok;
  Check(text::Tokenizer::Load(cfg.TokenizerPath(), {}, &tok,
                              text::TokenizerProfile::kQwen4Moe));
  std::vector<uint32_t> encoded;
  Check(tok->Encode("The capital of France is", &encoded,
                    {.recognize_special_tokens = false}));
  const std::vector<int32_t> ids(encoded.begin(), encoded.end());
  if (ids != std::vector<int32_t>{760, 6511, 314, 9338, 369})
    throw std::runtime_error("prompt IDs differ from tiktoken");
  if (!std::filesystem::create_directory(output))
    throw std::runtime_error("capture directory must be new");
  std::ofstream tokens(output / "ids.txt");
  tokens.exceptions(std::ios::badbit | std::ios::failbit);
  for (auto i : ids) tokens << i << '\n';
  tokens.close();
  CheckProjection(1, 37, 8192);
  CheckProjection(1, 4, 8192);
  CheckProjection(1, 256, 8192);
  CheckProjection(7, 65, 256);
  CheckProjection(16, 32, 2048);
  CheckProjection(128, 256, 2048);
  CheckProjection(129, 384, 256);
  CheckProjection(130, 257, 264);
  CheckProjection(1, 32, 2048);
  CheckProjection(1, 2048, 4096);
  CheckProjection(1, 64, 264);
  CheckProjection(1, 260, 8192, ProjectionKind::kHc);
  CheckProjection(1, 8192 + 4096 + 32 + 32, 2048, ProjectionKind::kGdn);
  CheckProjection(1, 8192 + 3 * 512 + 128, 2048, ProjectionKind::kQsa);
  CheckProjection(127, 32, 2048);
  CheckProjection(128, 32, 2048);
  CheckProjection(129, 128, 2048);
  CheckProjection(1006, 32, 2048);
  CheckProjection(127, 4, 8192);
  CheckProjection(128, 4, 8192);
  CheckProjection(257, 4, 8192);
  CheckProjection(1006, 4, 8192);
  CheckProjection(1, 8192, 2048);
  std::puts("ordered_projection=pass cases=23");
  ModelOwner owner;
  Check(owner.Load(cfg, nullptr));
  auto& model = owner.Get();
  CheckHeadPair(model.head);
  CheckExperts(model);
  const size_t count = ids.size() * model.hc_dim();
  DeviceBuffer trunk(count), logits(cfg.vocab);
  ModelSequence first;
  Check(ModelBeginSequence(model, &first, nullptr, 0));
  Check(ModelPrefill(model, &first, ids.data(), ids.size(), logits.data,
                     nullptr, trunk.data, nullptr, 0, LogitsRows::kLastRow));
  const auto full = Download(trunk, count, output / "full.bf16");
  const auto scores = Download(logits, cfg.vocab, output / "logits.bf16");
  const int best = Best(scores);

  // Limit only the forward loop of the loaded model. Replay each prefix in
  // slot 1, then continue the original untouched sequence in slot 0.
  std::vector<uint16_t> continuation;
  for (int n = 1; n <= cfg.num_layers; ++n) {
    model.cfg.num_layers = n;
    ModelSequence seq;
    Check(ModelBeginSequence(model, &seq, nullptr, 1));
    Check(ModelPrefill(model, &seq, ids.data(), ids.size(), nullptr, nullptr,
                       trunk.data, nullptr, 1));
    const auto layer = Download(
        trunk, count, output / ("layer-" + std::to_string(n - 1) + ".bf16"));
    if (n == cfg.num_layers) {
      if (layer != full)
        throw std::runtime_error("slot replay changed the trunk");
      Check(ModelDecodeStepSeq(model, &seq, best, logits.data, nullptr));
      continuation = Download(logits, cfg.vocab, output / "replay.bf16");
    }
    Check(ModelEndSequence(&seq));
  }
  Check(ModelDecodeStepSeq(model, &first, best, logits.data, nullptr));
  const auto decoded = Download(logits, cfg.vocab, output / "decode.bf16");
  if (decoded != continuation)
    throw std::runtime_error("slot replay changed the decode logits");
  const int second = Best(decoded);
  Check(ModelEndSequence(&first));
  Check(cudaDeviceSynchronize());
  std::printf("layers=%d slots=2 first=%d second=%d decode_equal=1\n",
              cfg.num_layers, best, second);
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 3) {
    std::fprintf(stderr, "usage: q4t_text_capture MODEL_DIR NEW_OUTPUT_DIR\n");
    return 2;
  }
  try {
    Capture(argv[1], argv[2]);
    return 0;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "text capture: %s\n", e.what());
    return 1;
  }
}
