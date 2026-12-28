#include "q4t/server/file_webp.h"

#include <sys/resource.h>

#include <algorithm>
#include <cstring>
#include <string>
#include <vector>

#include "file_webp_protocol.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/vision/webp.h"
#include "q4t/io/deflate.h"
#include "q4t/vision/media_plan.h"

namespace q4t::server {
namespace {
using namespace webp_detail;
bool Identify(Result* result, bool missing, bool webp) {
  if (webp) {
    if (missing) return false;
    static_assert(sizeof(vision::webp::kVersion) <=
                  sizeof(result->decoder_version));
    std::memcpy(result->decoder_version, vision::webp::kVersion,
                sizeof(vision::webp::kVersion));
    std::memcpy(result->decoder_sha256, vision::webp::SourceSha256(),
                sizeof(result->decoder_sha256));
  }
  static_assert(sizeof(io::kDeflateVersion) <= sizeof(result->encoder_version));
  std::memcpy(result->encoder_version, io::kDeflateVersion,
              sizeof(io::kDeflateVersion));
  std::memcpy(result->encoder_sha256, io::DeflateSourceSha256(),
              sizeof(result->encoder_sha256));
  return true;
}
void Big32(uint32_t value, std::string* bytes) {
  for (int shift : {24, 16, 8, 0}) bytes->push_back(char(value >> shift));
}
void Chunk(std::string_view type, std::string_view value, std::string* png) {
  Big32(static_cast<uint32_t>(value.size()), png);
  const size_t start = png->size();
  png->append(type);
  png->append(value);
  Big32(io::PngCrc32(std::string_view(*png).substr(start)), png);
}
Failure Convert(const Request& request, const std::string& source,
                std::string* png) {
  const bool webp = IsWebpImage(source);
  const bool preview = request.preview_edge != 0;
  const auto* bytes = reinterpret_cast<const uint8_t*>(source.data());
  WebpHeader original;
  if (webp) {
    if (!ReadWebpHeader(source, &original).ok()) return Failure::kInvalid;
  } else {
    vision::MediaHeader header;
    if (!preview || !vision::ReadMediaHeader({bytes, source.size()}, &header))
      return Failure::kInvalid;
    original = {header.width, header.height};
  }
  if (original.width > request.edge || original.height > request.edge ||
      uint64_t{original.width} * original.height > request.pixels)
    return Failure::kCapacity;
  WebpHeader header = original;
  if (preview) {
    const auto longest = std::max(original.width, original.height);
    header = {PreviewDimension(original.width, longest),
              PreviewDimension(original.height, longest)};
  }
  std::vector<uint8_t> rgb;
  if (webp) {
    if (!vision::webp::Decode(source, original.width, original.height,
                              header.width, header.height, preview, &rgb))
      return Failure::kInvalid;
  } else if (!vision::DecodePreviewRgba(bytes, source.size(), original.width,
                                        original.height, header.width,
                                        header.height, &rgb)) {
    return Failure::kInvalid;
  }
  const size_t stride = size_t{header.width} * (preview ? 4 : 3);
  std::string scanlines((stride + 1) * header.height, '\0');
  for (size_t row = 0; row < header.height; ++row)
    std::memcpy(scanlines.data() + row * (stride + 1) + 1,
                rgb.data() + row * stride, stride);
  std::string compressed;
  if (!io::EncodeZlib(scanlines, request.output_bytes - 57, &compressed))
    return Failure::kCapacity;
  *png = "\x89PNG\r\n\x1a\n";
  std::string ihdr;
  Big32(header.width, &ihdr);
  Big32(header.height, &ihdr);
  ihdr.append(preview ? "\x08\x06\0\0\0" : "\x08\x02\0\0\0", 5);
  Chunk("IHDR", ihdr, png);
  Chunk("IDAT", compressed, png);
  Chunk("IEND", {}, png);
  return png->size() <= request.output_bytes ? Failure::kNone
                                             : Failure::kCapacity;
}
int Run(int argc, char** argv, bool missing) {
  if (!detail::EnterGrammarWorker(argc, argv)) return 2;
  if (!detail::TightenWorkerLimit(RLIMIT_CPU, 30)) return 2;
  Result result;
  std::string png;
  bool ready_sent = false;
  try {
    Request request;
    if (!detail::WorkerTransfer(&request, sizeof(request), false) ||
        request.magic != kMagic || !request.bytes ||
        request.bytes > kFileInputBytes || !request.pixels ||
        request.pixels > (256ULL << 20) || !request.edge ||
        request.edge > 65536 || request.output_bytes < 1024 ||
        request.output_bytes > (256ULL << 20) ||
        (request.preview_edge && request.preview_edge != kPreviewEdge))
      return 3;
    std::string source(request.bytes, '\0');
    if (!detail::WorkerTransfer(source.data(), source.size(), false)) return 3;
    Ready ready = Ready::kReady;
    if (!Identify(&result, missing,
                  !request.preview_edge || IsWebpImage(source))) {
      ready = Ready::kDependency;
    } else if (!detail::EnterNativeDocumentSandbox()) {
      ready = Ready::kSandbox;
    }
    if (!detail::WorkerTransfer(&ready, sizeof(ready), true)) return 3;
    ready_sent = true;
    if (ready != Ready::kReady) return 0;
    result.failure = Convert(request, source, &png);
  } catch (const std::bad_alloc&) {
    result.failure = Failure::kCapacity;
  } catch (...) {
    result.failure = Failure::kInvalid;
  }
  if (!ready_sent) {
    auto ready = result.failure == Failure::kCapacity ? Ready::kCapacity
                                                      : Ready::kInvalid;
    return detail::WorkerTransfer(&ready, sizeof(ready), true) ? 0 : 3;
  }
  if (result.failure == Failure::kNone) result.bytes = png.size();
  if (!detail::WorkerTransfer(&result, sizeof(result), true)) return 3;
  if (result.bytes && !detail::WorkerTransfer(png.data(), png.size(), true))
    return 3;
  return 0;
}
}  // namespace
int MaybeRunFileWebpWorker(int argc, char** argv) {
  if (argc < 2) return -1;
  bool missing = false;
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  missing = !std::strcmp(argv[1], "--file-webp-missing-worker");
#endif
  if (std::strcmp(argv[1], "--file-webp-worker") && !missing) return -1;
  try {
    return Run(argc, argv, missing);
  } catch (...) {
    return 3;
  }
}
}  // namespace q4t::server
