// Instantiate the reference and ordinary single-row paths together.
#include "../../src/model/full_attention.cu"

#include <array>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <vector>

namespace q4t::model {
namespace {

void Check(cudaError_t error) {
  if (error == cudaSuccess) return;
  std::fprintf(stderr, "CUDA failure %s\n", cudaGetErrorString(error));
  std::exit(1);
}

template <typename T>
struct DeviceArray {
  T* data = nullptr;
  explicit DeviceArray(const std::vector<T>& values) {
    const size_t bytes = values.size() * sizeof(T);
    Check(cudaMalloc(&data, bytes));
    Check(cudaMemcpy(data, values.data(), bytes, cudaMemcpyHostToDevice));
  }
  DeviceArray(const DeviceArray&) = delete;
  DeviceArray& operator=(const DeviceArray&) = delete;
  ~DeviceArray() { Check(cudaFree(data)); }
};

bool Compare(unsigned seed, bool extremes = false) {
  constexpr int kWidth = 16 * 256;
  constexpr int kTokens = 4096;
  constexpr int kPages = kTokens / kKvPageSize;
  constexpr int kKvStride = kTokens * 2 * 2 * 256;
  const std::vector<int> lengths = {0,    1,    2,    3,       7,    8,    15,
                                    16,   17,   31,   32,      33,   255,  256,
                                    257,  511,  1023, 1024,    1025, 2047, 2048,
                                    2049, 2050, 2051, kMaxTopk};
  const int rows = static_cast<int>(lengths.size());
  std::mt19937 random(seed);
  auto values = [&](size_t count) {
    std::vector<uint16_t> v(count);
    for (auto& x : v) {
      const uint32_t bits = random();
      x = static_cast<uint16_t>((bits & 0x8000) | (0x3c00 + bits % 1152));
      if (extremes) {
        // Signed zero, ties, small normal values and saturated softmax.
        constexpr uint16_t kMagnitudes[] = {0,      0x0080, 0x3380, 0x3f80,
                                            0x3f81, 0x4180, 0x4580, 0x4b80};
        x = static_cast<uint16_t>((bits & 0x8000) | kMagnitudes[bits % 8]);
      }
    }
    return v;
  };
  DeviceArray q(values(rows * kWidth)), kv(values(2 * kKvStride));
  DeviceArray gate(values(rows * kWidth));
  std::vector<int> slots(rows), table(2 * kTokens);
  std::vector<int> selected(rows * kMaxTopk, -1);
  for (int i = 0; i < kTokens; ++i) {
    const int page = i / kKvPageSize;
    table[i] = kPages - 1 - page;
    table[i + kTokens] = (page * 17 + 11) % kPages;
  }
  for (int i = 0; i < rows; ++i) {
    slots[i] = i & 1;
    for (int j = 0; j < lengths[i]; ++j) {
      selected[i * kMaxTopk + j] =
          j % 7 == 3 ? kTokens - 1 : random() % kTokens;
      if (extremes && j % 16 < 4)
        selected[i * kMaxTopk + j] = kKvPageSize - 1 + j % 2;
    }
  }
  DeviceArray ids(slots), pages(table), indices(selected), count(lengths);
  auto run = [&]<bool Parallel, bool Pipeline = false, bool KeyHead = false>(
                 const int* sequence, uint16_t fill) {
    std::vector<uint16_t> output(rows * kWidth + 2, fill);
    DeviceArray out(output);
    if constexpr (KeyHead) {
      key_head::Attention<<<dim3(rows, 2), 256>>>(
          q.data, kv.data, pages.data, indices.data, count.data, out.data + 1,
          gate.data, sequence, kKvStride, kTokens);
    } else if constexpr (Pipeline) {
      QsaPrefillPipeline<<<dim3(rows, 2), 256>>>(
          q.data, kv.data, pages.data, indices.data, count.data, out.data + 1,
          gate.data, sequence, kKvStride, kTokens);
    } else {
      SparseAttentionKernel<Parallel, 8><<<dim3(rows, 2), 256>>>(
          q.data, kv.data, pages.data, indices.data, count.data, out.data + 1,
          gate.data, 16, 2, 256, kMaxTopk, sequence, kKvStride, kTokens);
    }
    Check(cudaGetLastError());
    Check(cudaMemcpy(output.data(), out.data, output.size() * sizeof(uint16_t),
                     cudaMemcpyDeviceToHost));
    if (output.front() != fill || output.back() != fill) std::exit(2);
    output.pop_back();
    output.erase(output.begin());
    return output;
  };
  const auto single = run.operator()<false>(nullptr, 0x7fc0);
  const auto dual = run.operator()<false>(ids.data, 0x7fc0);
  if (single == dual) return false;
  if (single != run.operator()<true>(nullptr, 0x7fff) ||
      dual != run.operator()<true>(ids.data, 0x7fff) ||
      single != run.operator()<true, true>(nullptr, 0x7fc0) ||
      dual != run.operator()<true, true>(ids.data, 0x7fc0) ||
      single != run.operator()<true, false, true>(nullptr, 0x1234) ||
      dual != run.operator()<true, false, true>(ids.data, 0x1234))
    return false;
  constexpr size_t kBytes = sizeof(qsa_row::Workspace);
  constexpr int kGuard = 256;
  for (const auto* sequence : {static_cast<const int*>(nullptr),
                               static_cast<const int*>(ids.data)}) {
    const auto& expected = sequence ? dual : single;
    for (const uint8_t fill : {0x99, 0xff}) {
      std::vector<uint8_t> storage(kBytes + 2 * kGuard, fill);
      DeviceArray scratch(storage);
      std::vector<uint16_t> actual(rows * kWidth + 2, 0x7fff);
      DeviceArray out(actual);
      for (int r = rows - 1; r >= 0; --r) {
        const qsa_row::Selection selection{
            kv.data, pages.data, indices.data + r * kMaxTopk, count.data + r,
            sequence ? sequence + r : nullptr, kKvStride, kTokens};
        auto project = [&](size_t bytes) {
          return qsa_row::Run(q.data + r * kWidth, selection,
                              out.data + 1 + r * kWidth, gate.data + r * kWidth,
                              scratch.data + kGuard, bytes, nullptr);
        };
        if (project(kBytes - 1).ok() || !project(kBytes).ok()) return false;
      }
      Check(cudaMemcpy(actual.data(), out.data, actual.size() * sizeof(u16),
                       cudaMemcpyDeviceToHost));
      Check(cudaMemcpy(storage.data(), scratch.data, storage.size(),
                       cudaMemcpyDeviceToHost));
      if (actual.front() != 0x7fff || actual.back() != 0x7fff) return false;
      for (int i = 0; i < kGuard; ++i)
        if (storage[i] != fill || storage[kGuard + kBytes + i] != fill)
          return false;
      if (std::memcmp(expected.data(), actual.data() + 1,
                      expected.size() * sizeof(u16)))
        return false;
    }
  }
  return true;
}

}  // namespace
}  // namespace q4t::model

int main() {
  for (unsigned seed : {1u, 17u, 20261230u}) {
    if (!q4t::model::Compare(seed)) {
      std::fprintf(stderr, "QSA mismatch with seed %u\n", seed);
      return 1;
    }
  }
  std::puts("35B QSA passed 3 seeds, 25 lengths, single and paired slots");
  std::puts("pipelined rows=150 outputs=614400 guards=pass");
  std::puts("key-head rows=150 outputs=614400 guards=pass");
  if (!q4t::model::Compare(20270102u, true)) {
    std::fprintf(stderr, "QSA mismatch on extreme and page boundary inputs\n");
    return 1;
  }
  std::puts("key-head extremes rows=50 outputs=204800 guards=pass");
  std::printf("ordered rows=300 outputs=1228800 guards=pass scratch=%zu\n",
              sizeof(q4t::model::qsa_row::Workspace));
}
