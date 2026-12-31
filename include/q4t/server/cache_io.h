// Optional cache storage: all filesystem calls belong to an exec-only child.
// Requests own no file descriptors and wait only for bounded IPC receipts.
#pragma once

#include <chrono>
#include <cstdint>
#include <functional>
#include <memory>
#include <span>
#include <string>
#include <string_view>

#include "q4t/server/grammar_process.h"
#include "q4t/status.h"
#include "q4t/trace/sha256.h"

namespace q4t::server {

class SessionSaveTiming;
class PrefixHash;

struct CacheFile {
  uint64_t generation = 0;
  uint64_t id = 0;
};
struct CacheFileStat {
  uint64_t allocated_bytes = 0;
  uint64_t span_bytes = 0;
};
struct CacheIoOptions {
  std::string directory;
  IsolatedWorkerDomain domain = IsolatedWorkerDomain::kSessionCache;
  int timeout_ms = 2000;
  int backoff_ms = 500;
  int restart_window_ms = 60000;
  int restart_limit = 3;
  bool create_directory = false;
};
struct CacheIoHealth {
  std::string_view state = "disabled";
  bool configured = false;
  bool available = false;
  uint64_t generation = 0;
  uint64_t workers_started = 0;
  uint64_t workers_reaped = 0;
  uint64_t worker_rss_bytes = 0;
  uint64_t controller_failures = 0;
  int workers_active = 0;
  int worker_pid = -1;
};

class CacheIo {
 public:
  static constexpr size_t kBlockBytes = 8 << 20;
  static constexpr size_t kAlignment = 4096;
  static constexpr uint64_t kMaxFileSpan = uint64_t{64} << 30;
  using Cancel = std::function<bool()>;
  explicit CacheIo(CacheIoOptions options);
  ~CacheIo();
  CacheIo(const CacheIo&) = delete;
  CacheIo& operator=(const CacheIo&) = delete;
  Status Initialize(const Cancel& cancel = {});
  Status Create(CacheFile* file, const Cancel& cancel = {});
  Status Read(CacheFile file, uint64_t offset, std::span<uint8_t> output,
              const Cancel& cancel = {});
  // Consume the previous block synchronously on the caller while the
  // controller reads into its private payload. Replace output only if both
  // operations succeed. The callback must not retain the bounded checkpoint.
  using Consume = std::function<Status(const Cancel&)>;
  Status ReadNext(CacheFile file, uint64_t offset, std::span<uint8_t> output,
                  const Cancel& cancel, const Consume& consume);
  Status Write(CacheFile file, uint64_t offset, std::span<const uint8_t> input,
               const Cancel& cancel = {});
  // Hash the caller's original bytes while the worker writes its own copy.
  // When split is set, the first and second halves have distinct digests.
  // Both verification and writing must succeed before using either digest.
  Status WriteAndHash(CacheFile file, uint64_t offset,
                      std::span<const uint8_t> input, trace::Digest* digest,
                      const Cancel& cancel, SessionSaveTiming* timing,
                      PrefixHash* split = nullptr);
  Status Stat(CacheFile file, CacheFileStat* stat, const Cancel& cancel = {});
  // Cancellation must also bound failure cleanup. If the close cannot be
  // confirmed, retire that generation rather than retain an anonymous file.
  void Close(CacheFile file, const Cancel& cancel = {}) noexcept;
  CacheIoHealth Health() const;

#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  Status TruncateForTesting(CacheFile file);
  Status FailNextWriteForTesting();
#endif

 private:
  struct State;
  std::shared_ptr<State> state_;
  Status Dispatch(uint64_t operation, CacheFile file, uint64_t offset,
                  std::span<const uint8_t> input, std::span<uint8_t> output,
                  CacheFile* created, CacheFileStat* stat,
                  const Cancel& cancel, trace::Digest* digest = nullptr,
                  SessionSaveTiming* timing = nullptr,
                  PrefixHash* split = nullptr,
                  const Consume* consume = nullptr);
};

int MaybeRunCacheWorker(int argc, char** argv);
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
void DeferCacheSpawnForTesting(bool enabled);
void FailCacheControllerForTesting();
void FailCacheThreadStartForTesting();
void CacheWorkerEntryForTesting(std::string entry);
void CacheControllerWaitHookForTesting(
    std::function<void(std::string_view)> hook);
#endif
}  // namespace q4t::server
