// A transfer owns at most one helper. Only the calling thread invokes the
// cancellation callback or communicates with the cache controller.
#pragma once

#include <pthread.h>

#include <atomic>
#include <functional>
#include <semaphore>
#include <span>

#include "q4t/trace/sha256.h"

namespace q4t::server {

class PrefixHash {
 public:
  explicit PrefixHash(bool parallel = true) : attempted_(!parallel) {}
  PrefixHash(const PrefixHash&) = delete;
  PrefixHash& operator=(const PrefixHash&) = delete;
  ~PrefixHash() {
    if (started_) {
      input_ = {};
      ready_.release();
      pthread_join(thread_, nullptr);
    }
  }

  // Two consecutive, separately checked extents in one I/O. Both
  // digests include the original bytes, including any final alignment pad.
  // Callers consume neither digest until the entire operation succeeds.
  bool Compute(std::span<const uint8_t> bytes, trace::Digest* first,
               const std::function<bool()>& cancel) {
    if (!first || bytes.size() < 2) return false;
    const auto front = bytes.first(bytes.size() / 2);
    const auto back = bytes.subspan(front.size());
    if (!attempted_) Start();
    if (!started_) {
      try {
        return trace::HashBytes(front, first, cancel).ok() &&
               trace::HashBytes(back, &second_, cancel).ok();
      } catch (...) {
        return false;
      }
    }
    input_ = back;
    abort_.store(false);
    ready_.release();
    bool ok = false;
    try {
      ok = trace::HashBytes(front, first, cancel).ok();
    } catch (...) {
      // Never unwind past the caller's staging buffer with a live reader.
      ok = false;
    }
    if (!ok) abort_.store(true);
    done_.acquire();
    try {
      return ok && verified_ && !(cancel && cancel());
    } catch (...) {
      return false;
    }
  }

  const trace::Digest& second() const { return second_; }

 private:
  void Start() {
    attempted_ = true;
    pthread_attr_t attr;
    if (pthread_attr_init(&attr)) return;
    // Use a small fixed stack. The input is a view of the existing 8 MiB
    // staging buffer. No payload or callback is copied into the helper.
    if (pthread_attr_setstacksize(&attr, 256 << 10) == 0)
      started_ = pthread_create(&thread_, &attr, Run, this) == 0;
    pthread_attr_destroy(&attr);
  }

  static void* Run(void* context) {
    auto& self = *static_cast<PrefixHash*>(context);
    for (;;) {
      self.ready_.acquire();
      if (self.input_.empty()) return nullptr;
      try {
        const auto cancelled = [&] { return self.abort_.load(); };
        self.verified_ =
            trace::HashBytes(self.input_, &self.second_, cancelled).ok();
      } catch (...) {
        self.verified_ = false;
      }
      self.done_.release();
    }
  }

  bool attempted_ = false;
  bool started_ = false;
  pthread_t thread_{};
  std::binary_semaphore ready_{0}, done_{0};
  std::atomic<bool> abort_{false};
  std::span<const uint8_t> input_;
  trace::Digest second_{};
  bool verified_ = false;
};

}  // namespace q4t::server
