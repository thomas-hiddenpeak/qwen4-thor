// Link only the probe with --wrap. The production engine keeps its normal
// quota wrappers. Each process starts with a cold reduction path.
#include "q4t/model/model_head.h"

#include <array>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <vector>

namespace {
struct Block {
  void* pointer = nullptr;
  size_t bytes = 0;
};
std::array<Block, 8> blocks{};
bool observing = false;
size_t attempts = 0, reject = 0, live = 0, frees = 0;
}  // namespace

extern "C" cudaError_t __real_cudaMalloc(void**, size_t);
extern "C" cudaError_t __real_cudaFree(void*);

extern "C" cudaError_t __wrap_cudaMalloc(void** out, size_t bytes) {
  if (!observing) return __real_cudaMalloc(out, bytes);
  const bool fail = ++attempts == reject;
  std::printf("{\"allocation\":%zu,\"bytes\":%zu,\"denied\":%s}\n",
              attempts, bytes, fail ? "true" : "false");
  if (fail) return cudaErrorMemoryAllocation;
  const auto result = __real_cudaMalloc(out, bytes);
  if (result == cudaSuccess) {
    if (attempts > blocks.size()) std::abort();
    blocks[attempts - 1] = {*out, bytes};
    live += bytes;
  }
  return result;
}

extern "C" cudaError_t __wrap_cudaFree(void* ptr) {
  if (!observing || !ptr) return __real_cudaFree(ptr);
  for (auto& block : blocks) {
    if (block.pointer != ptr) continue;
    const auto result = __real_cudaFree(ptr);
    if (result == cudaSuccess) {
      ++frees;
      live -= block.bytes;
      block = {};
    }
    return result;
  }
  std::abort();
}

#define REQUIRE(x) do { if (!(x)) { std::fprintf(stderr, "line %d: %s\n", \
    __LINE__, #x); return 1; } } while (false)

int main(int argc, char** argv) {
  if (argc != 2 || std::strlen(argv[1]) != 1 ||
      *argv[1] < '0' || *argv[1] > '2') return 2;
  reject = *argv[1] - '0';
  constexpr int vocab = 248320;
  constexpr int max_rows = 257;  // Cross the legacy growth boundary.
  uint16_t* logits = nullptr;
  int32_t* output = nullptr;
  cudaStream_t stream;
  REQUIRE(cudaStreamCreateWithFlags(&stream, cudaStreamNonBlocking) ==
          cudaSuccess);
  REQUIRE(cudaMalloc(&logits, max_rows * vocab * sizeof(uint16_t)) ==
          cudaSuccess);
  REQUIRE(cudaMalloc(&output, max_rows * sizeof(int32_t)) == cudaSuccess);
  std::vector<int32_t> results(max_rows);
  std::vector<uint16_t> input(static_cast<size_t>(max_rows) * vocab, 0xbf80);
  for (int i = 0; i < max_rows; ++i) {
    input[i * vocab + (i * 997) % vocab] = 0x4000;
    input[(i + 1) * vocab - 1] = 0x4000;
  }
  REQUIRE(cudaMemcpyAsync(logits, input.data(), input.size() * 2,
                          cudaMemcpyHostToDevice, stream) == cudaSuccess);
  REQUIRE(cudaStreamSynchronize(stream) == cudaSuccess);
#ifndef LEGACY
  void* scratch = nullptr;
  const auto capacity = q4t::model::ArgmaxBf16WorkspaceBytes(max_rows, vocab);
  REQUIRE(cudaMalloc(&scratch, capacity) == cudaSuccess);
#endif
  int step = 0;
  for (int rows : {1, 1, max_rows, 1}) {
    ++step;
    observing = true;
#ifdef LEGACY
    auto status =
        q4t::model::ArgmaxBf16Rows(logits, rows, vocab, output, stream);
    const bool should_fail = step == 1 && reject != 0;
#else
    auto status = q4t::model::ArgmaxBf16Rows(logits, rows, vocab, output,
                                             scratch, capacity, stream);
    const bool should_fail = false;
#endif
    observing = false;
    REQUIRE(status.ok() == !should_fail);
    if (!should_fail) {
      REQUIRE(cudaMemcpyAsync(results.data(), output, rows * sizeof(int32_t),
                              cudaMemcpyDeviceToHost, stream) == cudaSuccess);
      REQUIRE(cudaStreamSynchronize(stream) == cudaSuccess);
      for (int i = 0; i < rows; ++i)
        REQUIRE(results[i] == (i * 997) % vocab);
    }
    std::printf("{\"step\":%d,\"rows\":%d,\"success\":%s,\"attempts\":%zu,"
                "\"frees\":%zu,\"live\":%zu}\n", step, rows,
                status.ok() ? "true" : "false", attempts, frees, live);
  }
#ifndef LEGACY
  REQUIRE(attempts == 0 && frees == 0 && live == 0);
  cudaGraph_t graph;
  cudaGraphExec_t exec;
  REQUIRE(cudaStreamBeginCapture(stream, cudaStreamCaptureModeThreadLocal) ==
          cudaSuccess);
  observing = true;
  REQUIRE(q4t::model::ArgmaxBf16Rows(logits, 4, vocab, output, scratch,
                                    capacity, stream).ok());
  observing = false;
  REQUIRE(cudaStreamEndCapture(stream, &graph) == cudaSuccess);
  REQUIRE(cudaGraphInstantiate(&exec, graph, 0) == cudaSuccess);
  for (int turn = 0; turn != 2; ++turn) {
    REQUIRE(cudaMemsetAsync(output, 0xff, sizeof(int32_t) * 4, stream) ==
            cudaSuccess);
    REQUIRE(cudaGraphLaunch(exec, stream) == cudaSuccess);
    REQUIRE(cudaMemcpyAsync(results.data(), output, 4 * sizeof(int32_t),
                            cudaMemcpyDeviceToHost, stream) == cudaSuccess);
    REQUIRE(cudaStreamSynchronize(stream) == cudaSuccess);
    for (int i = 0; i < 4; ++i) REQUIRE(results[i] == i * 997);
  }
  REQUIRE(cudaGraphExecDestroy(exec) == cudaSuccess);
  REQUIRE(cudaGraphDestroy(graph) == cudaSuccess);
  REQUIRE(cudaFree(scratch) == cudaSuccess);
  REQUIRE(attempts == 0 && frees == 0 && live == 0);
  std::puts("{\"graph_replays\":2}");
#endif
  // The probe owns legacy residuals only after all model operations finish.
  // Never call the legacy function again in this process.
  for (auto& block : blocks) {
    if (!block.pointer) continue;
    REQUIRE(__real_cudaFree(block.pointer) == cudaSuccess);
    live -= block.bytes;
    block = {};
  }
  REQUIRE(live == 0);
  REQUIRE(cudaFree(output) == cudaSuccess);
  REQUIRE(cudaFree(logits) == cudaSuccess);
  REQUIRE(cudaStreamDestroy(stream) == cudaSuccess);
  std::puts("{\"probe_cleanup\":true}");
  return 0;
}
