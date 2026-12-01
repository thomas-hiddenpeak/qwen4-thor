#include "cuda_alloc.cpp"
#include <cassert>
#include <cstring>
int main(int argc, char** argv) {
  assert(argc == 4 && !MapSink(nullptr) && !MapSink("relative"));
  assert(!MapSink(argv[2]) && !MapSink(argv[3]));
  trace = MapSink(argv[1]);
  assert(trace);
  CUpti_CallbackData c{};
  cudaMalloc_v3020_params args{};
  c.functionParams = &args;
  c.correlationId = 101;
  auto cb = [&]() {
    Callback(nullptr, CUPTI_CB_DOMAIN_RUNTIME_API,
             CUPTI_RUNTIME_TRACE_CBID_cudaMalloc_v3020, &c);
  };
  args.size = kMinimum - 1;
  cb();
  assert(!trace->header.count);
  args.size++;
  c.callbackSite = CUPTI_API_ENTER;
  cb();
  cudaError_t result = cudaSuccess;
  c.functionReturnValue = &result;
  c.callbackSite = CUPTI_API_EXIT;
  cb();
  result = cudaErrorMemoryAllocation;
  cb();
  for (Word i = 0; i < 3; ++i) {
    const auto& e = trace->events[i];
    assert(e.ready == 1 && e.bytes == kMinimum && e.correlation == 101 &&
           e.phase == (i ? CUPTI_API_EXIT : CUPTI_API_ENTER));
    assert(e.wall && e.raw && e.mono && e.boot && e.tid == static_cast<Word>(getpid()));
  }
  assert(trace->events[0].result == kUnset && trace->events[1].result == 0 &&
         trace->events[2].result == cudaErrorMemoryAllocation);
  trace->header.count = kCapacity;
  cb();
  assert(trace->header.count == kCapacity + 1 && trace->header.dropped == 1);
  trace->header.magic = kMagic;
  assert(!MapSink(argv[1]));
  assert(munmap(trace, sizeof(Trace)) == 0);
}
