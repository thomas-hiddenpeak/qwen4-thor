// Bounded L2 diagnostic. Use only under the engine GPU lease. The companion
// CPU reference checks the input IDs, every BF16 residual and the last logits.
#include <algorithm>
#include <array>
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

#include "q4t/model/model_owner.h"
#include "q4t/model/ordered_projection.h"
#include "q4t/mtp/mtp.h"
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

// Check independent inputs, row/column tails and the single-row path. The
// leading cancellation distinguishes an ordered FP32 dot from a split sum.
void CheckProjection(int m, int n, int k, bool paired = false) {
  std::vector<uint16_t> x(m * k), w(n * k), result(m * n);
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
  if (paired) {
    if ((m != 1 && m != 4) || n != 260 || k != 8192)
      throw std::runtime_error("wrong HC pair test dimensions");
    std::copy_n(w.begin(), k, w.begin() + 256 * k);
  }
  DeviceBuffer a(x.size()), b(w.size()), out(result.size());
  Check(cudaMemcpy(a.data, x.data(), x.size() * 2, cudaMemcpyHostToDevice));
  Check(cudaMemcpy(b.data, w.data(), w.size() * 2, cudaMemcpyHostToDevice));
  if (paired) {
    const auto* inject = b.data + 256 * k;
    auto* gate = out.data + m * 256;
    if (OrderedHcPair(a.data, b.data, inject + 1, out.data, gate, nullptr, m) ||
        OrderedHcPair(a.data, b.data, inject, out.data, nullptr, nullptr, m) ||
        OrderedHcPair(a.data, b.data, inject, out.data, gate, nullptr, 2) ||
        !OrderedHcPair(a.data, b.data, inject, out.data, gate, nullptr, m))
      throw std::runtime_error("ordered HC pair validation failed");
  } else {
    if (OrderedProjection(a.data + 1, b.data, out.data, m, n, k, nullptr) ||
        OrderedProjection(a.data, b.data, out.data, m, n, k - 1, nullptr) ||
        !OrderedProjection(a.data, b.data, out.data, m, n, k, nullptr))
      throw std::runtime_error("ordered projection validation failed");
  }
  Check(cudaMemcpy(result.data(), out.data, result.size() * 2,
                   cudaMemcpyDeviceToHost));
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
      const int index = !paired ? i * n + j
                        : j < 256 ? i * 256 + j
                                  : m * 256 + i * 4 + j - 256;
      if (expected != result[index])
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

// Exercise full, partial and zero overlap. The reference runs each target
// row separately and the draft's original per-expert host loop.
void CheckExpertGroups(const Model& model, const mtp::MtpModel& draft) {
  constexpr int kWidth = 2048, kSlots = 8, kRows = 4;
  constexpr int kLanes = kWidth * kRows;
  const int base[kSlots] = {255, 0, 129, 33, 254, 14, 1, 128};
  uint16_t x[kLanes];
  int32_t ids[kRows * kSlots];
  float probs[kRows * kSlots];
  for (int i = 0; i < kLanes; ++i)
    x[i] = ((i * 17 % 5) < 2 ? 0x8000 : 0) | (0x3c00 + i * 13 % 1024);
  for (int i = 0; i < kRows * kSlots; ++i)
    probs[i] = (1 + (i * 3 + i / kSlots) % kSlots) / 36.0f;
  DeviceBuffer in(kLanes), routes(sizeof(ids) / 2), weights(sizeof(probs) / 2),
      output(2 * kLanes);
  DeviceBuffer ws(quant::MoEWorkspace::RequiredBytes(kRows, kSlots, kWidth,
                                                     512) /
                  2);
  DeviceBuffer bf(mtp::MoeBf16WorkspaceBytes(1, kSlots, kWidth, 512, 256) / 2);
  auto* route = reinterpret_cast<int32_t*>(routes.data);
  auto* w = reinterpret_cast<float*>(weights.data);
  auto* out = reinterpret_cast<float*>(output.data);
  Check(cudaMemcpy(in.data, x, sizeof(x), cudaMemcpyHostToDevice));
  Check(cudaMemcpy(w, probs, sizeof(probs), cudaMemcpyHostToDevice));
  auto read = [&](int lanes) {
    std::vector<uint32_t> bits(lanes);
    Check(cudaMemcpy(bits.data(), out, lanes * sizeof(float),
                     cudaMemcpyDeviceToHost));
    for (int i = 0; i < lanes; i += kWidth) {
      bool active = false;
      for (int j = i; j < i + kWidth; ++j) {
        const auto v = std::bit_cast<float>(bits[j]);
        if (!std::isfinite(v)) throw std::runtime_error("nonfinite expert");
        active |= v != 0;
      }
      if (!active) throw std::runtime_error("empty expert output");
    }
    return bits;
  };
  OrderedProjectionScope ordered(true);
  runtime::PrefillKernelScope decode(false);
  for (int overlap : {8, 4, 0}) {
    for (int t = 0; t < kRows; ++t) {
      for (int i = 0; i < kSlots; ++i) {
        const int s = (i + t) % kSlots;
        ids[t * kSlots + i] = s < overlap ? base[s] : 64 + t * kSlots + s;
      }
    }
    Check(cudaMemcpy(route, ids, sizeof(ids), cudaMemcpyHostToDevice));
    for (int l : {0, 19, 39}) {
      auto project = [&](int rows) {
        Check(cudaMemset(out, 0, kLanes * sizeof(float)));
        for (int t = 0; t < kRows; t += rows)
          Check(quant::MoERoutedForward(
              in.data + t * kWidth, route + t * kSlots, w + t * kSlots,
              out + t * kWidth, model.layers.at(l).routed, ws.data,
              model.d_ws, model.ws_bytes, rows, kSlots, nullptr));
        return read(kLanes);
      };
      if (project(1) != project(kRows))
        throw std::runtime_error("grouped NVFP4 expert mismatch");
    }
    auto routed = [&](bool generic) {
      runtime::PrefillKernelScope scope(generic);
      Check(cudaMemset(out, 0, kWidth * sizeof(float)));
      Check(mtp::MoeBf16RoutedForward(
          in.data, route, w, out, draft.moe, bf.data, model.d_ws,
          model.ws_bytes, 1, kSlots, nullptr));
      return read(kWidth);
    };
    if (routed(true) != routed(false))
      throw std::runtime_error("device BF16 expert mismatch");
    std::printf("experts overlap=%d target_lanes=24576 draft_lanes=2048\n",
                overlap);
  }
}

// Compare the real one-layer draft extend with the public all-row forward.
// The caller consumes g and the winning vocabulary ID, plus all caches.
void VerifyDraft(const Model& model) {
  auto cfg = mtp::MtpConfig::ForFamily(model.cfg.family);
  cfg.max_len = 2048;
  cfg.max_prefill = 512;
  cfg.initial_scratch_capacity = 4;
  cfg.mtp_dir = model.mtp_dir;
  mtp::MtpModel draft;
  Check(mtp::LoadMtp(cfg, model.head.embed_tokens, model.head.lm_head, &draft,
                     nullptr));
  const auto release = [](mtp::MtpModel* m) { m->Free(); };
  std::unique_ptr<mtp::MtpModel, decltype(release)> cleanup(&draft, release);
  CheckExpertGroups(model, draft);
  constexpr int kLength = 1024;
  const int width = draft.hc_dim();
  std::vector<int32_t> ids(kLength);
  std::vector<int> positions(kLength);
  std::vector<uint16_t> hidden(kLength * width);
  uint32_t seed = 1732;
  for (int i = 0; i < kLength; ++i) {
    ids[i] = (197 * i + 11) % cfg.vocab;
    positions[i] = i;
  }
  for (auto& v : hidden) {
    seed = 1664525u * seed + 1013904223u;
    v = (seed & 0x8000u) | (0x3c00u + (seed >> 22));
  }
  DeviceBuffer trunk(hidden.size()), output(width),
      scores(cfg.max_prefill * cfg.vocab);
  DeviceBuffer sample(cfg.max_prefill * cfg.hs), multi(cfg.max_prefill * width);
  DeviceBuffer input(kLength * 2), pos(kLength * 2);
  auto* tokens = reinterpret_cast<int32_t*>(input.data);
  auto* offsets = reinterpret_cast<int*>(pos.data);
  Check(cudaMemcpy(tokens, ids.data(), ids.size() * sizeof(int32_t),
                   cudaMemcpyHostToDevice));
  Check(cudaMemcpy(offsets, positions.data(), positions.size() * sizeof(int),
                   cudaMemcpyHostToDevice));
  Check(cudaMemcpy(trunk.data, hidden.data(), hidden.size() * 2,
                   cudaMemcpyHostToDevice));
  const auto read = [](const uint16_t* src, size_t count) {
    std::vector<uint16_t> v(count);
    Check(cudaMemcpy(v.data(), src, count * 2, cudaMemcpyDeviceToHost));
    for (auto x : v)
      if ((x & 0x7f80) == 0x7f80) throw std::runtime_error("nonfinite draft");
    return v;
  };
  const auto cache = [&] {
    return std::array{read(draft.kv_cache, draft.kv_bytes / 2),
                      read(draft.idx_raw, draft.idx_bytes / 2),
                      read(draft.idx_comp, draft.idx_bytes / 2)};
  };
  bool equal = true;
  for (int n : {1, 2, 3, 4, 17, 129, 512, 513, 1006, 1024}) {
    Check(mtp::MtpResetState(draft, nullptr, 0));
    int last = 0;
    for (int i = 0; i < n; i += cfg.max_prefill) {
      const int count = std::min(n - i, cfg.max_prefill);
      Check(mtp::MtpForward(draft, tokens + i, offsets + i,
                            trunk.data + i * width, sample.data, multi.data,
                            scores.data, count, nullptr));
      last = count - 1;
    }
    const auto state = cache();
    const auto g = read(multi.data + last * width, width);
    const auto best = Best(read(scores.data + last * cfg.vocab, cfg.vocab));
    if (std::ranges::all_of(g, [](auto v) { return (v & 0x7fff) == 0; }))
      throw std::runtime_error("empty draft residual");
    const auto check = [&](bool finalize, bool capture) {
      Check(mtp::MtpResetState(draft, nullptr, 0));
      Check(cudaMemset(output.data, 0xff, width * 2));
      int32_t first = -1;
      Check(mtp::MtpDraftExtend(draft, ids.data(), trunk.data, positions.data(),
                                n, finalize ? &first : nullptr,
                                finalize || capture ? output.data : nullptr,
                                nullptr, 0, finalize, capture));
      const auto actual = cache();
      const bool residual =
          !(finalize || capture) || read(output.data, width) == g;
      const bool token = finalize ? first == best : first == -1;
      std::printf("draft rows=%d mode=%s kv=%d raw=%d comp=%d g=%d id=%d\n", n,
                  finalize  ? "last"
                  : capture ? "snapshot"
                            : "cache",
                  state[0] == actual[0], state[1] == actual[1],
                  state[2] == actual[2], residual, token);
      equal &= actual == state && residual && token;
    };
    check(true, false);
    if (n == 129 || n == cfg.max_prefill) {
      check(false, true);
      check(false, false);
    }
  }
  if (!equal) throw std::runtime_error("draft extend differs from full rows");
}

// Compare the serving scheduler's T=1 and T=4 target paths. A committed
// prefix always includes the pending bonus token in addition to the drafts.
void VerifyRows(const std::string& root, bool draft) {
  if (std::getenv("Q4T_ABLATE_MOE_DECODE_T1") ||
      std::getenv("Q4T_MOE_DECODE_PERROW"))
    throw std::runtime_error("unset expert ablation for row verification");
  for (int n : {1, 32, 33, 256, 512, 640, 1023})
    CheckProjection(4, n, 2048);
  CheckProjection(4, 4, 8192);
  CheckProjection(4, 256, 8192);
  CheckProjection(4, 260, 8192, true);
  CheckProjection(4, 2048, 2048);
  CheckProjection(4, 2048, 4096);
  ModelConfig cfg;
  Check(runtime::ConfigureTextModel(root, &cfg));
  if (!cfg.IsQwen4Moe35B()) throw std::runtime_error("expected Qwen4-35B");
  cfg.max_len = 4096;
  cfg.max_prefill = 512;
  cfg.max_seq = 1;
  server::ServerOptions opts;
  opts.supplied_options = {"--mtp"};
  runtime::StartupPlan plan;
  Check(runtime::BuildStartupPlan(cfg, opts, &plan));
  ModelOwner owner;
  Check(owner.Load(cfg, nullptr));
  auto& model = owner.Get();
  Check(ModelReserveVerifyCheckpoints(model, 3));
  const int slot = 0;
  const int pos = 5;
  const int width = model.hc_dim();
  const std::array<int32_t, 10> ids{
      760, 6511, 314, 9338, 369, 9988, 314, 279, 45229, 20906};
  DeviceBuffer logits(4 * cfg.vocab), trunk(4 * width);
  const auto reset = [&] {
    ModelSequence seq;
    Check(ModelBeginSequence(model, &seq, nullptr, slot));
    Check(ModelPrefill(model, &seq, ids.data(), pos, nullptr, nullptr));
    Check(ModelEndSequence(&seq));
  };
  const auto single = [&](int i) {
    const int at = pos + i;
    Check(ModelDecodeBatchMulti(model, &ids[at], &at, &slot, &ids[at - 2], 1,
                                logits.data, nullptr, trunk.data));
  };
  const auto row = [](const DeviceBuffer& buffer, int i, int count) {
    std::vector<uint16_t> data(count);
    Check(cudaMemcpy(data.data(), buffer.data + i * count, count * 2,
                     cudaMemcpyDeviceToHost));
    for (auto v : data)
      if ((v & 0x7f80) == 0x7f80) throw std::runtime_error("nonfinite BF16");
    return data;
  };
  std::array<ModelStateSnapshot, 5> states;
  std::array<std::vector<uint16_t>, 5> outputs, residuals;
  reset();
  for (int i = 0; i < 5; ++i) {
    single(i);
    Check(ModelSnapshotState(model, &states[i], nullptr));
    outputs[i] = row(logits, 0, cfg.vocab);
    residuals[i] = row(trunk, 0, width);
  }
  bool equal = true;
  for (int accepted = 0; accepted <= 3; ++accepted) {
    reset();
    std::array<int32_t, 4> tokens;
    std::copy_n(ids.begin() + pos, 4, tokens.begin());
    std::fill(tokens.begin() + accepted + 1, tokens.end(), 3286);
    Check(ModelVerifyMulti(model, tokens.data(), &pos, &slot, ids.data(), pos,
                           1, 4, logits.data, nullptr, trunk.data));
    for (int i = 0; i <= accepted; ++i) {
      const bool hidden = row(trunk, i, width) == residuals[i];
      const bool scores = row(logits, i, cfg.vocab) == outputs[i];
      ModelStateSnapshot snap;
      if (i < 3) {
        Check(ModelSnapshotCheckpoint(model, i, &snap, nullptr));
      } else {
        Check(ModelSnapshotState(model, &snap, nullptr));
      }
      const auto& ref = states[i].data;
      if (ref.empty() || ref.size() != snap.data.size())
        throw std::runtime_error("invalid snapshot size");
      const auto first = std::mismatch(ref.begin(), ref.end(), snap.data.begin());
      const bool state = first.first == ref.end();
      std::printf("accept=%d row=%d trunk=%d logits=%d state=%d first=%td\n",
                  accepted, i, hidden, scores, state, first.first - ref.begin());
      equal &= hidden && scores && state;
    }
    if (accepted < 3)
      Check(ModelRestoreCheckpoint(model, accepted, nullptr, slot));
    ModelStateSnapshot snap;
    Check(ModelSnapshotState(model, &snap, nullptr));
    const bool restored = snap.data == states[accepted].data;
    single(accepted + 1);
    Check(ModelSnapshotState(model, &snap, nullptr));
    const bool next = snap.data == states[accepted + 1].data &&
                      row(logits, 0, cfg.vocab) == outputs[accepted + 1] &&
                      row(trunk, 0, width) == residuals[accepted + 1];
    std::printf("accept=%d restored=%d continued=%d\n", accepted, restored, next);
    equal &= restored && next;
  }
  if (!equal) throw std::runtime_error("T=4 differs from T=1");
  if (draft) VerifyDraft(model);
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
  CheckProjection(1, 260, 8192, true);
  CheckProjection(257, 4, 8192);
  CheckProjection(1, 8192, 2048);
  std::puts("ordered_projection=pass cases=14");
  ModelOwner owner;
  Check(owner.Load(cfg, nullptr));
  auto& model = owner.Get();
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
    const bool draft = std::string(argv[2]) == "--verify-draft";
    if (draft || std::string(argv[2]) == "--verify-rows") {
      VerifyRows(argv[1], draft);
    } else {
      Capture(argv[1], argv[2]);
    }
    return 0;
  } catch (const std::exception& e) {
    std::fprintf(stderr, "text capture: %s\n", e.what());
    return 1;
  }
}
