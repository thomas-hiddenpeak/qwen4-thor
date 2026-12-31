#include "q4t/server/session_cache.h"

#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <thread>

#include "../src/server/prefix_hash.h"
#include "q4t/io/json.h"
#include "q4t/server/cache_health.h"
#include "q4t/test.h"

namespace q4t::server {
struct SessionCacheTestPeer {
  static auto& Checks(SessionCache& cache, const std::string& key) {
    return cache.entries_.at(key)->digests;
  }
  static void Age(SessionCache& cache, const std::string& key,
                  std::chrono::seconds elapsed) {
    const std::lock_guard lock(cache.mutex_);
    auto& entry = *cache.entries_.at(key);
    entry.used -= elapsed;
    entry.expires -= elapsed;
    if (entry.lifetime.max_age_seconds) entry.retention_end -= elapsed;
  }
  static std::chrono::steady_clock::time_point Expiry(SessionCache& cache,
                                                     const std::string& key) {
    const std::lock_guard lock(cache.mutex_);
    return cache.entries_.at(key)->expires;
  }
  static bool AtRetentionEnd(SessionCache& cache, const std::string& key) {
    const std::lock_guard lock(cache.mutex_);
    const auto& entry = *cache.entries_.at(key);
    return entry.expires == entry.retention_end;
  }
  static bool Recover(SessionCache& cache) {
    const auto end = std::chrono::steady_clock::now() + std::chrono::seconds(2);
    while (std::chrono::steady_clock::now() < end) {
      if (cache.io_->Initialize()) return true;
      std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    return false;
  }
};
}  // namespace q4t::server

namespace {
using namespace q4t::server;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
namespace fs = std::filesystem;
struct Fixture {
  std::string path;
  std::vector<int32_t> prefix = std::vector<int32_t>(8193, 78);
  std::vector<uint8_t> data =
      std::vector<uint8_t>(SessionCache::kStagingBytes + 71, 91);
  std::vector<SessionRange> Ranges() { return {{data.data(), data.size()}}; }
  Fixture() {
    const auto* output = std::getenv("Q4T_TEST_OUTPUT_DIR");
    auto root =
        fs::absolute(output ? output : ".q4t-work/session-isolation-host");
    fs::create_directories(root);
    path = (root / "session-XXXXXX").string();
    if (!mkdtemp(path.data())) throw std::runtime_error("session directory");
  }
};
const auto Copy = [](void* host, void* state, size_t bytes, bool restore) {
  std::memcpy(restore ? state : host, restore ? host : state, bytes);
  return q4t::Status();
};
const auto Active = [] { return false; };
}  // namespace

Q4T_TEST(session_media_restores_identity_and_nonzero_rope_offset) {
  Fixture f;
  f.prefix = {8, 1, 1, 1, 1, 9, -1};
  f.data.resize(64);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path, 1));
  std::vector<SessionMediaBlock> media{{1, 5, {}}};
  media[0].identity[0] = 1;
  Q4T_CHECK(cache.Acquire("client:private"));
  Q4T_CHECK(cache.Save("client:private", f.prefix, f.Ranges(), Copy, Active, -1,
                       nullptr, SessionLayout::kTarget, {}, media, -2));
  cache.Release("client:private", true);
  Q4T_CHECK(cache.Acquire("client:private"));
  Q4T_CHECK(cache.Match("client:private", f.prefix, SessionLayout::kTarget) ==
            0);
  Q4T_CHECK(cache.Match("client:private", f.prefix, SessionLayout::kTarget,
                        media) == 6);
  auto different = media;
  different[0].identity[0] = 2;
  Q4T_CHECK(cache.Match("client:private", f.prefix, SessionLayout::kTarget,
                        different) == 0);
  int copies = 0;
  const auto tracked = [&](void* h, void* s, size_t n, bool restore) {
    ++copies;
    return Copy(h, s, n, restore);
  };
  Q4T_CHECK(!cache.Restore("client:private", f.Ranges(), tracked, Active,
                           nullptr, nullptr, SessionLayout::kTarget));
  Q4T_CHECK(copies == 0);
  std::fill(f.data.begin(), f.data.end(), 0);
  int delta = 999;
  Q4T_CHECK(cache.Restore("client:private", f.Ranges(), tracked, Active,
                          nullptr, nullptr, SessionLayout::kTarget, &delta));
  Q4T_CHECK(copies == 1 && delta == -2 &&
            f.data == std::vector<uint8_t>(64, 91));
  cache.Release("client:private", true);
  return true;
}

Q4T_TEST(session_media_shared_prefix_allows_append_but_preserves_scope) {
  Fixture f;
  f.prefix = {8, 1, 1, 1, 1, 9, -1};
  f.data.resize(64);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path, 1));
  std::vector<SessionMediaBlock> media{{1, 5, {}}};
  Q4T_CHECK(cache.AcquireNew("alpha:media"));
  Q4T_CHECK(cache.Save("alpha:media", f.prefix, f.Ranges(), Copy, Active, -1,
                       nullptr, SessionLayout::kTarget, {}, media, -2));
  cache.Release("alpha:media", true);
  const std::vector<int32_t> longer{8, 1, 1, 1, 1, 9, 8, 2, 2, 9};
  media.push_back({7, 9, {}});
  std::string key;
  Q4T_CHECK(cache.MatchShared("beta", longer, &key, SessionLayout::kTarget, {},
                              media) == 0);
  Q4T_CHECK(cache.MatchShared("alpha", longer, &key, SessionLayout::kMtp, {},
                              media) == 0);
  Q4T_CHECK(cache.MatchShared("alpha", longer, &key, SessionLayout::kTarget, {},
                              media) == 6 &&
            key == "alpha:media");
  cache.Release(key, true);
  media[0].identity[0] = 1;
  Q4T_CHECK(cache.MatchShared("alpha", longer, &key, SessionLayout::kTarget, {},
                              media) == 0);
  return true;
}

Q4T_TEST(session_media_partial_layout_and_offset_reject_before_io) {
  Fixture f;
  f.prefix = {8, 1, 1, 1, 1, 9, -1};
  f.data.resize(64);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path, 1) && cache.Acquire("key"));
  std::vector<SessionMediaBlock> media{{1, 5, {}}};
  int copies = 0;
  const auto tracked = [&](void* h, void* s, size_t n, bool restore) {
    ++copies;
    return Copy(h, s, n, restore);
  };
  Q4T_CHECK(!cache.Save("key", f.prefix, f.Ranges(), tracked, Active, -1,
                        nullptr, SessionLayout::kMtp, {}, media, -2));
  Q4T_CHECK(!cache.Save("key", f.prefix, f.Ranges(), tracked, Active, -1,
                        nullptr, SessionLayout::kTarget, {}, {}, -2));
  Q4T_CHECK(!cache.Save("key", f.prefix, f.Ranges(), tracked, Active, -1,
                        nullptr, SessionLayout::kTarget, {}, media, 1));
  Q4T_CHECK(!cache.Save("key", {f.prefix.data(), 4}, f.Ranges(), tracked,
                        Active, -1, nullptr, SessionLayout::kTarget, {}, media,
                        -2));
  Q4T_CHECK(copies == 0);
  Q4T_CHECK(cache.Save("key", f.prefix, f.Ranges(), tracked, Active, -1,
                       nullptr, SessionLayout::kTarget, {}, media, -2));
  cache.Release("key", false);
  Q4T_CHECK(cache.Acquire("key") &&
            cache.Match("key", f.prefix, SessionLayout::kTarget, media) == 0);
  cache.Release("key", false);
  return true;
}

Q4T_TEST(session_media_incremental_replacement_never_retains_old_identity) {
  Fixture f;
  f.prefix = {8, 1, 1, 1, 1, 9, -1};
  f.data.resize(64);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path, 1, 128 << 20, true));
  std::vector<SessionMediaBlock> old{{1, 5, {}}}, changed = old;
  changed[0].identity[0] = 3;
  Q4T_CHECK(cache.Acquire("key"));
  Q4T_CHECK(cache.Save("key", f.prefix, f.Ranges(), Copy, Active, -1, nullptr,
                       SessionLayout::kTarget, {}, old, -2));
  cache.Release("key", true);
  Q4T_CHECK(cache.Acquire("key"));
  int delta = 0;
  Q4T_CHECK(cache.Restore("key", f.Ranges(), Copy, Active, nullptr, nullptr,
                          SessionLayout::kTarget, &delta));
  std::fill(f.data.begin(), f.data.end(), 31);
  Q4T_CHECK(cache.Save("key", f.prefix, f.Ranges(), Copy, Active, -1, nullptr,
                       SessionLayout::kTarget, {}, changed, -2));
  cache.Release("key", true);
  Q4T_CHECK(cache.Acquire("key"));
  Q4T_CHECK(cache.Match("key", f.prefix, SessionLayout::kTarget, old) == 0);
  Q4T_CHECK(cache.Match("key", f.prefix, SessionLayout::kTarget, changed) == 6);
  std::fill(f.data.begin(), f.data.end(), 0);
  Q4T_CHECK(cache.Restore("key", f.Ranges(), Copy, Active, nullptr, nullptr,
                          SessionLayout::kTarget, &delta));
  Q4T_CHECK(delta == -2 && f.data == std::vector<uint8_t>(64, 31));
  cache.Release("key", true);
  return true;
}

Q4T_TEST(session_cache_long_ttl_survives_short_read_without_restarting_long_ttl) {
  Fixture f;
  f.data.resize(32);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path));
  Q4T_CHECK(cache.AcquireNew("scope:key"));
  Q4T_CHECK(cache.Save("scope:key", f.prefix, f.Ranges(), Copy, Active, 71,
                       nullptr, SessionLayout::kMtp, {43200, 1800, 86400}));
  cache.Release("scope:key", true);
  SessionCacheTestPeer::Age(cache, "scope:key", 31min);
  const auto expiry = SessionCacheTestPeer::Expiry(cache, "scope:key");
  std::string selected;
  Q4T_CHECK(cache.MatchShared("scope", f.prefix, &selected) == 8192);
  int32_t d0 = -1;
  Q4T_CHECK(cache.Restore(selected, f.Ranges(), Copy, Active, &d0));
  Q4T_CHECK(d0 == 71 && SessionCacheTestPeer::Expiry(cache, selected) == expiry);
  cache.Release(selected, true);
  SessionCacheTestPeer::Age(cache, selected, 12h);
  Q4T_CHECK(cache.MatchShared("scope", f.prefix, &selected) == 0);
  return true;
}

Q4T_TEST(session_cache_read_refresh_cannot_extend_total_retention) {
  Fixture f;
  f.data.resize(32);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path));
  Q4T_CHECK(cache.Acquire("same"));
  Q4T_CHECK(cache.Save("same", f.prefix, f.Ranges(), Copy, Active, 71, nullptr,
                       SessionLayout::kMtp, {1800, 1800, 3600}));
  cache.Release("same", true);
  for (int i = 0; i < 2; ++i) {
    SessionCacheTestPeer::Age(cache, "same", 25min);
    Q4T_CHECK(cache.Acquire("same") && cache.Match("same", f.prefix) == 8192);
    Q4T_CHECK(cache.Restore("same", f.Ranges(), Copy, Active, nullptr));
    cache.Release("same", true);
  }
  Q4T_CHECK(SessionCacheTestPeer::AtRetentionEnd(cache, "same"));
  SessionCacheTestPeer::Age(cache, "same", 11min);
  Q4T_CHECK(cache.Acquire("same") && cache.Match("same", f.prefix) == 0);
  cache.Release("same", false);
  return true;
}

Q4T_TEST(session_cache_lookup_only_reuses_requested_boundaries) {
  Fixture f;
  f.data.resize(32);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path) && cache.AcquireNew("scope:key"));
  Q4T_CHECK(cache.Save("scope:key", f.prefix, f.Ranges(), Copy, Active, 71));
  cache.Release("scope:key", true);
  std::string key;
  const std::vector<int> wrong = {4096}, exact = {8192};
  Q4T_CHECK(cache.MatchShared("scope", f.prefix, &key, SessionLayout::kMtp,
                              wrong) == 0 && key.empty());
  Q4T_CHECK(cache.MatchShared("scope", f.prefix, &key, SessionLayout::kMtp,
                              exact) == 8192 && key == "scope:key");
  cache.Release(key, true);
  return true;
}

Q4T_TEST(session_cache_lifetime_upgrade_requires_a_real_committed_replacement) {
  Fixture f;
  f.data.resize(32);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path) && cache.AcquireNew("scope:key"));
  Q4T_CHECK(cache.Save("scope:key", f.prefix, f.Ranges(), Copy, Active, 71));
  cache.Release("scope:key", true);
  Q4T_CHECK(!cache.AcquireNew("scope:key", 1800));
  Q4T_CHECK(cache.AcquireNew("scope:key", 43200));
  Q4T_CHECK(!cache.Save("scope:key", f.prefix, f.Ranges(), Copy, Active, 71,
                        nullptr, SessionLayout::kMtp, {43200, 1800, 3600}));
  cache.Release("scope:key", false);
  Q4T_CHECK(cache.AcquireNew("scope:key", 43200));
  Q4T_CHECK(cache.Save("scope:key", f.prefix, f.Ranges(), Copy, Active, 71,
                       nullptr, SessionLayout::kMtp, {43200, 1800, 86400}));
  cache.Release("scope:key", true);
  SessionCacheTestPeer::Age(cache, "scope:key", 31min);
  std::string selected;
  Q4T_CHECK(cache.MatchShared("scope", f.prefix, &selected) == 8192);
  cache.Release(selected, true);
  return true;
}

Q4T_TEST(session_cache_unavailable_directory_preserves_session_contract) {
  Fixture f;
  f.path += "/later";
  SessionCache cache;
  Q4T_CHECK(!cache.Open(f.path) && cache.Enabled());
  Q4T_CHECK(cache.Health().configured && !cache.Health().available);
  Q4T_CHECK(cache.Acquire("same") && !cache.Acquire("same"));
  Q4T_CHECK(cache.Match("same", f.prefix) == 0);
  const auto start = Clock::now();
  Q4T_CHECK(!cache.Save("same", f.prefix, f.Ranges(), Copy, Active, 71));
  Q4T_CHECK(Clock::now() - start <
            200ms);  // Backoff, no repeated filesystem wait.
  cache.Release("same", false);
  Q4T_CHECK(cache.Acquire("same"));
  fs::create_directory(f.path);
  chmod(f.path.c_str(), 0700);
  Q4T_CHECK(SessionCacheTestPeer::Recover(cache));
  Q4T_CHECK(cache.Save("same", f.prefix, f.Ranges(), Copy, Active, 71));
  Q4T_CHECK(cache.Match("same", f.prefix) == 0);
  cache.Release("same", true);
  Q4T_CHECK(cache.Acquire("same") && cache.Match("same", f.prefix) == 8192);
  return true;
}

Q4T_TEST(session_cache_partial_restore_loss_evicts_generation_and_rebuilds) {
  Fixture f;
  SessionCache cache;
  SessionCache prefix(IsolatedWorkerDomain::kPrefixCache);
  Q4T_CHECK(cache.Open(f.path) && prefix.Open(f.path));
  const auto prefix_pid = prefix.Health().worker_pid;
  Q4T_CHECK(cache.Acquire("same"));
  Q4T_CHECK(cache.Save("same", f.prefix, f.Ranges(), Copy, Active, 71));
  cache.Release("same", true);
  Q4T_CHECK(cache.Acquire("same"));
  const auto worker = cache.Health();
  Q4T_CHECK(prefix_pid > 0 && worker.worker_pid > 0 &&
            prefix_pid != worker.worker_pid);
  std::fill(f.data.begin(), f.data.end(), 0);
  int copies = 0;
  Clock::time_point stopped;
  const auto copy_and_stop = [&](void* host, void* state, size_t n,
                                 bool restore) {
    Copy(host, state, n, restore);
    if (++copies == 1) {
      if (kill(worker.worker_pid, SIGSTOP) != 0)
        return q4t::Status::Fail("owned worker pause");
      stopped = Clock::now();
    }
    return q4t::Status();
  };
  const auto start = Clock::now();
  int32_t d0 = -1;
  const auto status =
      cache.Restore("same", f.Ranges(), copy_and_stop, Active, &d0);
  const auto returned = Clock::now();
  Q4T_CHECK(stopped != Clock::time_point{});
  using Millis = std::chrono::duration<double, std::milli>;
  std::printf(
      "[CACHE_PARTIAL_RESTORE] healthy_ms=%.3f fault_ms=%.3f "
      "copies=%d d0=%d status=%s\n",
      Millis(stopped - start).count(), Millis(returned - stopped).count(),
      copies, static_cast<int>(d0), status.message().c_str());
  Q4T_CHECK(!status);
  Q4T_CHECK(copies == 1);
  Q4T_CHECK(d0 == -1);
  // The first block was read, verified and copied before the worker stopped.
  // The IPC deadline applies to the subsequent stalled read and its cleanup.
  Q4T_CHECK(returned - stopped < 2300ms);
  Q4T_CHECK(f.data.front() == 91 &&
            f.data.back() == 0);  // Actual partial copy.
  Q4T_CHECK(cache.Match("same", f.prefix) == 0 && cache.Bytes() == 0);
  Q4T_CHECK(
      !cache.Acquire("same"));  // Loss did not release another request's lease.
  Q4T_CHECK(prefix.Health().available &&
            prefix.Health().worker_pid == prefix_pid);
  // The caller must reset partial model state; this host oracle supplies a new
  // complete snapshot and verifies it survives only after a successful release.
  std::fill(f.data.begin(), f.data.end(), 37);
  Q4T_CHECK(SessionCacheTestPeer::Recover(cache));
  Q4T_CHECK(cache.Health().generation != worker.generation);
  Q4T_CHECK(cache.Save("same", f.prefix, f.Ranges(), Copy, Active, 93));
  cache.Release("same", true);
  Q4T_CHECK(cache.Acquire("same"));
  std::fill(f.data.begin(), f.data.end(), 0);
  Q4T_CHECK(cache.Restore("same", f.Ranges(), Copy, Active, &d0));
  Q4T_CHECK(d0 == 93 && f.data == std::vector<uint8_t>(
                                      SessionCache::kStagingBytes + 71, 37));
  return true;
}

Q4T_TEST(session_cache_cancelled_write_is_unpublished_and_not_replayed) {
  Fixture f;
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path) && cache.Acquire("same"));
  const auto old = cache.Health();
  // Pre-dispatch cancellation must not kill an untouched healthy cache.
  Q4T_CHECK(
      !cache.Save("same", f.prefix, f.Ranges(), Copy, [] { return true; }, 4));
  Q4T_CHECK(cache.Health().available &&
            cache.Health().worker_pid == old.worker_pid);
  int copies = 0;
  Clock::time_point paused;
  const auto copy_and_stop = [&](void* host, void* state, size_t n,
                                 bool restore) {
    Copy(host, state, n, restore);
    ++copies;
    paused = Clock::now();
    return kill(cache.Health().worker_pid, SIGSTOP) == 0
               ? q4t::Status()
               : q4t::Status::Fail("owned worker pause");
  };
  const auto cancelled = [&] { return copies && Clock::now() - paused > 30ms; };
  Q4T_CHECK(
      !cache.Save("same", f.prefix, f.Ranges(), copy_and_stop, cancelled, 4));
  Q4T_CHECK(Clock::now() - paused < 200ms && copies == 1);
  cache.Release("same", true);  // Even an erroneous success cannot publish it.
  Q4T_CHECK(cache.Acquire("same") && !cache.Match("same", f.prefix));
  Q4T_CHECK(SessionCacheTestPeer::Recover(cache));
  Q4T_CHECK(cache.Health().workers_started == 2 && copies == 1);
  Q4T_CHECK(!cache.Match("same", f.prefix) && cache.Bytes() == 0);
  return true;
}

Q4T_TEST(session_cache_cancellation_before_write_never_waits_for_cleanup) {
  Fixture f;
  f.data.resize(4096);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path) && cache.Acquire("same"));
  bool cancelled = false;
  int copies = 0;
  const auto copy_and_cancel = [&](void* host, void* state, size_t n,
                                   bool restore) {
    Copy(host, state, n, restore);
    ++copies;
    cancelled = true;
    return kill(cache.Health().worker_pid, SIGSTOP) == 0
               ? q4t::Status()
               : q4t::Status::Fail("owned worker pause");
  };
  const auto start = Clock::now();
  const auto status = cache.Save("same", f.prefix, f.Ranges(), copy_and_cancel,
                                  [&] { return cancelled; }, 4);
  const auto elapsed = Clock::now() - start;
  std::printf("[CACHE_CANCEL_BEFORE_WRITE] seconds=%.6f status=%s\n",
              std::chrono::duration<double>(elapsed).count(),
              status.message().c_str());
  Q4T_CHECK(!status && status.message() == "cache storage cancelled");
  Q4T_CHECK(elapsed < 200ms && copies == 1);
  cache.Release("same", true);
  Q4T_CHECK(cache.Acquire("same") && !cache.Match("same", f.prefix));
  Q4T_CHECK(SessionCacheTestPeer::Recover(cache));
  Q4T_CHECK(cache.Health().workers_started == 2 && copies == 1);
  Q4T_CHECK(cache.Bytes() == 0);
  return true;
}

namespace {
bool CancelledExisting(bool restore, bool incremental = false) {
  Fixture f;
  f.data.resize(4096);
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path, 1, 128 << 20, incremental) &&
            cache.Acquire("same"));
  Q4T_CHECK(cache.Save("same", f.prefix, f.Ranges(), Copy, Active, 4));
  cache.Release("same", true);
  Q4T_CHECK(cache.Acquire("same"));
  if (incremental) {
    // Take the existing entry into Save's local owner, including early exits.
    std::fill(f.data.begin(), f.data.end(), 0);
    int32_t d0 = -1;
    Q4T_CHECK(cache.Restore("same", f.Ranges(), Copy, Active, &d0));
    Q4T_CHECK(d0 == 4 && f.data == std::vector<uint8_t>(4096, 91));
  }
  Q4T_CHECK(kill(cache.Health().worker_pid, SIGSTOP) == 0);
  int copies = 0;
  const auto copy = [&](void* host, void* state, size_t n, bool reading) {
    ++copies;
    return Copy(host, state, n, reading);
  };
  const auto cancelled = [] { return true; };
  const auto start = Clock::now();
  int32_t d0 = -1;
  const auto status = restore
      ? cache.Restore("same", f.Ranges(), copy, cancelled, &d0)
      : cache.Save("same", f.prefix, f.Ranges(), copy, cancelled, 5);
  const auto elapsed = Clock::now() - start;
  std::printf("[CACHE_CANCEL_EXISTING] restore=%d seconds=%.6f status=%s\n",
              restore, std::chrono::duration<double>(elapsed).count(),
              status.message().c_str());
  Q4T_CHECK(!status && status.message().find("cancelled") != std::string::npos);
  Q4T_CHECK(elapsed < 200ms && copies == 0 && d0 == -1);
  cache.Release("same", true);
  Q4T_CHECK(cache.Acquire("same") && !cache.Match("same", f.prefix));
  Q4T_CHECK(SessionCacheTestPeer::Recover(cache));
  Q4T_CHECK(cache.Health().workers_started == 2 && cache.Bytes() == 0);
  return true;
}
}  // namespace

Q4T_TEST(session_cache_cancelled_restore_cleanup_never_waits) {
  return CancelledExisting(true);
}

Q4T_TEST(session_cache_cancelled_replacement_cleanup_never_waits) {
  return CancelledExisting(false);
}

Q4T_TEST(session_cache_cancelled_incremental_cleanup_never_waits) {
  return CancelledExisting(false, true);
}

Q4T_TEST(session_cache_health_is_optional_and_contains_no_private_content) {
  CacheIoHealth health;
  std::printf("[CACHE_HEALTH]%s\n", CacheIoHealthJson(health).c_str());
  q4t::io::Json value;
  Q4T_CHECK(q4t::io::ParseJson(CacheIoHealthJson(health), &value));
  Q4T_CHECK(!value.GetBool("configured") && !value.GetBool("available") &&
            !value.GetBool("readiness_dependency"));
  Fixture f;
  SessionCache cache;
  Q4T_CHECK(cache.Open(f.path));
  const auto text = CacheIoHealthJson(cache.Health());
  std::printf("[CACHE_HEALTH]%s\n", text.c_str());
  Q4T_CHECK(q4t::io::ParseJson(text, &value));
  Q4T_CHECK(value.GetBool("configured") && value.GetBool("available"));
  Q4T_CHECK(!value.GetBool("readiness_dependency") &&
            value.GetInt("buffer_payload_limit_bytes") ==
                3 * CacheIo::kBlockBytes + 4096);
  Q4T_CHECK(text.find(f.path) == std::string::npos && !value.Has("worker_pid"));
  return true;
}

Q4T_TEST(session_cache_target_prefix_overlapped_hash_padding_and_cancel) {
  Fixture f;
  SessionCache cache(IsolatedWorkerDomain::kPrefixCache);
  Q4T_CHECK(cache.Open(f.path, 1, 64 << 20, false, false, true));
  f.prefix.back() = -1;
  f.data.back() = 63;
  const auto expected = f.data;
  Q4T_CHECK(cache.Acquire("published"));
  Q4T_CHECK(cache.Save("published", f.prefix, f.Ranges(), Copy, Active, -1,
                       nullptr, SessionLayout::kTarget));
  cache.Release("published", true);
  Q4T_CHECK(cache.Acquire("published"));
  std::fill(f.data.begin(), f.data.end(), 0);
  int32_t pending = 17;
  Q4T_CHECK(cache.Restore("published", f.Ranges(), Copy, Active, nullptr,
                          &pending, SessionLayout::kTarget));
  Q4T_CHECK(pending == -1 && expected == f.data);
  cache.Release("published", false);

  Q4T_CHECK(cache.Acquire("cancelled"));
  int checkpoints = 0;
  bool copied = false;
  const auto fill = [&](void* host, void* state, size_t n, bool restore) {
    copied = true;
    return Copy(host, state, n, restore);
  };
  const auto stop = [&] { return copied && ++checkpoints >= 4; };
  Q4T_CHECK(!cache.Save("cancelled", f.prefix, f.Ranges(), fill, stop, -1,
                        nullptr, SessionLayout::kTarget));
  cache.Release("cancelled", true);
  Q4T_CHECK(checkpoints >= 4 && cache.Bytes() == 0);
  Q4T_CHECK(SessionCacheTestPeer::Recover(cache));
  Q4T_CHECK(cache.Acquire("cancelled"));
  Q4T_CHECK(!cache.Restore("cancelled", f.Ranges(), Copy, Active, nullptr,
                           &pending, SessionLayout::kTarget));
  cache.Release("cancelled", false);
  return true;
}

Q4T_TEST(target_prefix_pair_verifies_both_segments_and_cancels) {
  using namespace q4t;
  std::vector<uint8_t> data(8 << 20);
  for (size_t n = 0; n < data.size(); ++n)
    data[n] = static_cast<uint8_t>((n * 97 + 13) ^ (n >> 15));
  const auto thread = std::this_thread::get_id();
  for (bool serial : {true, false}) {
    PrefixHash pair(!serial);
    int count = 0;
    std::atomic<bool> wrong{false};
    const auto check = [&] {
      if (thread != std::this_thread::get_id()) wrong = true;
      return false;
    };
    for (size_t n : {size_t{2}, size_t{65537}, size_t{1048576}, data.size()}) {
      std::span<const uint8_t> block(data.data(), n);
      trace::Digest first{};
      const bool result = pair.Compute(block, &first, check);
      Q4T_CHECK(result && !wrong);
      Q4T_CHECK(first == trace::Sha256(block.first(n / 2)));
      Q4T_CHECK(pair.second() == trace::Sha256(block.subspan(n / 2)));
      Q4T_CHECK(!pair.Compute(block, &first, [] { return true; }));
      Q4T_CHECK(!pair.Compute(block, &first, [&]() -> bool {
        ++count;
        throw 1;
      }));
      Q4T_CHECK(pair.Compute(block, &first, check) && !wrong);
      Q4T_CHECK(pair.second() == trace::Sha256(block.subspan(n / 2)));
    }
    Q4T_CHECK(count == 4);
  }
  return true;
}

Q4T_TEST(target_prefix_groups_preserve_offsets_and_original_checksums) {
  Fixture f;
  SessionCache cache(IsolatedWorkerDomain::kPrefixCache);
  Q4T_CHECK(cache.Open(f.path, 1, 64 << 20, false, false, true));
  f.prefix.back() = -1;
  const std::string key = "scope:target-v1:group";
  constexpr auto layout = SessionLayout::kTarget;
  constexpr auto block = SessionCache::kStagingBytes;
  // Hit the descriptor limit, then fill one buffer exactly with two
  // padded pieces. The last range straddles a buffer boundary.
  std::vector<std::vector<uint8_t>> rows;
  for (size_t i = 0; i < 16; ++i) rows.emplace_back(i + 1, i + 17);
  rows.emplace_back((1 << 20) - 7, 65);
  rows.emplace_back((7 << 20) - 9, 99);
  rows.emplace_back(block + 3, 127);
  rows.back().back() = 251;
  const auto expected = rows;
  std::vector<SessionRange> ranges;
  std::vector<q4t::trace::Digest> hashes;
  for (auto& row : rows) {
    ranges.push_back({row.data(), row.size()});
    for (size_t start = 0; start < row.size(); start += block) {
      const auto n = std::min(block, row.size() - start);
      std::vector<uint8_t> padded((n + 4095) / 4096 * 4096);
      std::memcpy(padded.data(), row.data() + start, n);
      std::span<const uint8_t> input(padded);
      if (input.size() >= 1 << 20) {
        hashes.push_back(q4t::trace::Sha256(input.first(input.size() / 2)));
        input = input.subspan(input.size() / 2);
      }
      hashes.push_back(q4t::trace::Sha256(input));
    }
  }
  for (bool corrupt : {false, true}) {
    Q4T_CHECK(cache.Acquire(key));
    Q4T_CHECK(cache.Save(key, f.prefix, ranges, Copy, Active, -1, nullptr,
                         layout));
    cache.Release(key, true);
    auto& checks = SessionCacheTestPeer::Checks(cache, key);
    Q4T_CHECK(checks == hashes && checks.size() == 23);
    if (corrupt) checks[19][5] ^= 1;
    for (auto& row : rows) std::fill(row.begin(), row.end(), 0);
    size_t copied = 0;
    const auto unpack = [&](void* h, void* d, size_t n, bool restore) {
      ++copied;
      return Copy(h, d, n, restore);
    };
    Q4T_CHECK(cache.Acquire(key));
    auto result = cache.Restore(key, ranges, unpack, Active, nullptr, nullptr,
                                layout);
    Q4T_CHECK(result.ok() == !corrupt);
    if (corrupt) {
      Q4T_CHECK(copied == 17 && !rows[17][0] && cache.Bytes() == 0);
    } else {
      Q4T_CHECK(copied == 20 && rows == expected);
    }
    cache.Release(key, false);
  }
  return true;
}

Q4T_TEST(target_prefix_group_failure_never_publishes_a_partial_write) {
  Fixture f;
  SessionCache cache(IsolatedWorkerDomain::kPrefixCache);
  Q4T_CHECK(cache.Open(f.path, 1, 64 << 20, false, false, true));
  f.prefix.back() = -1;
  const std::string key = "scope:target-v1:aborted";
  constexpr auto layout = SessionLayout::kTarget;
  std::vector<SessionRange> ranges(18, {f.data.data(), 4095});
  for (bool fail_copy : {false, true}) {
    int copies = 0;
    const auto checked = [&](void* h, void* d, size_t n, bool restore) {
      if (++copies == 18 && fail_copy) return q4t::Status::Fail("copy");
      return Copy(h, d, n, restore);
    };
    const auto cancel = [&] { return !fail_copy && copies == 18; };
    Q4T_CHECK(cache.Acquire(key));
    Q4T_CHECK(!cache.Save(key, f.prefix, ranges, checked, cancel, -1, nullptr,
                          layout));
    cache.Release(key, true);
    Q4T_CHECK(copies == 18 && cache.Bytes() == 0);
    Q4T_CHECK(SessionCacheTestPeer::Recover(cache));
    Q4T_CHECK(cache.Acquire(key));
    Q4T_CHECK(cache.Match(key, f.prefix, layout) == 0);
    cache.Release(key, false);
  }
  return true;
}

Q4T_TEST(target_prefix_pair_corruption_is_rejected_before_copy) {
  Fixture f;
  SessionCache cache(IsolatedWorkerDomain::kPrefixCache);
  Q4T_CHECK(cache.Open(f.path, 1, 64 << 20, false, false, true));
  f.prefix.back() = -1;
  constexpr auto layout = SessionLayout::kTarget;
  f.data.resize((1 << 20) - 1);
  const std::string key = "scope:target-v1:pair";
  for (const auto index : {0, 1, 2, 3}) {
    std::fill(f.data.begin(), f.data.end(), 49);
    f.data[0] = 3;
    f.data.back() = 71;
    const auto original = f.data;
    Q4T_CHECK(cache.Acquire(key));
    Q4T_CHECK(cache.Save(key, f.prefix, f.Ranges(), Copy, Active, -1, nullptr,
                         layout));
    cache.Release(key, true);
    auto& digests = SessionCacheTestPeer::Checks(cache, key);
    Q4T_CHECK(digests.size() == 2);
    auto padded = original;
    padded.push_back(0);
    std::span<const uint8_t> input(padded);
    Q4T_CHECK(digests[0] == q4t::trace::Sha256(input.first(1 << 19)));
    Q4T_CHECK(digests[1] == q4t::trace::Sha256(input.subspan(1 << 19)));
    if (index < 2) digests[index][4] ^= 1;
    if (index == 2) digests.pop_back();
    Q4T_CHECK(cache.Acquire(key));
    std::fill(f.data.begin(), f.data.end(), 0);
    int copies = 0;
    const auto unpack = [&](void* a, void* b, size_t n, bool restore) {
      ++copies;
      return Copy(a, b, n, restore);
    };
    const auto status =
        cache.Restore(key, f.Ranges(), unpack, Active, nullptr, nullptr, layout);
    Q4T_CHECK(status.ok() == (index == 3) && copies == (index == 3));
    Q4T_CHECK(index == 3 ? original == f.data : cache.Bytes() == 0);
    cache.Release(key, false);
  }
  return true;
}
