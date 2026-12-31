// Own one forward's diagnostic events. The same calling thread records and
// reports them. A failed forward must not carry a partial trace into the next.
#pragma once

#include <cuda_runtime.h>

#include <cstddef>
#include <vector>

#include "q4t/model/hc_mix_subtiming.h"
#include "q4t/model/layer_subtiming.h"
#include "q4t/quant/moe_subtiming.h"

namespace q4t::model {

class ForwardTiming {
 public:
  ForwardTiming() = default;
  ForwardTiming(const ForwardTiming&) = delete;
  ForwardTiming& operator=(const ForwardTiming&) = delete;

  ~ForwardTiming() {
    if (subtiming_) {
      LayerSubTiming::Instance().Discard();
      quant::MoESubTiming::Instance().Discard();
      HcMixSubTiming::Instance().Discard();
    }
    for (auto event : events_) cudaEventDestroy(event);
  }

  bool Begin(int layers, bool timing, bool subtiming, int qsa_layers) {
    if (timing) {
      const size_t count = 2 * (static_cast<size_t>(layers) + 2);
      events_.reserve(count);
      for (size_t i = 0; i < count; ++i) {
        cudaEvent_t event = nullptr;
        if (cudaEventCreate(&event) != cudaSuccess) return false;
        events_.push_back(event);
      }
    }
    if (subtiming) {
      subtiming_ = true;
      LayerSubTiming::Instance().Begin(layers, qsa_layers);
      quant::MoESubTiming::Instance().Begin();
      HcMixSubTiming::Instance().Begin();
    }
    return true;
  }

  void ReportSubtiming(int tokens) {
    if (!subtiming_) return;
    LayerSubTiming::Instance().Report(tokens);
    quant::MoESubTiming::Instance().Report(tokens);
    HcMixSubTiming::Instance().Report(tokens);
    subtiming_ = false;
  }

  cudaEvent_t operator[](size_t index) const { return events_[index]; }

 private:
  std::vector<cudaEvent_t> events_;
  bool subtiming_ = false;
};

}  // namespace q4t::model
