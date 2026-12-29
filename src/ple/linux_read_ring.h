// Single-owner io_uring for synchronous waves of PLE page reads. The kernel
// owns SQ head and CQ tail. No SQPOLL, shared producers or multishot requests.
#pragma once

#include <linux/io_uring.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <bitset>
#include <cerrno>
#include <cstdint>
#include <span>

#include "q4t/ple/page_reader.h"

namespace q4t::ple::internal {

struct Read {
  uint8_t* destination;
  uint64_t offset;
  uint32_t size;
  uint32_t page;
  int result;
  int file = -1;
};

// Ring positions wrap at 32 bits. Full-width tags distinguish this wave
// from earlier uses of the same slots, even when the position wraps.
inline Status DecodeCompletions(std::span<Read> reads, const io_uring_cqe* cqes,
                                uint32_t mask, uint64_t sequence, uint32_t tail,
                                uint32_t overflow) {
  const uint32_t start = static_cast<uint32_t>(sequence);
  if (reads.size() > kDefaultQueueDepth || tail - start != reads.size() ||
      overflow != 0)
    return Status::Fail("io_uring completion count mismatch");
  std::bitset<kDefaultQueueDepth> seen;
  for (uint32_t i = 0; i < reads.size(); ++i) {
    const io_uring_cqe& cqe = cqes[(start + i) & mask];
    const uint64_t index = cqe.user_data - sequence;
    if (index >= reads.size() || seen[index] || cqe.flags != 0 ||
        (cqe.res > 0 && static_cast<uint32_t>(cqe.res) > reads[index].size))
      return Status::Fail("invalid io_uring completion");
    seen.set(index);
    reads[index].result = cqe.res;
  }
  return {};
}

struct Kernel {
  static int Register(int fd, const iovec& pool) {
    return syscall(SYS_io_uring_register, fd, IORING_REGISTER_BUFFERS, &pool,
                   1) == -1
               ? -errno
               : 0;
  }

  static int Enter(int fd, unsigned submit, unsigned wait) {
    const long rc = syscall(SYS_io_uring_enter, fd, submit, wait,
                            wait ? IORING_ENTER_GETEVENTS : 0, nullptr, 0);
    return rc < 0 ? -errno : static_cast<int>(rc);
  }
};

struct RingMapping {
  void* base = MAP_FAILED;
  size_t size = 0;

  bool Map(int fd, off_t offset, size_t bytes) {
    size = bytes;
    base = mmap(nullptr, size, PROT_READ | PROT_WRITE,
                MAP_SHARED | MAP_POPULATE, fd, offset);
    return base != MAP_FAILED;
  }

  template <class T>
  T* At(size_t offset) const {
    return reinterpret_cast<T*>(static_cast<uint8_t*>(base) + offset);
  }

  void Reset() {
    if (base != MAP_FAILED) munmap(base, size);
    base = MAP_FAILED;
  }
};

// Enter returns the number of submissions, not the number of completions.
// With an existing CQE a signal can wake GETEVENTS with rc == 0 before
// the entire wave is ready. Keep the CQ head fixed and never resubmit.
// The tail can advance at most count times. Also bound wakes without progress.
template <class System>
bool WaitForWave(int fd, uint32_t start, uint32_t count, uint32_t* tail,
                 uint32_t* overflow) {
  constexpr unsigned kMaxIdleRetries = 8;
  unsigned idle = 0;
  auto completed = [&] {
    return std::atomic_ref(*tail).load(std::memory_order_acquire) - start;
  };
  uint32_t ready = completed();
  while (ready < count) {
    if (std::atomic_ref(*overflow).load(std::memory_order_acquire))
      return false;
    const int rc = System::Enter(fd, 0, count);
    if (rc != 0 && rc != -EINTR) return false;
    const uint32_t next = completed();
    if (next < ready || (next == ready && ++idle > kMaxIdleRetries))
      return false;
    ready = next;
  }
  return ready == count;
}

template <class System = Kernel>
class LinuxReadRing {
 public:
  LinuxReadRing() = default;
  LinuxReadRing(const LinuxReadRing&) = delete;
  LinuxReadRing& operator=(const LinuxReadRing&) = delete;
  ~LinuxReadRing() { Close(); }

  void Close() {
    if (fd_ < 0) return;
    if (fixed_) {
      syscall(SYS_io_uring_register, fd_, IORING_UNREGISTER_BUFFERS, nullptr,
              0);
    }
    entries_.Reset();
    separate_cq_.Reset();
    rings_.Reset();
    close(fd_);
    fd_ = -1;
    fixed_ = false;
  }

  Status Open(uint8_t* pool, size_t bytes) {
    if (fd_ >= 0) return Status::Fail("io_uring already open");
    io_uring_params p{};
    fd_ = syscall(SYS_io_uring_setup, kDefaultQueueDepth, &p);
    if (fd_ < 0) return Status::Fail("io_uring_setup failed");
    const size_t sq_bytes = p.sq_off.array + p.sq_entries * sizeof(uint32_t);
    const size_t cq_bytes = p.cq_off.cqes + p.cq_entries * sizeof(io_uring_cqe);
    const bool shared = p.features & IORING_FEAT_SINGLE_MMAP;
    if (p.sq_entries != kDefaultQueueDepth || p.cq_entries < p.sq_entries ||
        !rings_.Map(fd_, IORING_OFF_SQ_RING,
                    shared ? std::max(sq_bytes, cq_bytes) : sq_bytes) ||
        (!shared && !separate_cq_.Map(fd_, IORING_OFF_CQ_RING, cq_bytes)) ||
        !entries_.Map(fd_, IORING_OFF_SQES,
                      p.sq_entries * sizeof(io_uring_sqe))) {
      Close();
      return Status::Fail("io_uring ring mapping failed");
    }
    RingMapping& cq = shared ? rings_ : separate_cq_;
    sq_head_ = rings_.At<uint32_t>(p.sq_off.head);
    sq_tail_ = rings_.At<uint32_t>(p.sq_off.tail);
    dropped_ = rings_.At<uint32_t>(p.sq_off.dropped);
    cq_head_ = cq.At<uint32_t>(p.cq_off.head);
    cq_tail_ = cq.At<uint32_t>(p.cq_off.tail);
    overflow_ = cq.At<uint32_t>(p.cq_off.overflow);
    sq_mask_ = *rings_.At<uint32_t>(p.sq_off.ring_mask);
    cq_mask_ = *cq.At<uint32_t>(p.cq_off.ring_mask);
    sqes_ = entries_.At<io_uring_sqe>(0);
    cqes_ = cq.At<io_uring_cqe>(p.cq_off.cqes);
    // A fixed identity mapping lets us reuse the SQ array across wraps.
    auto* indices = rings_.At<uint32_t>(p.sq_off.array);
    for (uint32_t i = 0; i < p.sq_entries; ++i) indices[i] = i;
    const int rc = System::Register(fd_, {pool, bytes});
    if (rc != 0 && rc != -ENOMEM && rc != -EPERM && rc != -EAGAIN) {
      Close();
      return Status::Fail("io_uring_register buffers failed");
    }
    fixed_ = rc == 0;
    sequence_ = 0;
    return {};
  }

  bool fixed() const { return fixed_; }

  // A successful wave consumes every SQE and acknowledges exactly one CQE
  // per request. The caller must retire the reader on any error.
  Status Run(int file, std::span<Read> reads) {
    if (fd_ < 0 || reads.empty() || reads.size() > kDefaultQueueDepth)
      return Status::Fail("invalid io_uring wave");
    const uint32_t n = reads.size();
    const uint32_t start = static_cast<uint32_t>(sequence_);
    if (Load(sq_head_) != start || Load(cq_tail_) != start)
      return Status::Fail("io_uring has unfinished reads");
    for (uint32_t i = 0; i < n; ++i) {
      io_uring_sqe& sqe = sqes_[(start + i) & sq_mask_];
      sqe = {};
      sqe.opcode = fixed_ ? IORING_OP_READ_FIXED : IORING_OP_READ;
      sqe.fd = reads[i].file >= 0 ? reads[i].file : file;
      sqe.off = reads[i].offset;
      sqe.addr = reinterpret_cast<uintptr_t>(reads[i].destination);
      sqe.len = reads[i].size;
      sqe.buf_index = 0;
      sqe.user_data = sequence_ + i;
    }
    Store(sq_tail_, start + n);
    // Submit the whole batch before waiting. A partial enter must never
    // wait for requests that the kernel has not consumed yet.
    unsigned interruptions = 0;
    for (uint32_t left = n; left;) {
      const int rc = System::Enter(fd_, left, 0);
      if (rc == -EINTR && ++interruptions <= kMaxInterrupts) continue;
      if (rc <= 0 || static_cast<uint32_t>(rc) > left)
        return Status::Fail("io_uring submission failed");
      left -= rc;
    }
    if (Load(sq_head_) != start + n || Load(dropped_) != 0)
      return Status::Fail("io_uring dropped a submission");
    if (!WaitForWave<System>(fd_, start, n, cq_tail_, overflow_))
      return Status::Fail("io_uring wait failed");
    const Status decoded = DecodeCompletions(reads, cqes_, cq_mask_, sequence_,
                                             Load(cq_tail_), Load(overflow_));
    if (!decoded.ok()) return decoded;
    Store(cq_head_, start + n);
    sequence_ += n;
    return {};
  }

 private:
  static_assert(std::atomic_ref<uint32_t>::is_always_lock_free);
  static uint32_t Load(uint32_t* word) {
    return std::atomic_ref(*word).load(std::memory_order_acquire);
  }
  static void Store(uint32_t* word, uint32_t value) {
    std::atomic_ref(*word).store(value, std::memory_order_release);
  }

  static constexpr unsigned kMaxInterrupts = 8;
  int fd_ = -1;
  bool fixed_ = false;
  RingMapping rings_, separate_cq_, entries_;
  uint32_t* sq_head_ = nullptr;
  uint32_t* sq_tail_ = nullptr;
  uint32_t* dropped_ = nullptr;
  uint32_t* cq_head_ = nullptr;
  uint32_t* cq_tail_ = nullptr;
  uint32_t* overflow_ = nullptr;
  uint32_t sq_mask_, cq_mask_;
  io_uring_sqe* sqes_;
  io_uring_cqe* cqes_;
  uint64_t sequence_ = 0;
};

}  // namespace q4t::ple::internal
