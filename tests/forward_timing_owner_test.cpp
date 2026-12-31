// Host-only ownership test. No CUDA context, stream or event is created.
// Link the counting test functions below instead of linking the CUDA runtime.
#include <cuda_runtime.h>

#include <array>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>
#include <thread>

#include "src/model/forward_timing.cuh"

namespace {
using q4t::model::ForwardTiming;
using q4t::model::HcMixSubTiming;
using q4t::model::LayerSubTiming;
using q4t::quant::MoESubTiming;

struct Counts {
  std::array<unsigned char, 128> live{};
  int fail_at = -1;
  int attempts = 0;
  int created = 0;
  int destroyed = 0;
  int waits = 0;
};
thread_local Counts counts;

void Require(bool ok) {
  if (!ok) std::abort();
}

void Done() {
  Require(counts.created == counts.destroyed);
  for (auto bit : counts.live) Require(!bit);
  Require(!LayerSubTiming::Instance().active);
  Require(LayerSubTiming::Instance().ev.empty());
  Require(!MoESubTiming::Instance().active());
  Require(!HcMixSubTiming::Instance().active());
}

void Forward(bool main, bool sub, bool qsa, bool report, bool raise) {
  ForwardTiming events;
  if (!events.Begin(1, main, sub, int(qsa))) return;
  if (main) Require(events[0] && events[5]);
  if (sub) {
    auto& layer = LayerSubTiming::Instance();
    auto& moe = MoESubTiming::Instance();
    auto& hc = HcMixSubTiming::Instance();
    layer.Mark(0, 0, 0, nullptr);
    moe.Start(1, nullptr);
    hc.Start(2, nullptr);
    if (raise) throw std::runtime_error("layer failed");
    if (!report) return;
    hc.Stop(2, nullptr);
    moe.Stop(1, nullptr);
    layer.Mark(0, 0, 1, nullptr);
  }
  if (report) events.ReportSubtiming(1);
}
}  // namespace

extern "C" cudaError_t cudaEventCreate(cudaEvent_t* event) {
  const int n = counts.attempts++;
  Require(n >= 0 && n < int(counts.live.size()));
  if (n == counts.fail_at) return cudaErrorMemoryAllocation;
  ++counts.created;
  counts.live[n] = 1;
  *event = reinterpret_cast<cudaEvent_t>(&counts.live[n]);
  return cudaSuccess;
}

extern "C" cudaError_t cudaEventDestroy(cudaEvent_t event) {
  auto* slot = reinterpret_cast<unsigned char*>(event);
  Require(slot && *slot == 1);
  *slot = 0;
  ++counts.destroyed;
  return cudaSuccess;
}

extern "C" cudaError_t cudaEventRecord(cudaEvent_t event, cudaStream_t) {
  Require(event && *reinterpret_cast<unsigned char*>(event) == 1);
  return cudaSuccess;
}

extern "C" cudaError_t cudaEventSynchronize(cudaEvent_t event) {
  ++counts.waits;
  Require(event && *reinterpret_cast<unsigned char*>(event) == 1);
  return cudaSuccess;
}

extern "C" cudaError_t cudaEventElapsedTime(float* time, cudaEvent_t,
                                             cudaEvent_t) {
  *time = 0;
  return cudaSuccess;
}

extern "C" cudaError_t cudaGetLastError() { return cudaSuccess; }
extern "C" const char* cudaGetErrorString(cudaError_t) { return "test"; }

int main() {
  Forward(false, false, false, true, false);
  Done();
  Require(!counts.attempts);
  for (int failure = 0; failure < 34; ++failure) {
    counts = {};
    counts.fail_at = failure;
    Forward(true, true, false, false, false);
    Done();
    Require(counts.attempts > failure && !counts.waits);
  }
  counts = {};
  Forward(true, false, false, false, false);
  Done();
  Require(counts.created == 6 && !counts.waits);
  counts = {};
  Forward(true, true, true, false, false);
  Done();
  Require(counts.created == 44 && !counts.waits);
  counts = {};
  bool caught = false;
  try {
    Forward(true, true, false, false, true);
  } catch (const std::runtime_error&) {
    caught = true;
  }
  Done();
  Require(caught && counts.created == 34 && !counts.waits);
  counts = {};
  {
    ForwardTiming first;
    Require(first.Begin(1, false, true, 0));
    std::thread other([] {
      Forward(true, true, false, true, false);
      Done();
      Require(counts.created == 34 && counts.waits == 3);
    });
    other.join();
    Require(LayerSubTiming::Instance().active && counts.created == 24);
    Require(MoESubTiming::Instance().active() &&
            HcMixSubTiming::Instance().active());
  }
  Done();
  counts = {};
  Forward(true, true, false, true, false);
  Done();
  Require(counts.created == 34 && counts.waits == 3);
  std::puts("PASS disabled, 34 creation failures, partial forward, QSA, "
            "exception, independent workers and clean follow-up");
}
