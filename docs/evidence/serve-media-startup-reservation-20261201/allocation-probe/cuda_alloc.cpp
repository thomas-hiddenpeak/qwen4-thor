#include <cupti.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdlib>

namespace {
using Word = std::uint64_t;
constexpr Word kCapacity = 4096;
constexpr Word kMinimum = 16 * 1024 * 1024;
constexpr Word kUnset = UINT64_MAX;
constexpr Word kMagic = 0x514154414c4c4f43ULL;

struct Header {
  Word magic, version, capacity, count, dropped, pid, subscribe, enable;
};
struct Event {
  Word ready, phase, bytes, correlation, mono, raw, boot, wall, tid, result;
};
struct Trace {
  Header header;
  Event events[kCapacity];
};
static_assert(sizeof(Header) == 64 && sizeof(Event) == 80);
static_assert(std::atomic_ref<Word>::is_always_lock_free);
Trace* trace = nullptr;
std::atomic_flag initialized = ATOMIC_FLAG_INIT;
CUpti_SubscriberHandle subscriber = nullptr;

Word Nanos(clockid_t clock) {
  timespec ts{};
  if (clock_gettime(clock, &ts)) return 0;
  return static_cast<Word>(ts.tv_sec) * 1000000000ULL + ts.tv_nsec;
}

Trace* MapSink(const char* path) {
  if (!path || path[0] != '/') return nullptr;
  int fd = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
  if (fd < 0) return nullptr;
  struct stat st{};
  bool valid = fstat(fd, &st) == 0 && S_ISREG(st.st_mode) &&
               st.st_uid == geteuid() && (st.st_mode & 0777) == 0600 &&
               st.st_nlink == 1 && st.st_size == sizeof(Trace);
  void* p = valid ? mmap(nullptr, sizeof(Trace), PROT_READ | PROT_WRITE,
                         MAP_SHARED, fd, 0) : MAP_FAILED;
  close(fd);
  if (p == MAP_FAILED) return nullptr;
  auto* mapped = static_cast<Trace*>(p);
  if (mapped->header.magic != 0) {
    munmap(p, sizeof(Trace));
    return nullptr;
  }
  return mapped;
}

void CUPTIAPI Callback(void*, CUpti_CallbackDomain domain, CUpti_CallbackId id,
                       const void* data) {
  if (!trace || !data || domain != CUPTI_CB_DOMAIN_RUNTIME_API ||
      id != CUPTI_RUNTIME_TRACE_CBID_cudaMalloc_v3020) return;
  const auto& call = *static_cast<const CUpti_CallbackData*>(data);
  const auto* params =
      static_cast<const cudaMalloc_v3020_params*>(call.functionParams);
  if (!params || params->size < kMinimum) return;
  const Word slot =
      std::atomic_ref(trace->header.count).fetch_add(1, std::memory_order_relaxed);
  if (slot >= kCapacity) {
    std::atomic_ref(trace->header.dropped).fetch_add(1, std::memory_order_relaxed);
    return;
  }
  auto& e = trace->events[slot];
  e.mono = Nanos(CLOCK_MONOTONIC);
  e.raw = Nanos(CLOCK_MONOTONIC_RAW);
  e.boot = Nanos(CLOCK_BOOTTIME);
  e.wall = Nanos(CLOCK_REALTIME);
  e.tid = static_cast<Word>(syscall(SYS_gettid));
  e.phase = call.callbackSite;
  e.correlation = call.correlationId;
  e.bytes = params->size;
  e.result = kUnset;
  if (call.callbackSite == CUPTI_API_EXIT && call.functionReturnValue)
    e.result = static_cast<Word>(*static_cast<const cudaError_t*>(call.functionReturnValue));
  std::atomic_ref(e.ready).store(1, std::memory_order_release);
}
}  // namespace

extern "C" __attribute__((visibility("default"))) int InitializeInjection() {
  if (initialized.test_and_set()) return 1;
  trace = MapSink(std::getenv("Q4T_DIAGNOSTIC_ALLOC_FILE"));
  if (!trace) return 1;
  trace->header = {kMagic, 1, kCapacity, 0, 0, static_cast<Word>(getpid()),
                   kUnset, kUnset};
  CUpti_SubscriberParams params{};
  params.structSize = CUpti_SubscriberParams_STRUCT_SIZE;
  params.subscriberName = "q4t bounded allocation timing";
  params.allowMultipleSubscribers = 1;
  const CUptiResult sub = cuptiSubscribe_v2(&subscriber, Callback, nullptr, &params);
  trace->header.subscribe = sub;
  if (sub == CUPTI_SUCCESS)
    trace->header.enable = cuptiEnableCallback(
        1, subscriber, CUPTI_CB_DOMAIN_RUNTIME_API,
        CUPTI_RUNTIME_TRACE_CBID_cudaMalloc_v3020);
  return 1;
}
