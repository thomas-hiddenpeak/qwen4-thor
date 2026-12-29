// PLE SSD page reader implementation (io_uring).
#include "q4t/ple/page_reader.h"
#include "q4t/runtime/execution_progress.h"

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

#include "linux_read_ring.h"

namespace q4t {
namespace ple {

namespace {

// Max re-submit rounds per wave before failing closed (short-read fill +
// transient-error retry). 8 tolerates brief EAGAIN/EINTR bursts.
constexpr int kMaxReadRetries = 8;

uint64_t NowNs() {
  using namespace std::chrono;
  return static_cast<uint64_t>(
      duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count());
}

}  // namespace

struct PlePageReader::Impl {
  // File offsets are signed 64-bit bytes. At 4 KiB per page the upper
  // twelve bits of a page key are free to distinguish files in one ring.
  static_assert(kPageSize == 4096);
  static constexpr uint64_t kFileStride = uint64_t{1} << 52;
  struct File {
    std::string path;
    int fd = -1;
    uint64_t size = 0;
  };
  std::vector<File> files;
  std::vector<uint64_t> part_keys;
  ~Impl() {
    ring.Close();
    if (pool) munmap(pool, pool_len);
    for (const auto& file : files)
      if (file.fd >= 0) close(file.fd);
  }

  Status MapFile(const std::string& path, size_t* id) {
    for (size_t i = 0; i < files.size(); ++i) {
      if (files[i].path == path) {
        *id = i;
        return {};
      }
    }
    if (files.size() >= 128) return Status::Fail("too many PLE table files");
    *id = files.size();
    files.push_back({path});
    auto& file = files.back();
    file.fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (file.fd < 0)
      return Status::Fail("open(" + path + ") failed: " + std::strerror(errno));
    struct stat st;
    if (fstat(file.fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < 0)
      return Status::Fail("invalid PLE table file");
    file.size = static_cast<uint64_t>(st.st_size);
    posix_fadvise(file.fd, 0, 0, POSIX_FADV_RANDOM);
    return {};
  }
  uint64_t rows_per_part = 0;
  std::vector<uint64_t> offsets;
  size_t row_bytes = 0;
  int64_t file_row_start = 0;
  int64_t row_range_begin = 0;
  int64_t row_range_end = 0;

  uint8_t* pool = nullptr;
  size_t pool_len = 0;
  runtime::ModelHealth health;
  std::string broken_reason;
  mutable int fault_inject_reads = 0;  // test-only (Q4T_PLE_FAULT_INJECT)

  internal::LinuxReadRing<> ring;

  mutable std::vector<Piece> pieces;
  mutable std::vector<PageGroup> groups;

  Status FailRead(std::string reason) {
    health.Fail(runtime::ModelFault::kPleRead);
    broken_reason = std::move(reason);
    std::fprintf(stderr, "[q4t][model-fault] code=ple_read_failed reason=%s\n",
                 broken_reason.c_str());
    return Status::Fail(broken_reason);
  }
};

PlePageReader::PlePageReader(Impl* impl) : impl_(impl) {}

PlePageReader::~PlePageReader() { delete impl_; }

Status PlePageReader::Create(const std::string& path, size_t row_bytes,
                             int64_t file_row_start, int64_t row_range_begin,
                             int64_t row_range_end, PlePageReader** out,
                             std::span<const uint64_t> parts,
                             std::span<const std::string> part_files) {
  *out = nullptr;
  if (row_bytes == 0) return Status::Fail("row_bytes must be positive");
  if (row_range_begin < file_row_start || row_range_end <= row_range_begin) {
    return Status::Fail("invalid row range");
  }

  if (!part_files.empty() &&
      (part_files.size() != parts.size() || part_files.front() != path))
    return Status::Fail("invalid PLE part file mapping");
  auto impl = std::make_unique<Impl>();
  impl->row_bytes = row_bytes;
  impl->file_row_start = file_row_start;
  impl->row_range_begin = row_range_begin;
  impl->row_range_end = row_range_end;

  try {
    impl->offsets.assign(parts.begin(), parts.end());
    size_t file_id = 0;
    Status status = impl->MapFile(path, &file_id);
    if (!status.ok()) return status;
    if (!parts.empty()) {
      const uint64_t rows = uint64_t(row_range_end) - uint64_t(file_row_start);
      const uint64_t per_part = rows / parts.size();
      for (size_t i = 0; i < parts.size(); ++i) {
        if (!part_files.empty()) {
          status = impl->MapFile(part_files[i], &file_id);
          if (!status.ok()) return status;
        }
        const uint64_t len = impl->files[file_id].size;
        if (rows % parts.size() || parts[i] > len ||
            per_part > (len - parts[i]) / row_bytes)
          return Status::Fail("invalid embedded PLE extent");
        impl->part_keys.push_back(file_id * Impl::kFileStride);
      }
      impl->rows_per_part = per_part;
    }
  } catch (const std::bad_alloc&) {
    return Status::Fail("PLE offset allocation failed");
  }

  const size_t pool_len = kDefaultPagePoolMiB * 1024 * 1024;
  void* raw = mmap(nullptr, pool_len, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (raw == MAP_FAILED) {
    return Status::Fail("mmap page pool failed");
  }
  madvise(raw, pool_len, MADV_DONTDUMP);
  impl->pool = static_cast<uint8_t*>(raw);
  impl->pool_len = pool_len;

  const Status opened = impl->ring.Open(impl->pool, pool_len);
  if (!opened.ok()) return opened;
  *out = new PlePageReader(impl.release());
  return Status();
}

size_t PlePageReader::pool_bytes() const {
  return impl_->pool_len;
}
size_t PlePageReader::scratch_bytes() const {
  return impl_->pieces.size() * sizeof(Piece) +
         impl_->groups.size() * sizeof(PageGroup);
}
runtime::ModelFault PlePageReader::HealthFault() const noexcept {
  return impl_->health.Fault();
}
Status PlePageReader::Gather(const int64_t* row_ids, size_t row_count,
                              uint8_t* output, ReadStats* stats) const {
  Impl* const impl = impl_;
  if (HealthFault() != runtime::ModelFault::kNone) {
    return Status::Fail("PLE page reader unusable after I/O failure: " +
                        impl->broken_reason);
  }
  // Test-only: fake the first N successful reads as transient (EAGAIN) to
  // exercise the retry / short-read recovery path.
  if (const char* fi = std::getenv("Q4T_PLE_FAULT_INJECT"))
    impl->fault_inject_reads = std::atoi(fi);
  const uint64_t started = NowNs();
  const uint64_t expected_len =
      static_cast<uint64_t>(row_count) * impl->row_bytes;
  if (expected_len > static_cast<uint64_t>(UINT32_MAX)) {
    return Status::Fail("one gather cannot exceed 4 GiB");
  }
  std::fill_n(output, static_cast<size_t>(expected_len), 0);
  impl->pieces.clear();
  impl->groups.clear();

  size_t valid_rows = 0;
  for (size_t row_index = 0; row_index < row_count; ++row_index) {
    const int64_t global_id = row_ids[row_index];
    if (global_id < impl->row_range_begin || global_id >= impl->row_range_end) {
      continue;
    }
    ++valid_rows;
    const uint64_t file_row =
        uint64_t(global_id) - uint64_t(impl->file_row_start);
    uint64_t row_start;
    uint64_t file_key = 0;
    if (impl->rows_per_part) {
      const uint64_t part = file_row / impl->rows_per_part;
      file_key = impl->part_keys[part];
      row_start = impl->offsets[part] +
                  (file_row % impl->rows_per_part) * impl->row_bytes;
    } else {
      if (file_row >= impl->files.front().size / impl->row_bytes)
        return impl->FailRead("row extends past the PLE table");
      row_start = file_row * impl->row_bytes;
    }
    const uint32_t output_row_start =
        static_cast<uint32_t>(row_index * impl->row_bytes);
    uint64_t file_offset = row_start;
    size_t row_offset = 0;
    while (row_offset < impl->row_bytes) {
      const size_t page_offset = file_offset & (kPageSize - 1);
      const size_t piece_len =
          std::min(kPageSize - page_offset, impl->row_bytes - row_offset);
      impl->pieces.push_back(
          Piece{file_key + file_offset / kPageSize,
                output_row_start + static_cast<uint32_t>(row_offset),
                static_cast<uint16_t>(page_offset),
                static_cast<uint16_t>(piece_len)});
      file_offset += piece_len;
      row_offset += piece_len;
    }
  }

  std::sort(impl->pieces.begin(), impl->pieces.end(),
            [](const Piece& a, const Piece& b) { return a.page_id < b.page_id; });
  size_t piece_start = 0;
  while (piece_start < impl->pieces.size()) {
    const uint64_t page_id = impl->pieces[piece_start].page_id;
    size_t piece_end = piece_start + 1;
    while (piece_end < impl->pieces.size() &&
           impl->pieces[piece_end].page_id == page_id) {
      ++piece_end;
    }
    impl->groups.push_back(PageGroup{page_id,
                                     static_cast<uint32_t>(piece_start),
                                     static_cast<uint32_t>(piece_end)});
    piece_start = piece_end;
  }

  ReadStats result;
  result.rows = row_count;
  result.valid_rows = valid_rows;
  result.unique_pages = impl->groups.size();
  result.submitted_bytes =
      static_cast<uint64_t>(impl->groups.size()) * kPageSize;

  uint64_t io_ns = 0;
  uint64_t scatter_ns = 0;
  runtime::ExecutionActivity progress(runtime::ExecutionActivityKind::kPleRead);

  for (size_t batch_start = 0; batch_start < impl->groups.size();
       batch_start += kDefaultMaxBatchPages) {
    const size_t batch_end = std::min(
        batch_start + kDefaultMaxBatchPages, impl->groups.size());

    for (size_t wave_start = batch_start; wave_start < batch_end;
         wave_start += kDefaultQueueDepth) {
      const size_t wave_end =
          std::min(wave_start + kDefaultQueueDepth, batch_end);
      const size_t wave_len = wave_end - wave_start;
      result.peak_queue_depth = std::max(result.peak_queue_depth, wave_len);
      ++result.read_batches;

      const uint64_t io_started = NowNs();
      // Per-page bytes read so far in this wave, for short-read fill +
      // transient-error retry (ds4-style "exact recovery"). A page's valid byte
      // count is min(kPageSize, file_len - page_start): the last page of a
      // non-page-multiple file is legitimately short at EOF, not a failure.
      // wave_len <= kDefaultQueueDepth. When every read returns its full valid
      // length on the first attempt (the normal path) this reduces to a single
      // submit+reap, so successful reads are byte-identical to before.
      uint32_t page_done[kDefaultQueueDepth] = {0};
      internal::Read reads[kDefaultQueueDepth];
      auto valid_bytes = [&](size_t slot) -> uint32_t {
        const uint64_t key = impl->groups[slot].page_id;
        const auto& file = impl->files[key / Impl::kFileStride];
        const uint64_t page_start = (key % Impl::kFileStride) * kPageSize;
        return static_cast<uint32_t>(
            std::min<uint64_t>(kPageSize, file.size - page_start));
      };
      for (int attempt = 0;; ++attempt) {
        unsigned inflight = 0;
        for (size_t slot = wave_start; slot < wave_end; ++slot) {
          const uint32_t want = valid_bytes(slot);
          const uint32_t have = page_done[slot - wave_start];
          if (have >= want) continue;
          uint8_t* dst = impl->pool + (slot - batch_start) * kPageSize + have;
          const uint64_t key = impl->groups[slot].page_id;
          const auto& file = impl->files[key / Impl::kFileStride];
          const uint64_t offset = (key % Impl::kFileStride) * kPageSize + have;
          reads[inflight++] = {
              dst,         offset,
              want - have, static_cast<uint32_t>(slot - wave_start),
              0,           file.fd};
        }
        if (inflight == 0) break;
        if (attempt > kMaxReadRetries) {
          return impl->FailRead("PLE page read unfinished after retries");
        }
        auto batch = std::span(reads, inflight);
        const Status status = impl->ring.Run(impl->files.front().fd, batch);
        if (!status.ok()) return impl->FailRead(status.message());
        for (const auto& read : batch) {
          const int res = read.result;
          if (res > 0 && impl->fault_inject_reads > 0) {
            // Fake a short read (advance 1 byte) so the next attempt re-reads
            // [have, want): exercises both the retry loop and the offset fill.
            --impl->fault_inject_reads;
            page_done[read.page] += 1;
          } else if (res > 0) {
            page_done[read.page] += static_cast<uint32_t>(res);
          } else if (res == -EAGAIN || res == -EINTR || res == -EBUSY ||
                     res == -ECANCELED) {
            // Transient: leave page_done unchanged so this page is re-read.
          } else {
            // res == 0 (unexpected EOF before the valid end) or a persistent
            // errno: fail closed rather than scatter stale page bytes.
            return impl->FailRead("io_uring read failed (res=" +
                                  std::to_string(res) + ")");
          }
        }
      }
      io_ns += NowNs() - io_started;
      // Full valid bytes have been reaped, including any short-read retries.
      // Submission, a failed wave or merely leaving scope is not completion.
      progress.Completed();
    }

    const uint64_t scatter_started = NowNs();
    for (size_t group_index = batch_start; group_index < batch_end;
         ++group_index) {
      const PageGroup& group = impl->groups[group_index];
      const uint8_t* page =
          impl->pool + (group_index - batch_start) * kPageSize;
      for (uint32_t p = group.piece_start; p < group.piece_end; ++p) {
        const Piece& piece = impl->pieces[p];
        std::memcpy(output + piece.output_offset, page + piece.page_offset,
                    piece.len);
      }
    }
    scatter_ns += NowNs() - scatter_started;
  }

  result.io_ns = io_ns;
  result.scatter_ns = scatter_ns;
  result.total_ns = NowNs() - started;
  if (stats) *stats = result;
  return Status();
}

}  // namespace ple
}  // namespace q4t
