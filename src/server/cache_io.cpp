#include "q4t/server/cache_io.h"

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <condition_variable>
#include <cstring>
#include <mutex>
#include <thread>
#include <vector>

#include "cache_protocol.h"
#include "prefix_hash.h"
#include "q4t/server/session_save_timing.h"

namespace q4t::server {
namespace {
using namespace cache_detail;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
std::atomic<bool>& ControllerOwned(IsolatedWorkerDomain domain) {
  static auto* sessions = new std::atomic<bool>(false);
  static auto* prefixes = new std::atomic<bool>(false);
  return domain == IsolatedWorkerDomain::kPrefixCache ? *prefixes : *sessions;
}
std::atomic<uint64_t> next_generation{0};

// One replacement for Job::payload, owned by a single controller generation.
// Only this process gets a writable mapping. Retire it with the worker, even
// when that worker has to be reaped later. Never expose a caller's buffer.
struct PrefixSlot {
  int reader = -1;
  void* buffer = MAP_FAILED;

  PrefixSlot() = default;
  PrefixSlot(const PrefixSlot&) = delete;
  PrefixSlot& operator=(const PrefixSlot&) = delete;
  ~PrefixSlot() {
    if (reader >= 0) close(reader);
    if (buffer != MAP_FAILED) munmap(buffer, CacheIo::kBlockBytes);
  }

  static std::shared_ptr<PrefixSlot> Create() {
    constexpr size_t size = CacheIo::kBlockBytes;
    struct Writer {
      int fd;
      ~Writer() {
        if (fd >= 0) close(fd);
      }
    } writer{memfd_create("q4t-prefix", MFD_ALLOW_SEALING | MFD_CLOEXEC)};
    const int fd = writer.fd;
    if (fd < 0 || fchmod(fd, 0400) || posix_fallocate(fd, 0, size))
      return {};
    auto slot = std::make_shared<PrefixSlot>();
    slot->buffer =
        mmap(nullptr, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    const int seals = F_SEAL_SEAL | F_SEAL_GROW | F_SEAL_SHRINK |
                      F_SEAL_FUTURE_WRITE;
    if (slot->buffer == MAP_FAILED || fcntl(fd, F_ADD_SEALS, seals) < 0)
      return {};
    const std::string path = "/proc/self/fd/" + std::to_string(fd);
    slot->reader = open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (slot->reader < 0) return {};
    return slot;
  }
};
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
std::atomic<bool> defer_spawn{false}, fail_controller{false},
    fail_thread{false};
std::mutex entry_mutex;
std::string test_entry;
std::function<void(std::string_view)> test_wait_hook;
void TestControllerWait(std::string_view stage) {
  std::function<void(std::string_view)> hook;
  {
    const std::lock_guard lock(entry_mutex);
    hook = test_wait_hook;
  }
  if (hook) hook(stage);
}
#endif
bool Valid(const CacheIoOptions& o) {
  return !o.directory.empty() && o.directory.size() <= 4096 &&
         o.directory.find('\0') == std::string::npos && o.timeout_ms > 0 &&
         o.timeout_ms <= 2000 && o.restart_limit > 0 && o.restart_limit <= 3 &&
         o.restart_window_ms >= 100 && o.backoff_ms >= 0 &&
         o.backoff_ms <= o.restart_window_ms &&
         (!o.prefix_slot || o.domain == IsolatedWorkerDomain::kPrefixCache) &&
         (o.domain == IsolatedWorkerDomain::kSessionCache ||
          o.domain == IsolatedWorkerDomain::kPrefixCache);
}
void Prune(std::array<Clock::time_point, 3>& events, size_t* count,
           Clock::time_point now, int window_ms) {
  size_t kept = 0;
  for (size_t i = 0; i < *count; ++i)
    if (now - events[i] < std::chrono::milliseconds(window_ms))
      events[kept++] = events[i];
  *count = kept;
}
Status Unavailable() { return Status::Fail("cache storage unavailable"); }
}  // namespace

struct CacheIo::State {
  struct Job {
    Frame request;
    Reply reply;
    std::vector<uint8_t> payload;
    std::shared_ptr<PrefixSlot> slot;
    std::span<uint8_t> Bytes() {
      if (slot)
        return {static_cast<uint8_t*>(slot->buffer), request.bytes};
      return payload;
    }
    Clock::time_point deadline;
    std::atomic<bool> abandoned{false};
    bool started = false;
    bool complete = false;
    bool ok = false;
  };
  CacheIoOptions options;
  std::string entry = "--q4t-cache-worker";
  std::mutex mutex;
  std::condition_variable changed;
  std::shared_ptr<Job> pending;
  std::shared_ptr<PrefixSlot> slot;
  uint64_t slot_writes = 0, slot_bytes = 0;
  std::atomic<bool> stop{false}, invalidated{false};
  bool done = false, controller_active = false, owns_controller = false;
  bool available = false;
  std::string_view health = "starting";
  uint64_t generation = 0, controller_failures = 0;
  int pid = -1;
  std::array<Clock::time_point, 3> starts{}, failures{};
  size_t start_count = 0, failure_count = 0;
  Clock::time_point retry_after{}, controller_retry{};
  std::shared_ptr<GrammarWorkerCounters> counters =
      std::make_shared<GrammarWorkerCounters>();

  void FailPending() noexcept {
    slot.reset();
    available = false;
    pid = -1;
    if (pending) {
      pending->ok = false;
      pending->complete = true;
      pending.reset();
    }
  }
  void RecordFailure() noexcept {
    const auto now = Clock::now();
    Prune(failures, &failure_count, now, options.restart_window_ms);
    if (failure_count < failures.size()) failures[failure_count++] = now;
    controller_retry =
        now + std::chrono::milliseconds(std::max(1, options.backoff_ms));
    if (failure_count >= static_cast<size_t>(options.restart_limit))
      controller_retry = std::max(
          controller_retry,
          failures[0] + std::chrono::milliseconds(options.restart_window_ms));
    ++controller_failures;
    health = "controller_backoff";
  }
  void Retire() noexcept {
    FailPending();
    health = "stopped";
    done = true;
    controller_active = false;
    if (owns_controller) {
      owns_controller = false;
      ControllerOwned(options.domain).store(false);
    }
  }
  void Launch(const std::shared_ptr<State>& self) {
    // No filesystem or spawn under this mutex. A stalled controller retains
    // its process-wide slot even after its CacheIo object is destroyed.
    if (controller_active || done || stop || Clock::now() < controller_retry)
      return;
    try {
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
      if (fail_thread.exchange(false)) throw std::bad_alloc();
#endif
      std::thread([self] { self->Supervise(); }).detach();
      controller_active = true;
      health = "starting";
    } catch (...) {
      RecordFailure();
    }
  }
  void Supervise() noexcept {
    while (!stop.load()) {
      try {
        Run();
      } catch (...) {
        const std::lock_guard lock(mutex);
        FailPending();
        RecordFailure();
      }
      changed.notify_all();
      std::unique_lock lock(mutex);
      if (stop.load()) break;
      changed.wait_until(lock, controller_retry, [&] { return stop.load(); });
    }
    {
      const std::lock_guard lock(mutex);
      Retire();
    }
    changed.notify_all();
  }
  void SetHealth(std::string_view value, bool ready = false, int child = -1) {
    const std::lock_guard lock(mutex);
    health = value;
    available = ready && !invalidated.load();
    if (!available) slot.reset();
    pid = child;
  }
  bool Exchange(detail::GrammarProcess& process, Frame frame,
                std::span<uint8_t> payload, const Job& job, Reply* reply,
                int descriptor = -1) {
    const auto cancelled = [&] { return stop.load() || job.abandoned.load(); };
    if (!process.Transfer(&frame, sizeof(frame), true, job.deadline,
                          cancelled) ||
        ((frame.operation == kInit || frame.operation == kInitSlot ||
          frame.operation == kWrite) &&
         !process.Transfer(payload.data(), payload.size(), true, job.deadline,
                           cancelled)) ||
        (frame.operation == kInitSlot &&
         (cancelled() || Clock::now() >= job.deadline ||
          !process.SendPrefixSlot(descriptor))) ||
        !process.Transfer(reply, sizeof(*reply), false, job.deadline,
                          cancelled))
      return false;
    if (reply->magic != kMagic || reply->sequence != frame.sequence ||
        reply->generation != frame.generation || reply->code > kFull ||
        reply->bytes > CacheIo::kBlockBytes ||
        reply->span > CacheIo::kMaxFileSpan ||
        reply->allocated > CacheIo::kMaxFileSpan + (64ULL << 20) ||
        reply->rss > kGrammarAddressSpaceLimit ||
        (reply->code == kOk &&
         ((frame.operation == kRead && reply->bytes != frame.bytes) ||
          (frame.operation != kRead && reply->bytes) ||
          (frame.operation == kCreate && !reply->file) ||
          (frame.file && reply->file != frame.file))))
      return false;
    if (reply->code != kOk) return false;
    if (frame.operation == kRead &&
        !process.Transfer(payload.data(), payload.size(), false, job.deadline,
                          cancelled))
      return false;
    process.ReportRss(reply->rss);
    auto old = counters->reported_rss_bytes.load();
    while (
        old < reply->rss &&
        !counters->reported_rss_bytes.compare_exchange_weak(old, reply->rss)) {
    }
    return true;
  }
  void Run() {
    std::unique_ptr<detail::GrammarProcess> process;
    uint64_t sequence = 0, current_generation = 0;
    for (;;) {
      std::shared_ptr<Job> job;
      bool discard;
      {
        std::unique_lock lock(mutex);
        changed.wait(lock, [&] {
          const bool ready = stop || pending || invalidated;
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
          if (!ready) TestControllerWait("idle_wait");
#endif
          return ready;
        });
        if (stop) break;
        discard = invalidated.exchange(false);
        job = pending;
        if (job) job->started = true;
      }
      if (discard) {
        process.reset();
        SetHealth("unavailable");
        retry_after =
            Clock::now() + std::chrono::milliseconds(options.backoff_ms);
      }
      if (!job) continue;
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
      if (fail_controller.exchange(false)) throw std::bad_alloc();
#endif
      bool ok = false;
      const auto now = Clock::now();
      if (!job->abandoned && now < job->deadline) {
        if (!process && !job->request.generation) {
          Prune(starts, &start_count, now, options.restart_window_ms);
          if (detail::IsolatedCleanupPending(options.domain)) {
            SetHealth("cleanup_pending");
          } else if (now < retry_after ||
                     start_count >=
                         static_cast<size_t>(options.restart_limit)) {
            SetHealth("backoff");
          } else {
            starts[start_count++] = now;
            SetHealth("starting");
            GrammarControl control;
            control.domain = options.domain;
            control.counters = counters;
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
            while (defer_spawn.load()) std::this_thread::sleep_for(1ms);
#endif
            if (!stop && !job->abandoned && Clock::now() < job->deadline &&
                detail::GrammarProcess::Start(entry.c_str(), control,
                                              &process)) {
              current_generation = next_generation.fetch_add(1) + 1;
              sequence = 0;
              Frame init;
              init.sequence = ++sequence;
              init.generation = current_generation;
              auto mapped = options.prefix_slot ? PrefixSlot::Create() : nullptr;
              init.operation = mapped ? kInitSlot : kInit;
              init.offset = options.create_directory ? 1 : 0;
              init.bytes = options.directory.size();
              std::vector<uint8_t> path(options.directory.begin(),
                                        options.directory.end());
              Reply reply;
              if (Exchange(*process, init, path, *job, &reply,
                           mapped ? mapped->reader : -1)) {
                const std::lock_guard lock(mutex);
                generation = current_generation;
                slot = std::move(mapped);
                slot_writes = slot_bytes = 0;
              } else {
                process.reset();
              }
            }
            if (!process) {
              retry_after =
                  Clock::now() + std::chrono::milliseconds(options.backoff_ms);
              SetHealth("unavailable");
            }
          }
        }
        if (process && (!job->request.generation ||
                        job->request.generation == current_generation)) {
          if (job->request.operation == kInit) {
            job->reply.generation = current_generation;
            ok = true;
          } else {
            auto frame = job->request;
            frame.generation = current_generation;
            frame.sequence = ++sequence;
            ok = Exchange(*process, frame, job->Bytes(), *job, &job->reply);
          }
          if (!ok || job->abandoned || stop) {
            ok = false;
            process.reset();
            retry_after =
                Clock::now() + std::chrono::milliseconds(options.backoff_ms);
            SetHealth("unavailable");
          } else {
            SetHealth("ready", true, process->Pid());
          }
        }
      }
      {
        const std::lock_guard lock(mutex);
        job->ok = ok && !job->abandoned && !invalidated && !stop;
        job->complete = true;
        pending.reset();
        job.reset();
      }
      changed.notify_all();
    }
  }
};

CacheIo::CacheIo(CacheIoOptions options) : state_(std::make_shared<State>()) {
  state_->options = std::move(options);
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  {
    const std::lock_guard lock(entry_mutex);
    if (!test_entry.empty()) state_->entry = test_entry;
  }
#endif
  if (!Valid(state_->options)) {
    state_->health = "invalid_configuration";
    state_->done = true;
    return;
  }
  bool expected = false;
  if (!ControllerOwned(state_->options.domain)
           .compare_exchange_strong(expected, true)) {
    state_->health = "controller_owned";
    state_->done = true;
    return;
  }
  state_->owns_controller = true;
  const std::lock_guard lock(state_->mutex);
  state_->Launch(state_);
}
CacheIo::~CacheIo() {
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  TestControllerWait("stop_begin");
#endif
  // Stop shares the idle wait's mutex so its notification cannot be lost.
  std::unique_lock lock(state_->mutex);
  state_->stop.store(true);
  state_->changed.notify_all();
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  TestControllerWait("stop_notified");
#endif
  if (!state_->controller_active && !state_->done) state_->Retire();
  state_->changed.wait_for(lock, 100ms, [&] { return state_->done; });
}

Status CacheIo::Dispatch(uint64_t operation, CacheFile file, uint64_t offset,
                         std::span<const uint8_t> input,
                         std::span<uint8_t> output, CacheFile* created,
                         CacheFileStat* stat, const Cancel& cancel,
                         trace::Digest* digest, SessionSaveTiming* timing,
                         PrefixHash* split) {
  // A request already cancelled before dispatch has no unknown file mutation.
  try {
    if (cancel && cancel()) return Status::Fail("cache storage cancelled");
  } catch (...) {
    return Status::Fail("cache storage cancelled");
  }
  const size_t bytes = std::max(input.size(), output.size());
  if ((operation == kRead || operation == kWrite) &&
      (!file.id || !file.generation || !bytes || bytes > kBlockBytes ||
       bytes % kAlignment || offset % kAlignment ||
       offset > kMaxFileSpan - bytes))
    return Status::Fail("cache storage invalid range");
  std::unique_lock lock(state_->mutex);
  if (state_->stop || state_->done || state_->pending) return Unavailable();
  state_->Launch(state_);
  if (!state_->controller_active) return Unavailable();
  if (file.id && (!state_->available || state_->invalidated ||
                  file.generation != state_->generation))
    return Unavailable();
  auto job = std::make_shared<State::Job>();
  job->deadline =
      Clock::now() + std::chrono::milliseconds(state_->options.timeout_ms);
  job->request.operation = operation;
  job->request.generation = file.generation;
  job->request.file = file.id;
  job->request.offset = offset;
  job->request.bytes = bytes;
  if (bytes && state_->slot) {
    // A completed read can still be copying its reply. Never recycle its
    // storage until the caller and controller have both released the job.
    if (state_->slot.use_count() != 1) return Unavailable();
    job->slot = state_->slot;
    if (!input.empty()) {
      std::memcpy(job->slot->buffer, input.data(), bytes);
      job->request.operation = kSlotWrite;
    }
  } else if (digest) {
    // Keep the controller's private snapshot, without first zeroing a full
    // staging block that the prefix write will immediately overwrite.
    job->payload.assign(input.begin(), input.end());
  } else {
    job->payload.resize(bytes);
    if (!input.empty()) std::memcpy(job->payload.data(), input.data(), bytes);
  }
  state_->pending = job;
  state_->changed.notify_all();
  const auto abandon = [&] {
    job->abandoned.store(true);
    state_->invalidated.store(true);
    state_->available = false;
    state_->health = "unavailable";
    state_->changed.notify_all();
  };
  trace::Digest computed;
  if (digest) {
    // The controller can start as soon as we release the lock. Only this
    // caller accesses input, cancel, timing and the digest. The controller
    // owns the independent payload even if this call is cancelled.
    lock.unlock();
    bool verified = false;
    try {
      SessionSaveTiming::Scope span(timing,
                                    SessionSaveTiming::kHashDuringWrite);
      const auto cancelled = [&] {
        return state_->stop.load() || Clock::now() >= job->deadline ||
               (cancel && cancel());
      };
      verified = split ? split->Compute(input, &computed, cancelled)
                       : trace::HashBytes(input, &computed, cancelled).ok();
    } catch (...) {
      // A throwing checkpoint must take the same cleanup path as cancellation.
    }
    lock.lock();
    if (!verified || state_->stop || Clock::now() >= job->deadline) {
      // A finished job may have already given up the single pending slot.
      if (!job->complete) abandon();
      return Status::Fail(Clock::now() >= job->deadline
                              ? "cache storage time limit exceeded"
                              : "cache storage cancelled");
    }
  }
  while (!job->complete) {
    // Cancellation belongs to this waiting caller, never the controller.
    bool cancelled = false;
    try {
      if (cancel) cancelled = cancel();
    } catch (...) {
      cancelled = true;
    }
    if (cancelled || state_->stop || Clock::now() >= job->deadline) {
      abandon();
      return Status::Fail(cancelled ? "cache storage cancelled"
                                    : "cache storage time limit exceeded");
    }
    state_->changed.wait_until(lock,
                               std::min(job->deadline, Clock::now() + 5ms));
  }
  if (!job->ok) return Unavailable();
  if (digest) {
    if (state_->stop || state_->invalidated || !state_->available ||
        state_->generation != file.generation || Clock::now() >= job->deadline)
      return Unavailable();
    *digest = computed;
    if (job->request.operation == kSlotWrite) {
      ++state_->slot_writes;
      state_->slot_bytes += bytes;
    }
  }
  if (created) *created = {job->reply.generation, job->reply.file};
  if (stat) *stat = {job->reply.allocated, job->reply.span};
  if (!output.empty()) std::memcpy(output.data(), job->Bytes().data(), bytes);
  return Status();
}

Status CacheIo::Initialize(const Cancel& cancel) {
  return Dispatch(kInit, {}, 0, {}, {}, nullptr, nullptr, cancel);
}
Status CacheIo::Create(CacheFile* file, const Cancel& cancel) {
  if (!file) return Status::Fail("cache storage missing handle");
  *file = {};
  return Dispatch(kCreate, {}, 0, {}, {}, file, nullptr, cancel);
}
Status CacheIo::Read(CacheFile file, uint64_t offset, std::span<uint8_t> output,
                     const Cancel& cancel) {
  return Dispatch(kRead, file, offset, {}, output, nullptr, nullptr, cancel);
}
Status CacheIo::Write(CacheFile file, uint64_t offset,
                      std::span<const uint8_t> input, const Cancel& cancel) {
  return Dispatch(kWrite, file, offset, input, {}, nullptr, nullptr, cancel);
}
Status CacheIo::WriteAndHash(CacheFile file, uint64_t offset,
                             std::span<const uint8_t> input,
                             trace::Digest* digest, const Cancel& cancel,
                             SessionSaveTiming* timing, PrefixHash* split) {
  if (!digest) return Status::Fail("cache storage missing digest");
  return Dispatch(kWrite, file, offset, input, {}, nullptr, nullptr, cancel,
                  digest, timing, split);
}
Status CacheIo::Stat(CacheFile file, CacheFileStat* stat,
                     const Cancel& cancel) {
  if (!stat || !file.id || !file.generation)
    return Status::Fail("cache storage missing stat handle");
  return Dispatch(kStat, file, 0, {}, {}, nullptr, stat, cancel);
}
void CacheIo::Close(CacheFile file, const Cancel& cancel) noexcept {
  if (!file.id) return;
  try {
    // A failed close receipt cannot leak files until the worker fills up.
    // Invalidate only the matching generation; stale handles are harmless.
    if (Health().generation == file.generation &&
        !Dispatch(kClose, file, 0, {}, {}, nullptr, nullptr, cancel)) {
      const std::lock_guard lock(state_->mutex);
      if (state_->generation == file.generation)
        state_->invalidated.store(true);
      state_->changed.notify_all();
    }
  } catch (...) {
    const std::lock_guard lock(state_->mutex);
    if (state_->generation == file.generation) state_->invalidated.store(true);
    state_->changed.notify_all();
  }
}
CacheIoHealth CacheIo::Health() const {
  const std::lock_guard lock(state_->mutex);
  return {state_->health,
          true,
          state_->available && !state_->invalidated,
          state_->generation,
          state_->counters->started.load(),
          state_->counters->reaped.load(),
          state_->counters->reported_rss_bytes.load(),
          state_->controller_failures,
          state_->counters->active.load(),
          state_->pid,
          state_->slot_writes,
          state_->slot_bytes};
}
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
Status CacheIo::TruncateForTesting(CacheFile file) {
  return Dispatch(kTestTruncate, file, 0, {}, {}, nullptr, nullptr, {});
}
Status CacheIo::FailNextWriteForTesting() {
  return Dispatch(kTestShortWrite, {}, 0, {}, {}, nullptr, nullptr, {});
}
void DeferCacheSpawnForTesting(bool enabled) { defer_spawn.store(enabled); }
void FailCacheControllerForTesting() { fail_controller.store(true); }
void FailCacheThreadStartForTesting() { fail_thread.store(true); }
void CacheWorkerEntryForTesting(std::string entry) {
  const std::lock_guard lock(entry_mutex);
  test_entry = std::move(entry);
}
void CacheControllerWaitHookForTesting(
    std::function<void(std::string_view)> hook) {
  const std::lock_guard lock(entry_mutex);
  test_wait_hook = std::move(hook);
}
#endif
}  // namespace q4t::server
