#pragma once

#include <cstdint>

namespace q4t::server::detail {
// Private, native-endian protocol between two execs of the same pinned ELF.
// No serialized library objects cross the boundary. Every frame is bounded.
inline constexpr uint32_t kGrammarWireMagic = 0x51475432;
inline constexpr uint32_t kGrammarInputLimit = 32 * 1024 * 1024;
inline constexpr uint32_t kGrammarDescriptionLimit = 2 * 1024 * 1024;
enum class WorkerCode : uint32_t {
  kOk,
  kResource,
  kInvalid,
  kInternal,
  kDependency,
  kEmptyResponse,
  kInvalidRegex,
  kInvalidLark
};
struct GrammarReply {
  uint32_t magic = kGrammarWireMagic;
  WorkerCode code = WorkerCode::kOk;
  uint32_t flags = 0;  // bit 0: terminated; bit 1: mask is restrictive
  uint32_t words = 0;
  uint32_t receipts = 0;
  uint32_t reserved = 0;
  uint64_t reported_rss_bytes = 0;  // post-exec VmHWM; zero means unavailable
};
static_assert(sizeof(GrammarReply) == 32);
}  // namespace q4t::server::detail
