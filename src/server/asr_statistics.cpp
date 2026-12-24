#include "q4t/server/asr_statistics.h"

#include <sys/resource.h>

#include <algorithm>
#include <cstring>

#include "q4t/server/file_document_worker.h"
#include "q4t/io/deflate.h"

namespace q4t::server {
namespace {
using Clock = std::chrono::steady_clock;
constexpr uint64_t kMagic = 0x3154415352343451ULL;
constexpr uint64_t kTextLimit = 4ULL << 20;
struct Request {
  uint64_t magic = kMagic, bytes = 0;
};
struct Reply {
  uint64_t magic = kMagic, text_bytes = 0, compressed_bytes = 0;
  // 0 success, 1 resource, 2 dependency, 3 malformed/worker.
  uint32_t failure = 3;
  char version[64]{};
  char sha256[65]{};
};
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
thread_local std::string worker_entry;
#endif

int Worker(int argc, char** argv, bool missing) {
  if (!detail::EnterGrammarWorker(argc, argv)) return 2;
  if (!detail::TightenWorkerLimit(RLIMIT_CPU, 2)) return 2;
  Reply reply;
  try {
    Request request;
    if (!detail::WorkerTransfer(&request, sizeof(request), false) ||
        request.magic != kMagic || request.bytes > kTextLimit)
      return 3;
    std::string text(request.bytes, '\0');
    if (!detail::WorkerTransfer(text.data(), text.size(), false)) return 3;
    if (missing) {
      reply.failure = 2;
    } else if (detail::EnterNativeDocumentSandbox()) {
      std::string compressed;
      if (!io::EncodeZlib(text, kTextLimit + 65536, &compressed)) {
        reply.failure = 1;
      } else {
        static_assert(sizeof(io::kDeflateVersion) <= sizeof(reply.version));
        std::memcpy(reply.version, io::kDeflateVersion,
                    sizeof(io::kDeflateVersion));
        std::memcpy(reply.sha256, io::DeflateSourceSha256(),
                    sizeof(reply.sha256));
        reply.text_bytes = text.size();
        reply.compressed_bytes = compressed.size();
        reply.failure = 0;
      }
    }
  } catch (const std::bad_alloc&) {
    reply.failure = 1;
  } catch (...) {
    reply.failure = 3;
  }
  return detail::WorkerTransfer(&reply, sizeof(reply), true) ? 0 : 3;
}
}  // namespace

Status MeasureAsrCompression(std::string_view text, AsrCompression* out,
                             GrammarControl control, GrammarFailure* failure) {
  if (failure) *failure = GrammarFailure::kNone;
  const auto fail = [&](GrammarFailure kind, const char* why) {
    if (failure) *failure = kind;
    return Status::Fail(why);
  };
  if (!out || text.size() > kTextLimit)
    return fail(GrammarFailure::kResource, "ASR statistics byte budget");
  control.domain = IsolatedWorkerDomain::kFileParse;
  control.compile_deadline = std::min(
      control.compile_deadline, Clock::now() + std::chrono::milliseconds(2000));
  const char* entry = "--asr-statistics-worker";
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  if (!worker_entry.empty()) entry = worker_entry.c_str();
#endif
  std::unique_ptr<detail::GrammarProcess> process;
  GrammarFailure cause;
  if (!detail::GrammarProcess::Start(entry, control, &process, &cause))
    return fail(cause, "ASR statistics worker unavailable");
  Request request{kMagic, text.size()};
  Reply reply;
  const auto transfer = [&](void* data, size_t bytes, bool write) {
    return process->Transfer(data, bytes, write, control.compile_deadline,
                             control.cancelled);
  };
  if (!transfer(&request, sizeof(request), true) ||
      !transfer(const_cast<char*>(text.data()), text.size(), true) ||
      !transfer(&reply, sizeof(reply), false))
    return fail(process->Failure(), "ASR statistics transfer failed");
  std::string trailing;
  if (!process->CollectOutput(&trailing, 0, control.compile_deadline,
                              control.cancelled))
    return fail(process->Failure(), "ASR statistics completion unconfirmed");
  if (reply.magic != kMagic || reply.failure > 3)
    return fail(GrammarFailure::kWorker, "ASR statistics protocol invalid");
  if (reply.failure)
    return fail(reply.failure == 1   ? GrammarFailure::kResource
                : reply.failure == 2 ? GrammarFailure::kDependency
                                     : GrammarFailure::kWorker,
                "ASR compression diagnostics unavailable");
  if (reply.text_bytes != text.size() || !reply.compressed_bytes ||
      reply.compressed_bytes > kTextLimit + 65536 || !reply.version[0] ||
      strnlen(reply.version, sizeof(reply.version)) >= sizeof(reply.version) ||
      strnlen(reply.sha256, sizeof(reply.sha256)) != 64 ||
      !std::all_of(reply.sha256, reply.sha256 + 64, [](char c) {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
      }))
    return fail(GrammarFailure::kWorker, "ASR compression result invalid");
  if (control.cancelled && control.cancelled())
    return fail(GrammarFailure::kCancelled, "ASR statistics cancelled");
  if (Clock::now() >= control.compile_deadline)
    return fail(GrammarFailure::kTimeout, "ASR statistics deadline");
  *out = {reply.text_bytes, reply.compressed_bytes, reply.version,
          reply.sha256};
  return {};
}

int MaybeRunAsrStatisticsWorker(int argc, char** argv) {
  if (argc < 2) return -1;
  bool missing = false;
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  missing = !std::strcmp(argv[1], "--asr-statistics-missing-worker");
#endif
  if (std::strcmp(argv[1], "--asr-statistics-worker") && !missing) return -1;
  try {
    return Worker(argc, argv, missing);
  } catch (...) {
    return 3;
  }
}
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
void SetAsrStatisticsWorkerForTesting(std::string entry) {
  worker_entry = std::move(entry);
}
#endif
}  // namespace q4t::server
