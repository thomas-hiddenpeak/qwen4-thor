#pragma once

#include <chrono>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <span>
#include <string>
#include <vector>

#include "q4t/status.h"
#include "q4t/server/cache_io.h"
#include "q4t/server/session_media.h"
#include "q4t/server/session_save_timing.h"
#include "q4t/trace/sha256.h"

namespace q4t::server {

struct SessionRange {
  void* data;
  size_t bytes;
  // Only append-only KV ranges have this stride. Other states (including
  // recurrent state and index buffers) are read at the final boundary.
  size_t kv_row_bytes = 0;
  // A storage hint only. The destination always receives the original bytes.
  bool bf16 = false;
};

// Under the same model/slot lease, save whole blocks below the committed
// row cursor. A zero ready cursor finishes an existing snapshot.
struct KvPreparation {
  int previous = 0;
  int ready = 0;
};

// One private lease covers both layouts; switching layouts is a cache miss.
enum class SessionLayout { kMtp, kTarget };

struct SessionCacheLifetime {
  int write_seconds = 1800;
  int read_refresh_seconds = 1800;
  // Zero retains the legacy sliding lifetime. API-managed entries apply a
  // finite total retention cap independently of the recent-access timestamp.
  int max_age_seconds = 0;
};

// Capability-keyed prefix snapshots with isolated filesystem I/O. Device copies
// by the caller, which must own the model scratch/slot until Transfer returns.
// CPU contracts use the same storage path with a checked host-copy callback.
class SessionCache {
 public:
  static constexpr size_t kStagingBytes = 8 << 20;
  static constexpr size_t kRamBudget = 32 << 20;
  static constexpr size_t kDiskBudget = size_t{24} << 30;
  static constexpr size_t kMaxEntries = 8;
  static constexpr int kMinPrefix = 8192;
  static constexpr int kMaxPrefix = 262144;
  using Copy = std::function<Status(void* host, void* state, size_t bytes,
                                    bool restore)>;
  using Cancel = std::function<bool()>;
  // Under the model and cache locks, wait for each range before copying.
  // The caller must drain the producer on any early return. No reentrancy.
  using BeforeRange = std::function<Status(size_t)>;

  explicit SessionCache(IsolatedWorkerDomain domain =
                            IsolatedWorkerDomain::kSessionCache)
      : domain_(domain) {}
  ~SessionCache();
  SessionCache(const SessionCache&) = delete;
  SessionCache& operator=(const SessionCache&) = delete;
  Status Open(const std::string& directory, int min_prefix = kMinPrefix,
              size_t disk_budget = kDiskBudget, bool incremental = false,
              bool create_directory = false, bool overlap_hash = false);
  // Configuration is distinct from availability: a failed optional worker
  // must not reject ordinary generation, including requests with session IDs.
  bool Enabled() const { return staging_ && io_; }
  CacheIoHealth Health() const { return io_ ? io_->Health() : CacheIoHealth{}; }
  bool Acquire(const std::string& key);
  // Shared snapshots use scope + ':' + SHA256(prefix) as the key. A selected
  // entry is leased until Release, including the interval before Restore.
  bool AcquireNew(const std::string& key, int minimum_write_seconds = 0);
  int MatchShared(const std::string& scope, std::span<const int32_t> prompt,
                  std::string* key, SessionLayout layout = SessionLayout::kMtp,
                  std::span<const int> allowed_boundaries = {},
                  std::span<const SessionMediaBlock> media = {});
  void Release(const std::string& key, bool success);
  int Match(const std::string& key, std::span<const int32_t> prompt,
            SessionLayout layout = SessionLayout::kMtp,
            std::span<const SessionMediaBlock> media = {});
  Status Restore(const std::string& key, std::span<const SessionRange> ranges,
                 const Copy& copy, const Cancel& cancel, int32_t* d0,
                 int32_t* pending = nullptr,
                 SessionLayout layout = SessionLayout::kMtp,
                 int* rope_delta = nullptr);
  Status Save(const std::string& key, std::span<const int32_t> prefix,
              std::span<const SessionRange> ranges, const Copy& copy,
              const Cancel& cancel, int32_t d0,
              SessionSaveTiming* timing = nullptr,
              SessionLayout layout = SessionLayout::kMtp,
              SessionCacheLifetime lifetime = {},
              std::span<const SessionMediaBlock> media = {},
              int rope_delta = 0, KvPreparation kv = {},
              const BeforeRange& before = {});
  size_t Bytes() const;

 private:
  friend struct SessionCacheTestPeer;
  struct Entry {
    CacheFile file;
    CacheIo* io = nullptr;
    size_t bytes = 0;
    size_t disk_charge = 0;
    bool published = false;
    bool restored = false;
    // Incremental files reserve sparse 8 MiB slots. A packed staged
    // target instead appends each complete block once, in readiness order.
    // In either case offsets are indexed by logical block number.
    size_t next_offset = 0;
    std::vector<size_t> offsets;
    // For packed shared targets, a zero length marks an unwritten block.
    // bytes stays the full logical charge, including alignment.
    std::vector<uint32_t> stored;
    size_t stored_bytes = 0;
    // Early writes keep the canonical digest order, even when the physical
    // order differs. Pointers are valid only under the caller's slot lease.
    int prepared_rows = 0;
    size_t prepared_bytes = 0;
    std::vector<SessionRange> sources;
    int32_t d0 = -1;
    SessionLayout layout = SessionLayout::kMtp;
    std::vector<SessionMediaBlock> media;
    int rope_delta = 0;
    // Last element is not in target state. MTP stores its shifted pending
    // token; target-only snapshots store -1. Match leaves one input row to
    // recompute logits under the new request's sampler and constraints.
    std::vector<int32_t> prefix;
    std::vector<size_t> sizes;
    std::vector<trace::Digest> digests;
    std::chrono::steady_clock::time_point used;
    SessionCacheLifetime lifetime;
    std::chrono::steady_clock::time_point expires;
    std::chrono::steady_clock::time_point retention_end;
    void Close(const Cancel& cancel = {}) noexcept;
    ~Entry();
  };
  using Entries = std::map<std::string, std::unique_ptr<Entry>>;
  void Refresh();
  static bool Expired(const Entry& entry,
                      std::chrono::steady_clock::time_point now);
  static void Touch(Entry* entry, std::chrono::steady_clock::time_point now);
  void Erase(Entries::iterator it, const Cancel& cancel = {});
  Status SaveIncremental(Entry* entry, std::span<const SessionRange> ranges,
                         const Copy& copy, const Cancel& cancel,
                         SessionSaveTiming* timing);
  Status Transfer(Entry* entry, std::span<const SessionRange> ranges,
                  const Copy& copy, const Cancel& cancel, bool restore,
                  SessionSaveTiming* timing = nullptr, KvPreparation kv = {},
                  const BeforeRange& before = {});
  mutable std::mutex mutex_;
  IsolatedWorkerDomain domain_;
  std::unique_ptr<CacheIo> io_;
  uint64_t generation_ = 0;
  void* staging_ = nullptr;
  size_t bytes_ = 0;
  int min_prefix_ = kMinPrefix;
  size_t disk_budget_ = kDiskBudget;
  bool incremental_ = false;
  bool overlap_hash_ = false;
  Entries entries_;
  std::set<std::string> busy_;
};

// Construct before slot admission. Every exit releases the same-session lease;
// only successful HTTP completion publishes a newly saved snapshot.
struct SessionLease {
  SessionCache* cache = nullptr;
  std::string key;
  bool success = false;
  ~SessionLease() {
    if (cache) cache->Release(key, success);
  }
};

}  // namespace q4t::server
