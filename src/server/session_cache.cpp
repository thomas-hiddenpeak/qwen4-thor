#include "q4t/server/session_cache.h"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>

#include "prefix_hash.h"

namespace q4t::server {
namespace {
constexpr size_t kAlignment = 4096;
constexpr size_t kSplitThreshold = 1 << 20;
size_t Aligned(size_t n) {
  return (n + kAlignment - 1) / kAlignment * kAlignment;
}

// Adjacent writes share one worker submission. The original padding, hash
// boundaries and digest order must still match the ordinary restore loop.
class PrefixGroup {
 public:
  bool Fits(size_t bytes) const {
    return count_ < sizes_.size() &&
           bytes <= SessionCache::kStagingBytes - bytes_;
  }
  size_t bytes() const { return bytes_; }
  size_t writes() const { return writes_; }
  void Append(size_t bytes) {
    sizes_[count_++] = bytes;
    bytes_ += bytes;
  }
  Status Flush(CacheIo& io, CacheFile file, const uint8_t* data, size_t end,
               PrefixHash& pair, std::vector<trace::Digest>& digests,
               const CacheIo::Cancel& cancel, SessionSaveTiming* timing) {
    if (!count_) return Status();
    std::array<trace::Digest, 2 * kMaxParts> pending;
    size_t n = 0;
    const std::span<const uint8_t> payload(data, bytes_);
    const auto verify = [&](const CacheIo::Cancel& stop) {
      size_t offset = 0;
      for (size_t i = 0; i < count_; ++i) {
        if (stop()) return false;
        const auto part = payload.subspan(offset, sizes_[i]);
        if (part.size() >= kSplitThreshold) {
          if (!pair.Compute(part, &pending[n], stop)) return false;
          ++n;
          pending[n++] = pair.second();
        } else {
          if (!trace::HashBytes(part, &pending[n], stop)) return false;
          ++n;
        }
        offset += part.size();
      }
      return offset == bytes_;
    };
    SessionSaveTiming::Scope span(timing, SessionSaveTiming::kWrite);
    auto status = io.WriteAndCheck(file, end - bytes_, payload, verify,
                                   cancel, timing);
    if (!status) return status;
    digests.insert(digests.end(), pending.begin(), pending.begin() + n);
    ++writes_;
    count_ = bytes_ = 0;
    return Status();
  }

 private:
  static constexpr size_t kMaxParts = 16;
  std::array<size_t, kMaxParts> sizes_;
  size_t count_ = 0;
  size_t bytes_ = 0;
  size_t writes_ = 0;
};
}  // namespace

void SessionCache::Entry::Close(const Cancel& cancel) noexcept {
  if (io) io->Close(file, cancel);
  file = {};
}
SessionCache::Entry::~Entry() { Close(); }
SessionCache::~SessionCache() {
  entries_.clear();
  io_.reset();
  std::free(staging_);
}

Status SessionCache::Open(const std::string& directory, int min_prefix,
                          size_t disk_budget, bool incremental,
                          bool create_directory, bool overlap_hash) {
  if (Enabled()) return Status::Fail("session cache already open");
  if (min_prefix < 1 || min_prefix > kMaxPrefix || !disk_budget ||
      disk_budget > kDiskBudget)
    return Status::Fail("session cache limits");
  void* buffer = nullptr;
  if (posix_memalign(&buffer, kAlignment, kStagingBytes)) {
    return Status::Fail("session cache staging allocation");
  }
  staging_ = buffer;
  io_ = std::make_unique<CacheIo>(CacheIoOptions{.directory = directory,
                                               .domain = domain_,
                                               .create_directory = create_directory});
  min_prefix_ = min_prefix;
  disk_budget_ = disk_budget;
  incremental_ = incremental;
  overlap_hash_ = overlap_hash && !incremental &&
                  domain_ == IsolatedWorkerDomain::kPrefixCache;
  const auto status = io_->Initialize();
  generation_ = io_->Health().generation;
  return status;
}

void SessionCache::Refresh() {
  if (!io_) return;
  const auto health = io_->Health();
  if (!health.available || health.generation != generation_) {
    // Metadata and anonymous files never survive an unconfirmed operation.
    // Active lease keys remain held until the original request releases them.
    entries_.clear();
    bytes_ = 0;
    generation_ = health.generation;
  }
}

bool SessionCache::Expired(const Entry& entry,
                           std::chrono::steady_clock::time_point now) {
  return now >= entry.expires;
}

void SessionCache::Touch(Entry* entry,
                         std::chrono::steady_clock::time_point now) {
  entry->used = now;
  entry->expires = std::min(
      entry->retention_end,
      std::max(entry->expires,
               now + std::chrono::seconds(entry->lifetime.read_refresh_seconds)));
}

bool SessionCache::Acquire(const std::string& key) {
  const std::lock_guard lock(mutex_);
  return Enabled() && busy_.size() < 32 && busy_.insert(key).second;
}
bool SessionCache::AcquireNew(const std::string& key,
                              int minimum_write_seconds) {
  const std::lock_guard lock(mutex_);
  Refresh();
  if (!Enabled() || busy_.size() >= 32 || busy_.contains(key) ||
      minimum_write_seconds < 0 || minimum_write_seconds > 86400)
    return false;
  const auto old = entries_.find(key);
  if (old != entries_.end()) {
    if (Expired(*old->second, std::chrono::steady_clock::now()))
      Erase(old);
    else if (minimum_write_seconds <= old->second->lifetime.write_seconds)
      return false;
    // A requested longer lifetime needs a real replacement write. Hold the
    // old entry until Save owns the replacement; a failed save becomes a miss.
  }
  return busy_.insert(key).second;
}

int SessionCache::MatchShared(const std::string& scope,
                              std::span<const int32_t> prompt, std::string* key,
                              SessionLayout layout,
                              std::span<const int> allowed_boundaries,
                              std::span<const SessionMediaBlock> media) {
  const std::lock_guard lock(mutex_);
  key->clear();
  Refresh();
  if (!Enabled() || busy_.size() >= 32 ||
      !std::is_sorted(allowed_boundaries.begin(), allowed_boundaries.end()))
    return 0;
  auto best = entries_.end();
  const auto now = std::chrono::steady_clock::now();
  const std::string group = scope + ':';
  for (auto it = entries_.begin(); it != entries_.end();) {
    if (busy_.contains(it->first)) {
      ++it;
      continue;
    }
    const auto& e = *it->second;
    if (Expired(e, now)) {
      auto expired = it++;
      Erase(expired);
      continue;
    }
    if (it->first.starts_with(group) && e.published && e.layout == layout &&
        e.prefix.size() <= prompt.size() &&
        SessionMediaMatches(e.media, media,
                            static_cast<int>(e.prefix.size()) - 1) &&
        (allowed_boundaries.empty() ||
         std::binary_search(allowed_boundaries.begin(),
                            allowed_boundaries.end(),
                            static_cast<int>(e.prefix.size()) - 1)) &&
        (best == entries_.end() ||
         e.prefix.size() > best->second->prefix.size()) &&
        std::equal(e.prefix.begin(), e.prefix.end() - 1, prompt.begin()))
      best = it;
    ++it;
  }
  if (best == entries_.end()) return 0;
  best->second->used = now;
  *key = best->first;
  busy_.insert(*key);
  return static_cast<int>(best->second->prefix.size()) - 1;
}
void SessionCache::Erase(Entries::iterator it, const Cancel& cancel) {
  bytes_ -= std::max(it->second->bytes, it->second->disk_charge);
  it->second->Close(cancel);
  entries_.erase(it);
}
void SessionCache::Release(const std::string& key, bool success) {
  const std::lock_guard lock(mutex_);
  Refresh();
  auto it = entries_.find(key);
  if (it != entries_.end() && !it->second->published) {
    if (success && !it->second->prepared_rows)
      it->second->published = true;
    else
      Erase(it);
  }
  // Reuse requires a complete Restore in this lease, never a previous one.
  it = entries_.find(key);
  if (it != entries_.end()) it->second->restored = false;
  busy_.erase(key);
}
size_t SessionCache::Bytes() const {
  const std::lock_guard lock(mutex_);
  return io_ && io_->Health().available ? bytes_ : 0;
}
int SessionCache::Match(const std::string& key, std::span<const int32_t> prompt,
                        SessionLayout layout,
                        std::span<const SessionMediaBlock> media) {
  const std::lock_guard lock(mutex_);
  Refresh();
  auto it = entries_.find(key);
  if (!busy_.contains(key) || it == entries_.end()) return 0;
  auto& entry = *it->second;
  const auto now = std::chrono::steady_clock::now();
  if (Expired(entry, now)) {
    Erase(it);
    return 0;
  }
  if (!entry.published || entry.layout != layout ||
      entry.prefix.size() > prompt.size() ||
      !SessionMediaMatches(entry.media, media,
                           static_cast<int>(entry.prefix.size()) - 1) ||
      !std::equal(entry.prefix.begin(), entry.prefix.end() - 1, prompt.begin()))
    return 0;
  entry.used = now;
  return static_cast<int>(entry.prefix.size()) - 1;
}

Status SessionCache::Transfer(Entry* entry,
                              std::span<const SessionRange> ranges,
                              const Copy& copy, const Cancel& cancel,
                              bool restore, SessionSaveTiming* timing,
                              KvPreparation kv) {
  size_t offset = 0;
  size_t block = 0;
  size_t digest_index = 0;
  PrefixHash pair;
  const bool staged = kv.previous || kv.ready;
  const bool overlap = overlap_hash_ && entry->layout == SessionLayout::kTarget;
  const bool grouped = overlap && !restore && !staged && entry->media.empty();
  PrefixGroup group;
  auto* buffer = static_cast<uint8_t*>(staging_);
  const auto flush = [&] {
    return group.Flush(*io_, entry->file, buffer, offset, pair, entry->digests,
                       cancel, timing);
  };
  for (const auto& range : ranges) {
    for (size_t start = 0; start < range.bytes;) {
      if (cancel()) return Status::Fail("session cache cancelled");
      const size_t size = std::min(kStagingBytes, range.bytes - start);
      const size_t disk_size = Aligned(size);
      // The in-process shared target cache has a fixed transfer policy for
      // its lifetime. Incremental and private layouts keep one digest per I/O.
      const bool split = overlap && disk_size >= kSplitThreshold;
      if (staged) {
        const size_t end = start + size;
        // Only full KV blocks below the committed high-water mark can
        // survive another chunk. Keep the canonical offsets, including
        // unfilled gaps for all mutable ranges. Strides are checked in Save.
        const auto complete = [&](int rows) {
          return size == kStagingBytes &&
                 end <= static_cast<size_t>(rows) * range.kv_row_bytes;
        };
        if (digest_index + 1 + split > entry->digests.size())
          return Status::Fail("session cache preparation digest count");
        if (complete(kv.previous) || (kv.ready && !complete(kv.ready))) {
          start = end;
          offset += disk_size;
          digest_index += 1 + split;
          ++block;
          continue;
        }
      }
      auto* state = static_cast<uint8_t*>(range.data) + start;
      if (restore) {
        if (!entry->offsets.empty() && block >= entry->offsets.size())
          return Status::Fail("session cache offset count");
        const size_t disk_offset =
            entry->offsets.empty() ? offset : entry->offsets[block];
        const auto read = io_->Read(
            entry->file, disk_offset,
            {static_cast<uint8_t*>(staging_), disk_size}, cancel);
        if (!read) return read;
        const std::span<const uint8_t> bytes{
            static_cast<uint8_t*>(staging_), disk_size};
        trace::Digest first;
        if (split) {
          if (!pair.Compute(bytes, &first, cancel))
            return Status::Fail("session cache verification cancelled");
        } else {
          first = trace::Sha256(bytes);
        }
        if (digest_index + 1 + split > entry->digests.size() ||
            first != entry->digests[digest_index] ||
            (split && pair.second() != entry->digests[digest_index + 1]))
          return Status::Fail("session cache checksum mismatch");
        const Status s = copy(staging_, state, size, true);
        if (!s.ok()) return s;
      } else {
        if (grouped && !group.Fits(disk_size)) {
          const auto status = flush();
          if (!status) return status;
          if (cancel()) return Status::Fail("session cache cancelled");
        }
        auto* dst = buffer + group.bytes();
        Status s;
        {
          SessionSaveTiming::Scope span(timing, SessionSaveTiming::kCopy);
          s = copy(dst, state, size, false);
        }
        if (!s.ok()) return s;
        {
          SessionSaveTiming::Scope span(timing, SessionSaveTiming::kPadding);
          std::memset(dst + size, 0, disk_size - size);
        }
        if (grouped) {
          group.Append(disk_size);
        } else {
          const std::span<const uint8_t> block_bytes{dst, disk_size};
          trace::Digest digest;
          if (!overlap) {
            SessionSaveTiming::Scope span(timing, SessionSaveTiming::kHash);
            digest = trace::Sha256(block_bytes);
          }
          {
            SessionSaveTiming::Scope span(timing, SessionSaveTiming::kWrite);
            s = overlap ? io_->WriteAndHash(entry->file, offset, block_bytes,
                                            &digest, cancel, timing,
                                            split ? &pair : nullptr)
                        : io_->Write(entry->file, offset, block_bytes, cancel);
          }
          if (!s) return s;
          if (staged) {
            entry->digests[digest_index] = digest;
            if (split) entry->digests[digest_index + 1] = pair.second();
            entry->prepared_bytes += disk_size;
          } else {
            entry->digests.push_back(digest);
            if (split) entry->digests.push_back(pair.second());
          }
        }
        if (timing) {
          timing->data_bytes += size;
          timing->disk_bytes += disk_size;
        }
      }
      start += size;
      offset += disk_size;
      ++block;
      digest_index += 1 + split;
    }
  }
  if (grouped) {
    const auto status = flush();
    if (!status) return status;
    std::fprintf(stderr,
                 "[prefix-group] blocks=%zu writes=%zu bytes=%zu hashes=%zu\n",
                 block, group.writes(), offset, entry->digests.size());
  }
  if (offset != entry->bytes || digest_index != entry->digests.size() ||
      (staged && !kv.ready && entry->prepared_bytes != offset))
    return Status::Fail("session cache layout mismatch");
  return Status();
}

// Recheck every byte, including recurrent state and the shifted draft tail.
// Equality only avoids disk writes; no tensor is assumed immutable. A private
// lease plus the cache/model locks excludes observers during in-place updates.
// Any failure destroys the detached file, so no partially updated entry can
// become visible. A file owns all blocks: no ancestor chains or shared fds.
Status SessionCache::SaveIncremental(Entry* entry,
                                     std::span<const SessionRange> ranges,
                                     const Copy& copy, const Cancel& cancel,
                                     SessionSaveTiming* timing) {
  std::vector<size_t> offsets;
  std::vector<trace::Digest> digests;
  offsets.reserve(8192);
  digests.reserve(8192);
  size_t old_block = 0;
  if (timing) timing->incremental = true;
  for (size_t r = 0; r < ranges.size(); ++r) {
    const auto& range = ranges[r];
    const size_t old_size = r < entry->sizes.size() ? entry->sizes[r] : 0;
    const size_t old_count = (old_size + kStagingBytes - 1) / kStagingBytes;
    for (size_t start = 0, part = 0; start < range.bytes;
         start += kStagingBytes, ++part) {
      if (cancel()) return Status::Fail("session cache cancelled");
      const size_t size = std::min(kStagingBytes, range.bytes - start);
      const size_t disk_size = Aligned(size);
      Status status;
      {
        SessionSaveTiming::Scope span(timing, SessionSaveTiming::kCopy);
        status = copy(staging_, static_cast<uint8_t*>(range.data) + start, size,
                      false);
      }
      if (!status.ok()) return status;
      {
        SessionSaveTiming::Scope span(timing, SessionSaveTiming::kPadding);
        std::memset(static_cast<uint8_t*>(staging_) + size, 0,
                    disk_size - size);
      }
      trace::Digest digest;
      {
        SessionSaveTiming::Scope span(timing, SessionSaveTiming::kHash);
        digest = trace::Sha256({static_cast<uint8_t*>(staging_), disk_size});
      }
      const bool existing = part < old_count;
      const size_t index = old_block + part;
      if (existing &&
          (index >= entry->offsets.size() || index >= entry->digests.size()))
        return Status::Fail("session cache incremental manifest");
      const size_t offset =
          existing ? entry->offsets[index] : entry->next_offset;
      if (!existing) entry->next_offset += kStagingBytes;
      const bool same = existing &&
                        size == std::min(kStagingBytes, old_size - start) &&
                        digest == entry->digests[index];
      if (same) {
        if (timing) {
          timing->reused_bytes += disk_size;
          ++timing->reused_blocks;
        }
      } else {
        if (cancel()) return Status::Fail("session cache cancelled");
        {
          SessionSaveTiming::Scope span(timing, SessionSaveTiming::kWrite);
          status = io_->Write(entry->file, offset,
                              {static_cast<uint8_t*>(staging_), disk_size},
                              cancel);
        }
        if (!status) return status;
        if (timing) {
          timing->data_bytes += size;
          timing->disk_bytes += disk_size;
        }
      }
      if (timing) timing->scanned_bytes += size;
      offsets.push_back(offset);
      digests.push_back(digest);
    }
    old_block += old_count;
  }
  if (cancel()) return Status::Fail("session cache cancelled");
  CacheFileStat st;
  const auto status = io_->Stat(entry->file, &st, cancel);
  if (!status) return status;
  const size_t allocated = st.allocated_bytes;
  if (allocated > entry->bytes + (size_t{64} << 20))
    return Status::Fail("session cache filesystem allocation limit");
  entry->disk_charge = std::max(entry->bytes, allocated);
  entry->offsets = std::move(offsets);
  entry->digests = std::move(digests);
  entry->sizes.clear();
  for (const auto& range : ranges) entry->sizes.push_back(range.bytes);
  if (timing) {
    timing->file_span = st.span_bytes;
    timing->allocated_bytes = allocated;
  }
  return Status();
}

Status SessionCache::Restore(const std::string& key,
                             std::span<const SessionRange> ranges,
                             const Copy& copy, const Cancel& cancel,
                             int32_t* d0, int32_t* pending,
                             SessionLayout layout, int* rope_delta) {
  const std::lock_guard lock(mutex_);
  Refresh();
  auto it = entries_.find(key);
  if (!busy_.contains(key) || it == entries_.end() || !it->second->published)
    return Status::Fail("session cache missing lease/entry");
  auto& entry = *it->second;
  if (Expired(entry, std::chrono::steady_clock::now())) {
    Erase(it, cancel);
    return Status::Fail("session cache expired before restore");
  }
  if (entry.layout != layout)
    return Status::Fail("session cache execution layout mismatch");
  if (!entry.media.empty() && !rope_delta)
    return Status::Fail("session cache visual position destination missing");
  if (ranges.size() != entry.sizes.size())
    return Status::Fail("session cache range count");
  for (size_t i = 0; i < ranges.size(); ++i)
    if (!ranges[i].data || ranges[i].bytes != entry.sizes[i])
      return Status::Fail("session cache range size");
  const Status s = Transfer(&entry, ranges, copy, cancel, true);
  if (s.ok() && d0) *d0 = entry.d0;
  if (s.ok() && pending) *pending = entry.prefix.back();
  if (s.ok() && rope_delta) *rope_delta = entry.rope_delta;
  if (s.ok()) {
    entry.restored = true;
    Touch(&entry, std::chrono::steady_clock::now());
  }
  if (!s.ok()) Erase(it, cancel);
  return s;
}

Status SessionCache::Save(const std::string& key,
                          std::span<const int32_t> prefix,
                          std::span<const SessionRange> ranges,
                          const Copy& copy, const Cancel& cancel, int32_t d0,
                          SessionSaveTiming* timing, SessionLayout layout,
                          SessionCacheLifetime lifetime,
                          std::span<const SessionMediaBlock> media,
                          int rope_delta, KvPreparation kv) {
  if (prefix.empty() || prefix.size() > kMaxPrefix + 1)
    return Status::Fail("session cache prefix limits");
  const int boundary = static_cast<int>(prefix.size()) - 1;
  const bool staged = kv.previous || kv.ready;
  if (staged &&
      (!overlap_hash_ || layout != SessionLayout::kTarget || !media.empty() ||
       rope_delta || d0 != -1 || prefix.back() != -1 || kv.previous < 0 ||
       kv.previous >= boundary || kv.ready >= boundary ||
       (kv.ready && kv.ready <= kv.previous)))
    return Status::Fail("session cache preparation boundary");
  const int media_count = SessionMediaPrefix(media, boundary);
  if (media_count < 0 || rope_delta > 0 || rope_delta < -boundary ||
      (!media_count && rope_delta != 0) ||
      (media_count && layout != SessionLayout::kTarget))
    return Status::Fail("session cache visual boundary/layout mismatch");
  if (lifetime.write_seconds <= 0 || lifetime.write_seconds > 86400 ||
      lifetime.read_refresh_seconds < 0 ||
      lifetime.read_refresh_seconds > 86400 || lifetime.max_age_seconds < 0 ||
      lifetime.max_age_seconds > 86400 ||
      (lifetime.max_age_seconds &&
       lifetime.write_seconds > lifetime.max_age_seconds))
    return Status::Fail("session cache lifetime limits");
  std::unique_lock<std::mutex> lock;
  {
    SessionSaveTiming::Scope span(timing, SessionSaveTiming::kCacheLock);
    lock = std::unique_lock<std::mutex>(mutex_);
  }
  Refresh();
  size_t bytes = 0;
  size_t blocks = 0;
  size_t split_blocks = 0;
  std::unique_ptr<Entry> entry;
  struct PendingCleanup {
    std::unique_ptr<Entry>& entry;
    const Cancel& cancel;
    ~PendingCleanup() {
      if (entry) entry->Close(cancel);
    }
  } cleanup{entry, cancel};
  {
    SessionSaveTiming::Scope span(timing, SessionSaveTiming::kMetadata);
    if (!busy_.contains(key) || prefix.size() <= size_t(min_prefix_) ||
        prefix.size() > kMaxPrefix + 1 || ranges.empty())
      return Status::Fail("session cache save admission");
    if ((incremental_ || staged) && ranges.size() > 1024)
      return Status::Fail("session cache incremental range limit");
    for (const auto& range : ranges) {
      if (!range.data || !range.bytes || range.bytes > disk_budget_ ||
          Aligned(range.bytes) > disk_budget_ - bytes)
        return Status::Fail("session cache save range/budget");
      bytes += Aligned(range.bytes);
      blocks += (range.bytes + kStagingBytes - 1) / kStagingBytes;
      if (staged) {
        if (range.kv_row_bytes &&
            (range.bytes % range.kv_row_bytes ||
             range.bytes / range.kv_row_bytes != size_t(boundary)))
          return Status::Fail("session cache preparation stride");
        split_blocks += range.bytes / kStagingBytes;
        split_blocks +=
            Aligned(range.bytes % kStagingBytes) >= kSplitThreshold;
      }
    }
    if ((incremental_ || staged) && blocks > 8192)
      return Status::Fail("session cache incremental block limit");
    auto old = entries_.find(key);
    if (kv.previous || (old != entries_.end() && old->second->prepared_rows)) {
      if (old == entries_.end() || !kv.previous ||
          old->second->prepared_rows != kv.previous)
        return Status::Fail("session cache preparation lost");
      bytes_ -= std::max(old->second->bytes, old->second->disk_charge);
      entry = std::move(old->second);
      entries_.erase(old);
      old = entries_.end();
      if (entry->published || entry->sources.size() != ranges.size() ||
          !std::equal(prefix.begin(), prefix.end(), entry->prefix.begin(),
                      entry->prefix.end()))
        return Status::Fail("session cache preparation identity");
      for (size_t i = 0; i < ranges.size(); ++i) {
        const auto& src = entry->sources[i];
        if (src.data != ranges[i].data || src.bytes != ranges[i].bytes ||
            src.kv_row_bytes != ranges[i].kv_row_bytes)
          return Status::Fail("session cache preparation changed");
      }
    }
    if (incremental_ && old != entries_.end()) {
      const auto& prior = *old->second;
      bool eligible =
          prior.published && prior.restored && prior.layout == layout &&
          !prior.offsets.empty() && prior.sizes.size() == ranges.size() &&
          prior.prefix.size() <= prefix.size() &&
          SessionMediaMatches(prior.media, media,
                              static_cast<int>(prior.prefix.size()) - 1) &&
          std::equal(prior.prefix.begin(), prior.prefix.end() - 1,
                     prefix.begin());
      for (size_t i = 0; eligible && i < ranges.size(); ++i)
        eligible = ranges[i].bytes >= prior.sizes[i];
      if (eligible) {
        bytes_ -= std::max(prior.bytes, prior.disk_charge);
        entry = std::move(old->second);
        entries_.erase(old);
        entry->published = false;
        entry->restored = false;
      }
    }
    // The old prefix is no longer needed by this request after restoration.
    // Losing a cache entry on a failed replacement is a miss, never stale
    // reuse.
    if (auto old = entries_.find(key); old != entries_.end())
      Erase(old, cancel);
    // Reserve bounded filesystem allocation overhead before writing. The
    // final charge uses fstat, including unwritten extents, never sparse EOF.
    const size_t reserve = incremental_ ? (size_t{64} << 20) : 0;
    if (bytes > disk_budget_ || reserve > disk_budget_ - bytes)
      return Status::Fail("session cache incremental disk reserve");
    while (entries_.size() >= kMaxEntries ||
           bytes + reserve > disk_budget_ - bytes_) {
      auto victim = entries_.end();
      for (auto it = entries_.begin(); it != entries_.end(); ++it) {
        if (busy_.contains(it->first)) continue;
        if (victim == entries_.end() || it->second->used < victim->second->used)
          victim = it;
      }
      if (victim == entries_.end()) return Status::Fail("session cache full");
      Erase(victim, cancel);
    }
  }
  if (!entry) entry = std::make_unique<Entry>();
  if (!entry->file.id) {
    SessionSaveTiming::Scope span(timing, SessionSaveTiming::kOpen);
    const auto status = io_->Create(&entry->file, cancel);
    if (!status) return status;
    entry->io = io_.get();
    generation_ = entry->file.generation;
  }
  {
    SessionSaveTiming::Scope span(timing, SessionSaveTiming::kMetadata);
    entry->bytes = bytes;
    entry->d0 = d0;
    entry->layout = layout;
    entry->media.assign(media.begin(), media.begin() + media_count);
    entry->rope_delta = rope_delta;
    if (!kv.previous) entry->prefix.assign(prefix.begin(), prefix.end());
    entry->used = std::chrono::steady_clock::now();
    if (staged && !kv.previous) {
      entry->sources.assign(ranges.begin(), ranges.end());
      entry->digests.resize(blocks + split_blocks);
    }
    entry->prepared_rows = kv.ready;
    if (!kv.ready) entry->sources.clear();
    if (!incremental_ && !kv.previous)
      for (const auto& range : ranges) entry->sizes.push_back(range.bytes);
  }
  Status s =
      incremental_ ? SaveIncremental(entry.get(), ranges, copy, cancel, timing)
                   : Transfer(entry.get(), ranges, copy, cancel, false, timing,
                              kv);
  if (s && !incremental_) {
    CacheFileStat stat;
    s = io_->Stat(entry->file, &stat, cancel);
    if (s && staged &&
        (stat.span_bytes > bytes || (!kv.ready && stat.span_bytes != bytes)))
      s = Status::Fail("session cache preparation file size");
    if (s) {
      entry->disk_charge = std::max(bytes, size_t(stat.allocated_bytes));
      if (entry->disk_charge > disk_budget_ - bytes_)
        s = Status::Fail("session cache actual disk allocation limit");
      if (timing) {
        timing->file_span = stat.span_bytes;
        timing->allocated_bytes = stat.allocated_bytes;
      }
    }
  }
  if (!s.ok()) {
    SessionSaveTiming::Scope span(timing, SessionSaveTiming::kCleanup);
    // A cancellation can precede Write dispatch (for example while hashing).
    // Do not turn its cleanup into an uncancellable close on a stalled worker.
    entry->Close(cancel);
    entry.reset();
    return s;
  }
  SessionSaveTiming::Scope span(timing, SessionSaveTiming::kPublish);
  entry->lifetime = lifetime;
  entry->used = std::chrono::steady_clock::now();
  entry->expires = entry->used + std::chrono::seconds(lifetime.write_seconds);
  entry->retention_end = lifetime.max_age_seconds
                            ? entry->used +
                                  std::chrono::seconds(lifetime.max_age_seconds)
                            : std::chrono::steady_clock::time_point::max();
  bytes_ += std::max(bytes, entry->disk_charge);
  entries_.emplace(key, std::move(entry));
  return Status();
}

}  // namespace q4t::server
