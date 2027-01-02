// Fixed-shape, single-token GDN and QSA layers in the opt-in 35B study.
#pragma once

#include <cuda_runtime.h>

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <string>

#include "q4t/runtime/cleanup_policy.h"
#include "q4t/status.h"

namespace q4t::model {

// The model owns the layer weights and state until Free. Its workspace is
// serialized. The caller also verifies the current stream's compact views
// are complete, even when replaying a graph from an earlier sequence.
class FixedDecodeGraphs {
 public:
  struct Key {
    const void* layer;
    const void* input;
    const void* output;
    const void* workspace;
    size_t bytes;
    const void* qkv;
    const void* z;
    const void* ssm;
    const void* conv;
    cudaStream_t stream;
    const int* sequence;
    int groups = 0;
    const int* positions = nullptr;
    const int* rope = nullptr;
    const void* kv = nullptr;
    const int* pages = nullptr;
    const void* raw = nullptr;
    const void* compressed = nullptr;
    const size_t* offsets = nullptr;
    bool operator==(const Key&) const = default;
  };

  FixedDecodeGraphs() = default;
  FixedDecodeGraphs(const FixedDecodeGraphs&) = delete;
  FixedDecodeGraphs& operator=(const FixedDecodeGraphs&) = delete;

  ~FixedDecodeGraphs() {
    for (auto& layer : cache_)
      for (auto& item : layer)
        if (item.exec)
          runtime::RequireCleanupSuccess(cudaGraphExecDestroy(item.exec),
                                         "cudaGraphExecDestroy");
    if (record_)
      runtime::RequireCleanupSuccess(cudaStreamDestroy(record_),
                                     "cudaStreamDestroy");
    std::fprintf(stderr,
                 "[fixed-graph] released layers=%llx nodes=%zu launches=%llu "
                 "reuse=%llu bypass=%llu failed=%d\n",
                 mask_, nodes_, launches_, reuse_, bypass_, int(failed_));
  }

  template <class Submit>
  Status Run(int index, const Key& key, Submit&& submit) {
    if (index < 0 || size_t(index) >= cache_.size() || failed_)
      return Status::Fail("invalid or failed fixed graph");
    // A layer is either linear or full for its entire lifetime. Retain
    // only one long-context shape. A different bound falls back to eager.
    const int slot = key.groups > 2048 ? 2 : int(key.groups > 512);
    auto& item = cache_[index][slot];
    const bool reuse = item.exec != nullptr;
    if (reuse && item.key != key) {
      ++bypass_;
      return submit(key.stream);
    }
    // No retry after a capture or launch error. A launch failure can
    // report asynchronous work that already changed recurrent state.
    failed_ = true;
    if (!reuse) {
      if (!record_) {
        const auto e = cudaStreamCreateWithFlags(&record_, cudaStreamNonBlocking);
        if (e != cudaSuccess) return Error("stream", e);
      }
      Capture capture;
      auto e = cudaStreamBeginCapture(record_, cudaStreamCaptureModeThreadLocal);
      if (e != cudaSuccess) return Error("begin", e);
      capture.active = record_;
      Status status = submit(record_);
      e = cudaStreamEndCapture(record_, &capture.graph);
      capture.active = nullptr;
      if (!status.ok()) return status;
      if (e != cudaSuccess) return Error("end", e);
      size_t count = 0;
      e = cudaGraphGetNodes(capture.graph, nullptr, &count);
      if (e != cudaSuccess) return Error("count", e);
      std::array<cudaGraphNode_t, 64> nodes{};
      if (!count || count > nodes.size())
        return Status::Fail("invalid fixed graph size");
      e = cudaGraphGetNodes(capture.graph, nodes.data(), &count);
      if (e != cudaSuccess) return Error("nodes", e);
      for (size_t i = 0; i < count; ++i) {
        cudaGraphNodeType type;
        e = cudaGraphNodeGetType(nodes[i], &type);
        if (e != cudaSuccess) return Error("type", e);
        if (type != cudaGraphNodeTypeKernel)
          return Status::Fail("non-kernel fixed graph node");
      }
      e = cudaGraphInstantiate(&item.exec, capture.graph, 0);
      if (e != cudaSuccess) return Error("instantiate", e);
      item.key = key;
      nodes_ += count;
      mask_ |= 1ull << index;
    }
    const auto e = cudaGraphLaunch(item.exec, key.stream);
    if (e != cudaSuccess) return Error("launch", e);
    ++launches_;
    reuse_ += reuse;
    failed_ = false;
    return {};
  }

 private:
  static Status Error(const char* stage, cudaError_t error) {
    return Status::Fail(std::string("fixed graph ") + stage + ": " +
                        cudaGetErrorString(error));
  }
  struct Entry {
    Key key{};
    cudaGraphExec_t exec = nullptr;
  };
  struct Capture {
    cudaStream_t active = nullptr;
    cudaGraph_t graph = nullptr;
    ~Capture() {
      if (active)
        runtime::RequireCleanupSuccess(cudaStreamEndCapture(active, &graph),
                                       "cudaStreamEndCapture");
      if (graph)
        runtime::RequireCleanupSuccess(cudaGraphDestroy(graph),
                                       "cudaGraphDestroy");
    }
  };

  std::array<std::array<Entry, 3>, 40> cache_{};
  cudaStream_t record_ = nullptr;
  unsigned long long mask_ = 0, launches_ = 0, reuse_ = 0, bypass_ = 0;
  size_t nodes_ = 0;
  bool failed_ = false;
};

}  // namespace q4t::model
