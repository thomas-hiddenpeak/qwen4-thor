// Instantiate the same kernel body in a separate verification binary.
// Production code instantiates only the selected 35B specialization.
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

bool Compare(unsigned seed) {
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
    }
  }
  DeviceArray ids(slots), pages(table), indices(selected), count(lengths);
  auto run = [&]<bool Parallel>(const int* sequence, uint16_t fill) {
    std::vector<uint16_t> output(rows * kWidth + 2, fill);
    DeviceArray out(output);
    SparseAttentionKernel<Parallel, 8><<<dim3(rows, 2), 256>>>(
        q.data, kv.data, pages.data, indices.data, count.data, out.data + 1,
        gate.data, 16, 2, 256, kMaxTopk, sequence, kKvStride, kTokens);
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
  return single == run.operator()<true>(nullptr, 0x7fff) &&
         dual == run.operator()<true>(ids.data, 0x7fff);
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
}
