// Read completed layers in file order, using the cache's one staging buffer.
#pragma once

#include <array>
#include <chrono>
#include <cstddef>
#include <functional>
#include <utility>

#include "prefix_readback.h"
#include "q4t/model/model.h"
#include "q4t/status.h"

namespace q4t::server::detail {

class PrefixCheckpoints {
 public:
  PrefixCheckpoints() = default;
  PrefixCheckpoints(const PrefixCheckpoints&) = delete;
  PrefixCheckpoints& operator=(const PrefixCheckpoints&) = delete;
  ~PrefixCheckpoints() { Close(); }

  std::array<model::PrefillLayerEvent, 5> markers{
      {{12}, {24}, {32}, {36}, {39}}};
  std::array<size_t, 40> ends{};
  std::function<Status()> finish;
  int prefix = 0;
  size_t waves = 0;
  size_t copied = 0;
  double producer_ms = 0;
  double wait_ms = 0;
  bool committed = false;

  // A clean refusal leaves prefix zero and uses ordinary synchronous saving.
  cudaError_t Open(int boundary, bool continuation = false) noexcept {
    if (continuation) {
      markers[0].layers = 24;
      markers[1].layers = 28;
    }
    for (auto& point : markers) {
      error_ = cudaPeekAtLastError();
      if (error_ != cudaSuccess) return Close();
      cudaEvent_t event = nullptr;
      error_ = cudaEventCreateWithFlags(&event, cudaEventDisableTiming);
      if (error_ != cudaSuccess) {
        if (!event && error_ == cudaErrorMemoryAllocation)
          error_ = PrefixAllocationFailure();
        return Close();
      }
      if (!event) {
        error_ = cudaErrorInvalidValue;
        return Close();
      }
      point.event = event;
    }
    prefix = boundary;
    return cudaSuccess;
  }

  // Until the producer has made data available, no cache lock, staging
  // storage or worker can be used. Do not acquire a lease or evict entries.
  bool Start() noexcept {
    const auto& first = markers.front();
    if (!first.recorded || !first.event || first.error != cudaSuccess) {
      Note(first.error == cudaSuccess ? cudaErrorInvalidValue : first.error);
      return false;
    }
    const auto begin = std::chrono::steady_clock::now();
    Note(cudaEventSynchronize(first.event));
    producer_ms = std::chrono::duration<double, std::milli>(
                      std::chrono::steady_clock::now() - begin)
                      .count();
    started_ = error_ == cudaSuccess;
    return started_;
  }

  cudaError_t Close() noexcept {
    Note(reader_.Close());
    for (auto& point : markers) {
      Note(point.error);
      if (auto event = std::exchange(point.event, nullptr))
        Note(cudaEventDestroy(event));
    }
    return error_;
  }

  // The final layer and RoPE always follow the complete sequence commit.
  bool Valid(size_t ranges) const noexcept {
    size_t previous = 0;
    for (auto end : ends) {
      if (end <= previous || end >= ranges) return false;
      previous = end;
    }
    for (const auto& point : markers)
      if (!point.recorded || !point.event || point.error != cudaSuccess)
        return false;
    return started_ && finish && previous + 3 == ranges;
  }

  Status Before(size_t index) {
    if (!started_ || index != next_++)
      return Status::Fail("prefix range order");
    if (index < ready_ || committed) return Status();
    if (waves == markers.size()) {
      if (Close() != cudaSuccess) return Status::Fail("prefix event close");
      const auto result = finish();
      committed = result.ok();
      return result;
    }
    const auto& point = markers[waves];
    if (waves) {
      const auto begin = std::chrono::steady_clock::now();
      Note(cudaEventSynchronize(point.event));
      wait_ms += std::chrono::duration<double, std::milli>(
                     std::chrono::steady_clock::now() - begin)
                     .count();
    }
    if (error_ != cudaSuccess) return Status::Fail("prefix event wait");
    ready_ = ends[point.layers - 1];
    ++waves;
    return Status();
  }

  Status Copy(void* host, const void* state, size_t size) {
    if (!reader_.Copy(host, state, size))
      return Status::Fail(reader_.exhausted() ? "prefix stream capacity"
                                              : "prefix layer readback");
    copied += size;
    return Status();
  }

 private:
  void Note(cudaError_t error) noexcept {
    if (error_ == cudaSuccess) error_ = error;
  }

  PrefixReadback reader_;
  bool started_ = false;
  cudaError_t error_ = cudaSuccess;
  size_t next_ = 0;
  size_t ready_ = 0;
};

}  // namespace q4t::server::detail
