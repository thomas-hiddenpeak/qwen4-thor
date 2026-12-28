#pragma once

#include <string_view>

namespace q4t::server {

inline bool ValidApplicationId(std::string_view id) {
  if (id.empty() || id.size() > 128) return false;
  for (const char c : id)
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
          (c >= '0' && c <= '9') || c == '_' || c == '-'))
      return false;
  return true;
}

inline std::string_view LiveResourceId(std::string_view path, std::string_view suffix) {
  constexpr std::string_view prefix = "/v1/live/sessions/";
  if (!path.starts_with(prefix) || !path.ends_with(suffix) ||
      path.size() <= prefix.size() + suffix.size())
    return {};
  const auto id =
      path.substr(prefix.size(), path.size() - prefix.size() - suffix.size());
  return id.starts_with("live_") && id.size() > 5 && ValidApplicationId(id)
             ? id
             : std::string_view{};
}

inline std::string_view SipControlId(std::string_view path, std::string_view suffix) {
  constexpr std::string_view prefix = "/v1/realtime/calls/";
  if (!path.starts_with(prefix)) return LiveResourceId(path, suffix);
  path.remove_prefix(prefix.size());
  if (!path.ends_with(suffix)) return {};
  path.remove_suffix(suffix.size());
  return path.starts_with("rtc_") && path.size() > 4 && ValidApplicationId(path)
             ? path : std::string_view{};
}
inline std::string_view SipRejectId(std::string_view path) {
  return SipControlId(path, "/reject");
}
inline bool IsSipHangup(std::string_view method, std::string_view path) {
  return method == "POST" && !SipControlId(path, "/hangup").empty();
}
inline bool IsSipRefer(std::string_view method, std::string_view path) {
  return method == "POST" && !SipControlId(path, "/refer").empty();
}
inline bool IsSipReject(std::string_view method, std::string_view path) {
  return method == "POST" && !SipRejectId(path).empty();
}

inline std::string_view LiveRecordingId(std::string_view path) {
  return LiveResourceId(path, "/content");
}
inline std::string_view LiveSidebandId(std::string_view target) {
  return LiveResourceId(target.substr(0, target.find('?')), "/attach");
}
inline std::string_view RealtimeSidebandId(std::string_view target) {
  constexpr std::string_view prefix = "/v1/realtime?call_id=";
  if (!target.starts_with(prefix)) return {};
  target.remove_prefix(prefix.size());
  return target.starts_with("rtc_") && target.size() > 4 &&
                 ValidApplicationId(target)
             ? target : std::string_view{};
}
inline bool IsCallSideband(std::string_view target) {
  return !LiveSidebandId(target).empty() || !RealtimeSidebandId(target).empty();
}
inline std::string_view LiveForkId(std::string_view path) {
  return LiveResourceId(path, "/fork");
}
// Exact WebSocket targets; adapters validate their own query semantics.
inline bool IsRealtimeTranslationTarget(std::string_view target) {
  return target.substr(0, target.find('?')) == "/v1/realtime/translations";
}
inline bool IsTranslationCall(std::string_view target) {
  return target == "/v1/realtime/translations/calls";
}
inline bool IsRealtimeOffer(std::string_view target) {
  return target == "/v1/realtime/calls" || IsTranslationCall(target);
}
inline bool ValidRealtimeTranslationTarget(std::string_view target) {
  return target == "/v1/realtime/translations" ||
         target == "/v1/realtime/translations?model=gpt-realtime-translate";
}
inline bool IsRealtimeCredentialTarget(std::string_view path) {
  return path == "/v1/realtime/client_secrets" ||
         path == "/v1/realtime/translations/client_secrets" ||
         path == "/v1/realtime/transcription_sessions" ||
         path == "/v1/realtime/sessions";
}

inline bool IsRealtimeTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/realtime" || IsRealtimeTranslationTarget(target) ||
         path == "/v1/live/sessions" ||
         !LiveSidebandId(target).empty() || !LiveForkId(target).empty();
}
inline bool IsRealtimeUpgrade(std::string_view method,
                              std::string_view target) {
  return method == "GET" && IsRealtimeTarget(target);
}
inline bool IsResponsesUpgrade(std::string_view method,
                               std::string_view target) {
  return method == "GET" && target == "/v1/responses";
}
inline bool IsWebSocketTarget(std::string_view method, std::string_view target) {
  return IsRealtimeUpgrade(method, target) || IsResponsesUpgrade(method, target);
}

inline bool IsLiveMediaCreate(std::string_view method, std::string_view target) {
  return method == "POST" &&
         (IsRealtimeOffer(target) || target == "/v1/live/sessions" ||
          !LiveForkId(target).empty() ||
          !SipControlId(target, "/accept").empty());
}

inline bool IsRealtimeTraceTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/realtime/traces" ||
         path.starts_with("/v1/realtime/traces/");
}
inline bool RealtimeTraceMethodAllowed(std::string_view method,
                                       std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/realtime/traces";
  if (target.find('#') != target.npos) return false;
  if (path == root) return method == "GET";
  return path.starts_with(root) && path.size() > root.size() &&
         path[root.size()] == '/' &&
         ValidApplicationId(path.substr(root.size() + 1)) &&
         (method == "GET" || method == "DELETE");
}

enum class McpTunnelRouteKind { kInvalid, kMetadata, kPoll, kResponse };
struct McpTunnelApiRoute {
  McpTunnelRouteKind kind = McpTunnelRouteKind::kInvalid;
  std::string_view id;
};
inline bool IsMcpTunnelTarget(std::string_view path) {
  path = path.substr(0, path.find('?'));
  return path == "/v1/tunnels" || path.starts_with("/v1/tunnels/");
}
inline McpTunnelApiRoute ParseMcpTunnelRoute(std::string_view path) {
  if (path.find('#') != path.npos || !path.starts_with("/v1/tunnels/"))
    return {};
  path = path.substr(12);
  path = path.substr(0, path.find('?'));
  const auto slash = path.find('/');
  const auto id = path.substr(0, slash);
  if (!ValidApplicationId(id)) return {};
  if (slash == path.npos) return {McpTunnelRouteKind::kMetadata, id};
  const auto action = path.substr(slash);
  if (action == "/poll") return {McpTunnelRouteKind::kPoll, id};
  if (action == "/response") return {McpTunnelRouteKind::kResponse, id};
  return {};
}
inline bool McpTunnelMethodAllowed(std::string_view method,
                                   std::string_view path) {
  const auto route = ParseMcpTunnelRoute(path);
  return route.kind == McpTunnelRouteKind::kResponse ? method == "POST"
         : route.kind == McpTunnelRouteKind::kMetadata ||
                 route.kind == McpTunnelRouteKind::kPoll
             ? method == "GET"
             : false;
}
inline bool IsMcpTunnelPoll(std::string_view method, std::string_view path) {
  return method == "GET" &&
         ParseMcpTunnelRoute(path).kind == McpTunnelRouteKind::kPoll;
}
inline bool IsMcpTunnelResponse(std::string_view method,
                                std::string_view path) {
  return method == "POST" &&
         ParseMcpTunnelRoute(path).kind == McpTunnelRouteKind::kResponse;
}
inline bool IsMcpTunnelMetadata(std::string_view method,
                                std::string_view path) {
  return method == "GET" &&
         ParseMcpTunnelRoute(path).kind == McpTunnelRouteKind::kMetadata;
}

enum class VectorStoreRouteKind {
  kInvalid, kStores, kStore, kFiles, kFile, kContent, kBatches, kBatch,
  kBatchFiles, kBatchCancel, kSearch
};
struct VectorStoreRoute {
  VectorStoreRouteKind kind = VectorStoreRouteKind::kInvalid;
  std::string_view store, child;
};
inline bool IsVectorStoreTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/vector_stores" ||
         path.starts_with("/v1/vector_stores/");
}
inline VectorStoreRoute ParseVectorStoreRoute(std::string_view target) {
  using Kind = VectorStoreRouteKind;
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/vector_stores";
  if (path == root) return {Kind::kStores, {}, {}};
  if (!path.starts_with("/v1/vector_stores/")) return {};
  path.remove_prefix(root.size() + 1);
  auto slash = path.find('/');
  const auto store = path.substr(0, slash);
  if (!ValidApplicationId(store)) return {};
  if (slash == path.npos) return {Kind::kStore, store, {}};
  path.remove_prefix(slash + 1);
  if (path == "search") return {Kind::kSearch, store, {}};
  slash = path.find('/');
  const auto collection = path.substr(0, slash);
  const bool files = collection == "files";
  if (!files && collection != "file_batches") return {};
  if (slash == path.npos)
    return {files ? Kind::kFiles : Kind::kBatches, store, {}};
  path.remove_prefix(slash + 1);
  slash = path.find('/');
  const auto child = path.substr(0, slash);
  if (!ValidApplicationId(child)) return {};
  if (slash == path.npos)
    return {files ? Kind::kFile : Kind::kBatch, store, child};
  const auto action = path.substr(slash);
  if (files && action == "/content") return {Kind::kContent, store, child};
  if (!files && action == "/files") return {Kind::kBatchFiles, store, child};
  if (!files && action == "/cancel") return {Kind::kBatchCancel, store, child};
  return {};
}
inline std::string_view VectorStoreAllowedMethods(VectorStoreRouteKind kind) {
  using Kind = VectorStoreRouteKind;
  switch (kind) {
    case Kind::kStores:
    case Kind::kFiles: return "GET, POST";
    case Kind::kStore:
    case Kind::kFile: return "GET, POST, DELETE";
    case Kind::kContent:
    case Kind::kBatch:
    case Kind::kBatchFiles: return "GET";
    case Kind::kBatches:
    case Kind::kSearch:
    case Kind::kBatchCancel: return "POST";
    case Kind::kInvalid: return {};
  }
  return {};
}
inline bool VectorStoreMethodAllowed(std::string_view method,
                                      std::string_view target) {
  const auto allowed =
      VectorStoreAllowedMethods(ParseVectorStoreRoute(target).kind);
  return (method == "GET" || method == "POST" || method == "DELETE") &&
         allowed.find(method) != allowed.npos;
}
// A file can be detached and reattached at the same public URI. A retry
// count alone cannot identify the membership or revision the caller saw.
inline bool IsVectorStoreWrite(std::string_view method,
                               std::string_view target) {
  using Kind = VectorStoreRouteKind;
  const auto kind = ParseVectorStoreRoute(target).kind;
  if (method == "DELETE") return kind == Kind::kStore || kind == Kind::kFile;
  return method == "POST" &&
         (kind == Kind::kStores || kind == Kind::kStore ||
          kind == Kind::kFiles || kind == Kind::kFile || kind == Kind::kBatches);
}
inline bool IsVectorStoreCancellation(std::string_view method,
                                       std::string_view target) {
  return method == "POST" && ParseVectorStoreRoute(target).kind ==
                                 VectorStoreRouteKind::kBatchCancel;
}
inline bool IsVectorBatchResource(std::string_view method,
                                  std::string_view target) {
  using Kind = VectorStoreRouteKind;
  const auto kind = ParseVectorStoreRoute(target).kind;
  return (method == "POST" &&
          (kind == Kind::kBatches || kind == Kind::kBatchCancel)) ||
         (method == "GET" && kind == Kind::kBatch);
}
inline bool IsVectorStoreObservation(std::string_view method,
                                      std::string_view target) {
  using Kind = VectorStoreRouteKind;
  const auto kind = ParseVectorStoreRoute(target).kind;
  return ((method == "GET" || method == "DELETE") &&
          (kind == Kind::kStore || kind == Kind::kFile)) ||
         (method == "GET" && kind == Kind::kBatch);
}

inline bool IsConversationTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/conversations" || path.starts_with("/v1/conversations/");
}

inline bool IsBatchTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/batches" || path.starts_with("/v1/batches/");
}
inline bool BatchMethodAllowed(std::string_view method,
                               std::string_view target) {
  if (target.find('#') != target.npos) return false;
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/batches";
  if (path == root) return method == "GET" || method == "POST";
  if (!path.starts_with("/v1/batches/")) return false;
  path.remove_prefix(root.size() + 1);
  const auto slash = path.find('/');
  if (!ValidApplicationId(path.substr(0, slash))) return false;
  return slash == path.npos
             ? method == "GET"
             : path.substr(slash) == "/cancel" && method == "POST";
}
inline bool IsBatchCancellation(std::string_view method,
                                std::string_view target) {
  return BatchMethodAllowed(method, target) && method == "POST" &&
         target.substr(0, target.find('?')).ends_with("/cancel");
}
inline bool IsBatchObservation(std::string_view method,
                               std::string_view target) {
  // The bounded but larger list uses business capacity; small retrieve and
  // cancellation retain independent access while generation is saturated.
  return method == "GET" && BatchMethodAllowed(method, target) &&
         target.substr(0, target.find('?')) != "/v1/batches";
}

inline bool IsFileTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/files" || path.starts_with("/v1/files/");
}
inline bool FileMethodAllowed(std::string_view method,
                               std::string_view target) {
  if (target.find('#') != target.npos) return false;
  auto path = target.substr(0, target.find('?'));
  if (path == "/v1/files") return method == "GET" || method == "POST";
  if (!path.starts_with("/v1/files/")) return false;
  path.remove_prefix(10);
  const auto slash = path.find('/');
  if (!ValidApplicationId(path.substr(0, slash))) return false;
  if (slash == path.npos) return method == "GET" || method == "DELETE";
  return path.substr(slash) == "/content" && method == "GET";
}
inline bool IsFileMetadata(std::string_view method, std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  // Lists and content downloads use the business resource partition. Small
  // metadata/delete operations may share the reserved observation partition.
  return FileMethodAllowed(method, target) && path != "/v1/files" &&
         !path.ends_with("/content");
}

inline bool IsUploadTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/uploads" || path.starts_with("/v1/uploads/");
}
inline bool UploadMethodAllowed(std::string_view method,
                                std::string_view target) {
  if (method != "POST" || target.find('#') != target.npos) return false;
  auto path = target.substr(0, target.find('?'));
  if (path == "/v1/uploads") return true;
  if (!path.starts_with("/v1/uploads/")) return false;
  path.remove_prefix(12);
  const auto slash = path.find('/');
  if (slash == path.npos || !ValidApplicationId(path.substr(0, slash)))
    return false;
  const auto action = path.substr(slash);
  return action == "/parts" || action == "/complete" || action == "/cancel";
}
inline bool IsUploadCancellation(std::string_view method,
                                 std::string_view target) {
  return UploadMethodAllowed(method, target) &&
         target.substr(0, target.find('?')).ends_with("/cancel");
}
// Only these POSTs allocate a new resource. Completion and cancellation
// already have a stable Upload ID and their own reconciliation rules.
inline bool IsFileCreationTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/files" || path == "/v1/uploads" ||
         (path.ends_with("/parts") && UploadMethodAllowed("POST", target));
}
inline bool IsVoiceTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/audio/voices" || path.starts_with("/v1/audio/voices/") ||
         path == "/v1/audio/voice_consents" ||
         path.starts_with("/v1/audio/voice_consents/");
}
inline bool VoiceMethodAllowed(std::string_view method,
                               std::string_view target) {
  if (!IsVoiceTarget(target) || target.find('#') != target.npos) return false;
  const auto path = target.substr(0, target.find('?'));
  const bool consent = path.starts_with("/v1/audio/voice_consents");
  const std::string_view root =
      consent ? "/v1/audio/voice_consents" : "/v1/audio/voices";
  if (path == root) return method == "POST" || (consent && method == "GET");
  if (!ValidApplicationId(path.substr(root.size() + 1))) return false;
  return method == "DELETE" ||
         (consent && (method == "POST" || method == "GET"));
}
inline bool IsVoiceCreation(std::string_view method, std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return method == "POST" &&
         (path == "/v1/audio/voices" || path == "/v1/audio/voice_consents");
}
inline bool IsVoiceMetadata(std::string_view method, std::string_view target) {
  return VoiceMethodAllowed(method, target) && !IsVoiceCreation(method, target);
}
inline bool IsTranscriptionTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/audio/transcriptions" || path == "/v1/audio/translations";
}

inline bool IsResponsesTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/responses" || path.starts_with("/v1/responses/");
}

inline bool IsResponsesCompaction(std::string_view target) {
  return target.substr(0, target.find('?')) == "/v1/responses/compact";
}

inline bool IsResponsesTokenCount(std::string_view target) {
  return target.substr(0, target.find('?')) == "/v1/responses/input_tokens";
}

inline bool IsAssistantTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  if (target.find('#') != target.npos) return false;
  if (path == "/v1/assistants") return true;
  constexpr std::string_view prefix = "/v1/assistants/";
  if (!path.starts_with(prefix)) return false;
  const auto id = path.substr(prefix.size());
  return id.starts_with("asst_") && id.size() > 5 && ValidApplicationId(id);
}

enum class ContainerRouteKind {
  kNone,
  kCollection,
  kContainer,
  kFiles,
  kFile,
  kContent
};
struct ContainerRoute {
  ContainerRouteKind kind = ContainerRouteKind::kNone;
  std::string_view container, file;
};
inline ContainerRoute ParseContainerRoute(std::string_view target) {
  using Kind = ContainerRouteKind;
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  if (path == "/v1/containers") return {Kind::kCollection, {}, {}};
  constexpr std::string_view prefix = "/v1/containers/";
  if (!path.starts_with(prefix)) return {};
  path.remove_prefix(prefix.size());
  auto sep = path.find('/');
  const auto id = path.substr(0, sep);
  if (!id.starts_with("cntr_") || id.size() == 5 || !ValidApplicationId(id))
    return {};
  if (sep == path.npos) return {Kind::kContainer, id, {}};
  path.remove_prefix(sep + 1);
  if (path == "files") return {Kind::kFiles, id, {}};
  if (!path.starts_with("files/")) return {};
  path.remove_prefix(6);
  sep = path.find('/');
  const auto file = path.substr(0, sep);
  if (!file.starts_with("cfile_") || file.size() == 6 ||
      !ValidApplicationId(file))
    return {};
  if (sep == path.npos) return {Kind::kFile, id, file};
  if (path.substr(sep) == "/content") return {Kind::kContent, id, file};
  return {};
}
inline bool IsContainerTarget(std::string_view target) {
  return ParseContainerRoute(target).kind != ContainerRouteKind::kNone;
}
inline bool ContainerMethodAllowed(std::string_view method,
                                   std::string_view target) {
  using Kind = ContainerRouteKind;
  const auto kind = ParseContainerRoute(target).kind;
  if (method == "GET") return kind != Kind::kNone;
  if (method == "POST")
    return kind == Kind::kCollection || kind == Kind::kFiles;
  return method == "DELETE" &&
         (kind == Kind::kContainer || kind == Kind::kFile);
}
inline bool IsContainerObservation(std::string_view method,
                                   std::string_view target) {
  return (method == "GET" || method == "DELETE") &&
         ContainerMethodAllowed(method, target) &&
         ParseContainerRoute(target).kind != ContainerRouteKind::kContent;
}

enum class SkillRouteKind {
  kNone,
  kCollection,
  kSkill,
  kContent,
  kVersions,
  kVersion,
  kVersionContent
};
struct SkillRoute {
  SkillRouteKind kind = SkillRouteKind::kNone;
  std::string_view skill, version;
};

inline bool ValidSkillVersionNumber(std::string_view value) {
  return !value.empty() && value.size() <= 19 && value.front() != '0' &&
         value.find_first_not_of("0123456789") == value.npos;
}

inline SkillRoute ParseSkillRoute(std::string_view target) {
  using Kind = SkillRouteKind;
  if (target.find('#') != target.npos) return {};
  const auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/skills";
  if (path == root) return {Kind::kCollection, {}, {}};
  if (!path.starts_with("/v1/skills/")) return {};
  auto suffix = path.substr(root.size() + 1);
  auto slash = suffix.find('/');
  const auto id = suffix.substr(0, slash);
  if (!ValidApplicationId(id) || !id.starts_with("skill_") || id.size() < 7)
    return {};
  if (slash == suffix.npos) return {Kind::kSkill, id, {}};
  suffix.remove_prefix(slash + 1);
  if (suffix == "content") return {Kind::kContent, id, {}};
  if (suffix == "versions") return {Kind::kVersions, id, {}};
  if (!suffix.starts_with("versions/")) return {};
  suffix.remove_prefix(9);
  slash = suffix.find('/');
  const auto v = suffix.substr(0, slash);
  if (!ValidApplicationId(v)) return {};
  if (slash == suffix.npos) return {Kind::kVersion, id, v};
  if (suffix.substr(slash) == "/content") return {Kind::kVersionContent, id, v};
  return {};
}
inline bool IsSkillTarget(std::string_view target) {
  return ParseSkillRoute(target).kind != SkillRouteKind::kNone;
}
inline bool SkillMethodAllowed(std::string_view method,
                               std::string_view target) {
  using Kind = SkillRouteKind;
  const auto kind = ParseSkillRoute(target).kind;
  if (method == "GET") return kind != Kind::kNone;
  if (method == "POST")
    return kind == Kind::kCollection || kind == Kind::kVersions ||
           kind == Kind::kSkill;
  return method == "DELETE" && (kind == Kind::kSkill || kind == Kind::kVersion);
}
// File creation and upload parts have receipt lookup. These resource
// mutations have no receipt and can affect a newer container or skill.
inline bool IsUnreceiptedFileWrite(std::string_view method,
                                   std::string_view target) {
  if (method != "POST" && method != "DELETE") return false;
  return SkillMethodAllowed(method, target) ||
         ContainerMethodAllowed(method, target) ||
         (method == "DELETE" && FileMethodAllowed(method, target));
}

inline bool IsSkillObservation(std::string_view method,
                               std::string_view target) {
  using Kind = SkillRouteKind;
  const auto kind = ParseSkillRoute(target).kind;
  return (method == "GET" || method == "DELETE") &&
         SkillMethodAllowed(method, target) && kind != Kind::kContent &&
         kind != Kind::kVersionContent;
}
inline bool IsSkillCreation(std::string_view method, std::string_view target) {
  const auto kind = ParseSkillRoute(target).kind;
  return method == "POST" && (kind == SkillRouteKind::kCollection ||
                              kind == SkillRouteKind::kVersions);
}

// Container file creation also accepts a small JSON reference. Only the MIME
// upload gets the streaming file allowance at both admission boundaries.
inline bool IsMultipartForm(std::string_view type) {
  type = type.substr(0, type.find(';'));
  const auto end = type.find_last_not_of(" \t");
  if (end == type.npos) return false;
  type = type.substr(0, end + 1);
  constexpr std::string_view form = "multipart/form-data";
  if (type.size() != form.size()) return false;
  for (size_t i = 0; i < type.size(); ++i) {
    auto c = type[i];
    if (c >= 'A' && c <= 'Z') c = static_cast<char>(c + ('a' - 'A'));
    if (c != form[i]) return false;
  }
  return true;
}

struct ChatKitTransfer {
  std::string_view session, file;
};

inline ChatKitTransfer ChatKitAttachmentPath(std::string_view target) {
  constexpr std::string_view prefix = "/v1/chatkit/attachments/";
  constexpr std::string_view hex = "0123456789abcdef";
  if (!target.starts_with(prefix)) return {};
  target.remove_prefix(prefix.size());
  const auto slash = target.find('/');
  if (slash == target.npos) return {};
  const auto session = target.substr(0, slash), file = target.substr(slash + 1);
  if (!session.starts_with("cksess_") || session.size() != 71 ||
      session.substr(7).find_first_not_of(hex) != target.npos ||
      !file.starts_with("file_") || file.size() != 37 ||
      file.substr(5).find_first_not_of(hex) != target.npos)
    return {};
  return {session, file};
}

inline ChatKitTransfer ParseChatKitTransfer(std::string_view method,
                                            std::string_view target) {
  return method == "PUT" ? ChatKitAttachmentPath(target) : ChatKitTransfer{};
}

// The native gateway forwards the ticket in a header and drops the query.
// The public URL permits exactly one URL-safe ticket, with no decoding.
inline ChatKitTransfer ParseChatKitPreview(std::string_view method,
                                           std::string_view target) {
  if (method != "GET") return {};
  const auto mark = target.find('?');
  auto path = target.substr(0, mark);
  if (!path.ends_with("/preview")) return {};
  if (mark != target.npos) {
    const auto query = target.substr(mark + 1);
    if (!query.starts_with("ticket=ckpv_") || query.size() > 200 ||
        query.find_first_not_of(
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789._-",
            7) != query.npos)
      return {};
  }
  path.remove_suffix(8);
  return ChatKitAttachmentPath(path);
}

inline bool IsChatKitUpload(std::string_view method, std::string_view target) {
  return (method == "POST" && target == "/v1/chatkit/attachments") ||
         !ParseChatKitTransfer(method, target).file.empty();
}

inline constexpr std::string_view kVideoCharacters = "/v1/videos/characters";

inline std::string_view VideoCharacterId(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  if (!path.starts_with(kVideoCharacters) ||
      path.substr(kVideoCharacters.size(), 6) != "/char_")
    return {};
  const auto id = path.substr(kVideoCharacters.size() + 1);
  return id.size() > 5 && ValidApplicationId(id) ? id : std::string_view{};
}

inline bool VideoCharacterMethodAllowed(std::string_view method,
                                        std::string_view target) {
  return (method == "POST" &&
          target.substr(0, target.find('?')) == kVideoCharacters) ||
         (method == "GET" && !VideoCharacterId(target).empty());
}

inline bool IsBinaryUpload(std::string_view method, std::string_view target,
                           std::string_view content_type = {}) {
  const auto path = target.substr(0, target.find('?'));
  return IsChatKitUpload(method, target) ||
         (method == "POST" &&
          (path == "/v1/files" || IsTranscriptionTarget(target) ||
           path == kVideoCharacters ||
           IsVoiceCreation(method, target) ||
           (IsSkillCreation(method,target) && IsMultipartForm(content_type)) ||
           (ParseContainerRoute(target).kind == ContainerRouteKind::kFiles &&
            IsMultipartForm(content_type)))) ||
         (UploadMethodAllowed(method, target) && path.ends_with("/parts"));
}

enum class AssistantThreadRouteKind { kNone, kCollection, kThread, kMessages, kMessage };
struct AssistantThreadRoute {
  AssistantThreadRouteKind kind = AssistantThreadRouteKind::kNone;
  std::string_view thread, message;
};

inline AssistantThreadRoute ParseAssistantThreadRoute(std::string_view target) {
  using Kind = AssistantThreadRouteKind;
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  if (path == "/v1/threads") return {Kind::kCollection, {}, {}};
  constexpr std::string_view prefix = "/v1/threads/";
  if (!path.starts_with(prefix)) return {};
  path.remove_prefix(prefix.size());
  const auto sep = path.find('/');
  const auto thread = path.substr(0, sep);
  if (!thread.starts_with("thread_") || thread.size() == 7 ||
      !ValidApplicationId(thread)) return {};
  if (sep == path.npos) return {Kind::kThread, thread, {}};
  path.remove_prefix(sep + 1);
  if (path == "messages") return {Kind::kMessages, thread, {}};
  if (!path.starts_with("messages/")) return {};
  const auto message = path.substr(9);
  if (!message.starts_with("msg_") || message.size() == 4 ||
      !ValidApplicationId(message)) return {};
  return {Kind::kMessage, thread, message};
}

enum class AssistantRunRouteKind {
  kNone,
  kCreateThread,
  kRuns,
  kRun,
  kCancel,
  kSubmit,
  kSteps,
  kStep
};
struct AssistantRunRoute {
  AssistantRunRouteKind kind = AssistantRunRouteKind::kNone;
  std::string_view thread, run, step;
};
inline AssistantRunRoute ParseAssistantRunRoute(std::string_view target) {
  using Kind = AssistantRunRouteKind;
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  if (path == "/v1/threads/runs") return {Kind::kCreateThread, {}, {}, {}};
  if (!path.starts_with("/v1/threads/")) return {};
  path.remove_prefix(12);
  const auto slash = path.find('/');
  const auto thread = path.substr(0, slash);
  if (slash == path.npos || !thread.starts_with("thread_") ||
      thread.size() <= 7 || !ValidApplicationId(thread))
    return {};
  path.remove_prefix(slash + 1);
  if (path == "runs") return {Kind::kRuns, thread, {}, {}};
  if (!path.starts_with("runs/")) return {};
  path.remove_prefix(5);
  const auto next = path.find('/');
  const auto run = path.substr(0, next);
  if (!run.starts_with("run_") || run.size() <= 4 || !ValidApplicationId(run))
    return {};
  if (next == path.npos) return {Kind::kRun, thread, run, {}};
  path.remove_prefix(next + 1);
  if (path == "cancel") return {Kind::kCancel, thread, run, {}};
  if (path == "submit_tool_outputs") return {Kind::kSubmit, thread, run, {}};
  if (path == "steps") return {Kind::kSteps, thread, run, {}};
  if (!path.starts_with("steps/")) return {};
  const auto step = path.substr(6);
  if (!step.starts_with("step_") || step.size() <= 5 ||
      !ValidApplicationId(step))
    return {};
  return {Kind::kStep, thread, run, step};
}
inline bool AssistantRunMethodAllowed(std::string_view method,
                                      std::string_view target) {
  using Kind = AssistantRunRouteKind;
  switch (ParseAssistantRunRoute(target).kind) {
    case Kind::kCreateThread:
    case Kind::kCancel:
    case Kind::kSubmit:
      return method == "POST";
    case Kind::kRuns:
    case Kind::kRun:
      return method == "GET" || method == "POST";
    case Kind::kSteps:
    case Kind::kStep:
      return method == "GET";
    case Kind::kNone:
      return false;
  }
  return false;
}

inline bool IsAssistantsV2Target(std::string_view target) {
  return IsAssistantTarget(target) ||
         ParseAssistantRunRoute(target).kind != AssistantRunRouteKind::kNone ||
         ParseAssistantThreadRoute(target).kind !=
             AssistantThreadRouteKind::kNone;
}

inline bool AssistantMethodAllowed(std::string_view method,
                                   std::string_view target) {
  if (AssistantRunMethodAllowed(method, target)) return true;
  using Kind = AssistantThreadRouteKind;
  const auto kind = ParseAssistantThreadRoute(target).kind;
  if (kind != Kind::kNone)
    return method == "POST" || (method == "GET" && kind != Kind::kCollection) ||
           (method == "DELETE" &&
            (kind == Kind::kThread || kind == Kind::kMessage));
  return IsAssistantTarget(target) &&
         (method == "GET" || method == "POST" ||
          (method == "DELETE" && target.starts_with("/v1/assistants/")));
}

inline bool IsAssistantObservation(std::string_view method,
                                   std::string_view target) {
  return (method != "POST" && AssistantMethodAllowed(method, target)) ||
         (method == "POST" && ParseAssistantRunRoute(target).kind ==
                                  AssistantRunRouteKind::kCancel);
}

// Self-hosted ChatKit clients configure this POST URL for session-bound
// messages and history. Project administration uses the separate REST routes.
inline bool IsChatKitClient(std::string_view method, std::string_view path) {
  return (method == "POST" && path == "/v1/chatkit") ||
         IsChatKitUpload(method, path) ||
         !ParseChatKitPreview(method, path).file.empty();
}

enum class ChatKitRouteKind {
  kNone, kSessions, kCancel, kSessionStatus, kThreads, kThread, kItems
};
struct ChatKitRoute {
  ChatKitRouteKind kind = ChatKitRouteKind::kNone;
  std::string_view id{};
};

inline ChatKitRoute ParseChatKitRoute(std::string_view target) {
  using Kind = ChatKitRouteKind;
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  if (path == "/v1/chatkit/sessions") return {Kind::kSessions};
  if (path == "/v1/chatkit/threads") return {Kind::kThreads};
  constexpr std::string_view sessions = "/v1/chatkit/sessions/";
  constexpr std::string_view threads = "/v1/chatkit/threads/";
  if (path.starts_with(sessions)) {
    path.remove_prefix(sessions.size());
    const bool status = path.ends_with("/status");
    if (!status && !path.ends_with("/cancel")) return {};
    path.remove_suffix(std::string_view("/status").size());
    if (path.starts_with("cksess_") && path.size() > 7 && ValidApplicationId(path))
      return {status ? Kind::kSessionStatus : Kind::kCancel, path};
  } else if (path.starts_with(threads)) {
    path.remove_prefix(threads.size());
    const bool items = path.ends_with("/items");
    if (items) path.remove_suffix(6);
    if (path.starts_with("cthr_") && path.size() > 5 && ValidApplicationId(path))
      return {items ? Kind::kItems : Kind::kThread, path};
  }
  return {};
}
inline std::string_view ChatKitAllow(ChatKitRouteKind kind) {
  using Kind = ChatKitRouteKind;
  switch (kind) {
    case Kind::kSessions:
    case Kind::kCancel: return "POST";
    case Kind::kSessionStatus:
    case Kind::kThreads:
    case Kind::kItems: return "GET";
    case Kind::kThread: return "GET, DELETE";
    case Kind::kNone: return {};
  }
  return {};
}
inline bool IsChatKitTarget(std::string_view path) {
  return ParseChatKitRoute(path).kind != ChatKitRouteKind::kNone;
}
inline bool ChatKitMethodAllowed(std::string_view method, std::string_view path) {
  const auto kind = ParseChatKitRoute(path).kind;
  if (kind == ChatKitRouteKind::kThread) return method == "GET" || method == "DELETE";
  return kind != ChatKitRouteKind::kNone && method == ChatKitAllow(kind);
}

inline bool IsChatKitObservation(std::string_view method, std::string_view target) {
  return (method == "GET" || method == "DELETE") && ChatKitMethodAllowed(method, target);
}

struct SafetyRoute {
  std::string_view id{};
  bool alert = false;
};

inline SafetyRoute ParseSafetyRoute(std::string_view target) {
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view alerts = "/v1/safety/alerts/";
  constexpr std::string_view cases = "/v1/safety/cases/";
  const bool alert = path.starts_with(alerts);
  if (!alert && !path.starts_with(cases)) return {};
  const auto id = path.substr(alert ? alerts.size() : cases.size());
  if (id.empty() || id.find_first_of("/#") != id.npos) return {};
  return {id, alert};
}

inline bool IsSafetyTarget(std::string_view target) {
  return !ParseSafetyRoute(target).id.empty();
}
inline bool IsSafetyRead(std::string_view method, std::string_view target) {
  return method == "GET" && IsSafetyTarget(target);
}

enum class WebhookRouteKind { kNone, kCatalog, kCollection, kEndpoint, kRotate, kTest };
struct WebhookRoute {
  WebhookRouteKind kind = WebhookRouteKind::kNone;
  std::string_view id{};
};
inline WebhookRoute ParseWebhookRoute(std::string_view target) {
  auto path = target.substr(0, target.find('?'));
  using Kind = WebhookRouteKind;
  if (path == "/v1/webhook_event_types") return {Kind::kCatalog};
  constexpr std::string_view root = "/v1/webhook_endpoints";
  if (path == root) return {Kind::kCollection};
  if (!path.starts_with(root)) return {};
  path.remove_prefix(root.size());
  if (!path.starts_with('/')) return {};
  path.remove_prefix(1);
  const auto slash = path.find('/');
  const auto id = path.substr(0, slash);
  if (!id.starts_with("whe_") || id.size() == 4 || !ValidApplicationId(id))
    return {};
  if (slash == path.npos) return {Kind::kEndpoint, id};
  if (path.substr(slash) == "/rotate_secret") return {Kind::kRotate, id};
  if (path.substr(slash) == "/test") return {Kind::kTest, id};
  return {};
}
inline bool IsWebhookTarget(std::string_view target) {
  return ParseWebhookRoute(target).kind != WebhookRouteKind::kNone;
}
inline std::string_view WebhookAllow(WebhookRouteKind kind) {
  using Kind = WebhookRouteKind;
  switch (kind) {
    case Kind::kCatalog: return "GET";
    case Kind::kCollection: return "GET, POST";
    case Kind::kEndpoint: return "GET, POST, DELETE";
    case Kind::kRotate:
    case Kind::kTest: return "POST";
    case Kind::kNone: return {};
  }
  return {};
}
inline bool WebhookMethodAllowed(std::string_view method,
                                 std::string_view target) {
  using Kind = WebhookRouteKind;
  const auto k = ParseWebhookRoute(target).kind;
  if (method == "GET")
    return k == Kind::kCatalog || k == Kind::kCollection || k == Kind::kEndpoint;
  if (method == "POST") return k != Kind::kNone && k != Kind::kCatalog;
  return method == "DELETE" && k == Kind::kEndpoint;
}

enum class AutomationRouteKind {
  kNone, kCollection, kResource, kPause, kResume, kInvocations, kInvocation
};
struct AutomationRoute {
  AutomationRouteKind kind = AutomationRouteKind::kNone;
  std::string_view automation{};
  std::string_view invocation{};
};

inline AutomationRoute ParseAutomationRoute(std::string_view target) {
  using Kind = AutomationRouteKind;
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/agents/automations";
  if (path == root) return {Kind::kCollection};
  if (!path.starts_with(root) || path.size() <= root.size() ||
      path[root.size()] != '/')
    return {};
  path.remove_prefix(root.size() + 1);
  const auto slash = path.find('/');
  const auto id = path.substr(0, slash);
  if (!id.starts_with("automation_") || id.size() <= std::string_view("automation_").size() ||
      !ValidApplicationId(id))
    return {};
  if (slash == path.npos) return {Kind::kResource, id};
  path.remove_prefix(slash + 1);
  if (path == "pause") return {Kind::kPause, id};
  if (path == "resume") return {Kind::kResume, id};
  if (path == "invocations") return {Kind::kInvocations, id};
  constexpr std::string_view invocations = "invocations/";
  if (!path.starts_with(invocations)) return {};
  path.remove_prefix(invocations.size());
  return path.starts_with("invocation_") && path.size() > std::string_view("invocation_").size() &&
                 ValidApplicationId(path)
             ? AutomationRoute{Kind::kInvocation, id, path}
             : AutomationRoute{};
}

inline bool IsAutomationAction(std::string_view target) {
  const auto kind = ParseAutomationRoute(target).kind;
  return kind == AutomationRouteKind::kPause ||
         kind == AutomationRouteKind::kResume ||
         kind == AutomationRouteKind::kInvocations;
}

inline bool AutomationMethodAllowed(std::string_view method,
                                    AutomationRouteKind kind) {
  using Kind = AutomationRouteKind;
  switch (kind) {
    case Kind::kCollection:
    case Kind::kInvocations:
      return method == "POST" || method == "GET";
    case Kind::kResource:
      return method == "GET" || method == "POST" || method == "DELETE";
    case Kind::kPause:
    case Kind::kResume:
      return method == "POST";
    case Kind::kInvocation:
      return method == "GET";
    case Kind::kNone:
      return false;
  }
  return false;
}

inline bool IsAgentRegistrationTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  if (target.find('#') != target.npos) return false;
  if (path == "/v1/agents") return true;
  constexpr std::string_view prefix = "/v1/agents/";
  if (!path.starts_with(prefix)) return false;
  const auto id = path.substr(prefix.size());
  return id.starts_with("agent_") && id.size() > 6 && ValidApplicationId(id);
}

inline bool AgentRegistrationMethodAllowed(std::string_view method,
                                           std::string_view target) {
  if (!IsAgentRegistrationTarget(target)) return false;
  return method == "GET" || method == "POST" ||
         (method == "DELETE" && target.substr(0, target.find('?')) != "/v1/agents");
}

enum class AgentSessionRouteKind {
  kNone, kCollection, kSession, kTurns, kTurn, kItems, kTurnItems, kEvents,
  kTraces, kArtifacts, kArtifact, kArtifactContent, kSubagents, kSubagent,
  kSubagentItems, kSubagentTurns, kSubagentTurn, kSubagentTurnItems
};
struct AgentSessionRoute {
  AgentSessionRouteKind kind = AgentSessionRouteKind::kNone;
  std::string_view session, turn, artifact = {}, subagent = {};
};

inline AgentSessionRoute ParseAgentSessionRoute(std::string_view target) {
  using Kind = AgentSessionRouteKind;
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/agents/sessions";
  if (path == root) return {Kind::kCollection, {}, {}};
  if (!path.starts_with(root) || path.substr(root.size(), 1) != "/") return {};
  path.remove_prefix(root.size() + 1);
  const auto split = path.find('/');
  const auto id = path.substr(0, split);
  if (!id.starts_with("agent_session_") || id.size() <= 14 ||
      !ValidApplicationId(id)) return {};
  if (split == path.npos) return {Kind::kSession, id, {}};
  path.remove_prefix(split + 1);
  if (path == "events") return {Kind::kEvents, id, {}};
  if (path == "items") return {Kind::kItems, id, {}};
  if (path == "turns") return {Kind::kTurns, id, {}};
  if (path == "traces") return {Kind::kTraces, id, {}};
  if (path == "artifacts") return {Kind::kArtifacts, id, {}};
  if (path.starts_with("artifacts/")) {
    path.remove_prefix(10);
    const auto tail = path.find('/');
    const auto artifact = path.substr(0, tail);
    if (!artifact.starts_with("artifact_") || artifact.size() <= 9 ||
        !ValidApplicationId(artifact)) return {};
    if (tail == path.npos) return {Kind::kArtifact, id, {}, artifact};
    if (path.substr(tail) == "/content")
      return {Kind::kArtifactContent, id, {}, artifact};
    return {};
  }
  if (path == "subagents") return {Kind::kSubagents, id, {}};
  std::string_view subagent;
  if (path.starts_with("subagents/")) {
    path.remove_prefix(10);
    const auto tail = path.find('/');
    subagent = path.substr(0, tail);
    if (!subagent.starts_with("subagent_") || subagent.size() <= 9 ||
        !ValidApplicationId(subagent)) return {};
    if (tail == path.npos) return {Kind::kSubagent, id, {}, {}, subagent};
    path.remove_prefix(tail + 1);
    if (path == "items") return {Kind::kSubagentItems, id, {}, {}, subagent};
    if (path == "turns") return {Kind::kSubagentTurns, id, {}, {}, subagent};
  }
  if (!path.starts_with("turns/")) return {};
  path.remove_prefix(6);
  const auto tail = path.find('/');
  const auto turn = path.substr(0, tail);
  if (!turn.starts_with("turn_") || turn.size() <= 5 ||
      !ValidApplicationId(turn)) return {};
  if (tail == path.npos)
    return {subagent.empty() ? Kind::kTurn : Kind::kSubagentTurn, id, turn,
            {}, subagent};
  if (path.substr(tail) == "/items")
    return {subagent.empty() ? Kind::kTurnItems : Kind::kSubagentTurnItems,
            id, turn, {}, subagent};
  return {};
}

enum class VaultRouteKind { kNone, kCollection, kVault, kCredentials, kCredential };
struct VaultRoute {
  VaultRouteKind kind = VaultRouteKind::kNone;
  std::string_view vault;
  std::string_view credential;
};

inline VaultRoute ParseVaultRoute(std::string_view target) {
  constexpr std::string_view root = "/v1/vaults";
  auto path = target.substr(0, target.find('?'));
  if (target.find('#') != target.npos || !path.starts_with(root)) return {};
  path.remove_prefix(root.size());
  if (path.empty()) return {VaultRouteKind::kCollection, {}, {}};
  if (path.front() != '/') return {};
  path.remove_prefix(1);
  const auto vault = path.substr(0, path.find('/'));
  if (!vault.starts_with("vault_") || vault.size() <= 6 || !ValidApplicationId(vault))
    return {};
  path.remove_prefix(vault.size());
  if (path.empty()) return {VaultRouteKind::kVault, vault, {}};
  constexpr std::string_view collection = "/credentials";
  if (path == collection) return {VaultRouteKind::kCredentials, vault, {}};
  if (!path.starts_with("/credentials/")) return {};
  const auto id = path.substr(collection.size() + 1);
  if (!id.starts_with("cred_") || id.size() <= 5 || !ValidApplicationId(id)) return {};
  return {VaultRouteKind::kCredential, vault, id};
}

inline bool IsVaultTarget(std::string_view target) {
  return ParseVaultRoute(target).kind != VaultRouteKind::kNone;
}

inline constexpr std::string_view kEnvironmentTemplatesPath =
    "/v1/agents/environments/templates";

inline bool IsEnvironmentTemplateTarget(std::string_view target) {
  if (target.find('#') != target.npos) return false;
  const auto path = target.substr(0, target.find('?'));
  if (path == kEnvironmentTemplatesPath) return true;
  if (!path.starts_with("/v1/agents/environments/templates/")) return false;
  const auto id = path.substr(kEnvironmentTemplatesPath.size() + 1);
  return id.starts_with("environment_template_") && id.size() > 21 &&
         ValidApplicationId(id);
}

inline bool EnvironmentTemplateMethodAllowed(std::string_view method,
                                             std::string_view target) {
  return IsEnvironmentTemplateTarget(target) &&
         (method == "GET" || method == "POST" ||
          (method == "DELETE" &&
           target.substr(0, target.find('?')) != kEnvironmentTemplatesPath));
}

// Omission of an update body is equivalent to an empty object on these
// resources. Creation and action endpoints have their own body contracts.
inline bool IsOptionalResourceUpdate(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return (path != "/v1/agents" && IsAgentRegistrationTarget(target)) ||
         ParseAgentSessionRoute(target).kind == AgentSessionRouteKind::kSession ||
         (path != kEnvironmentTemplatesPath && IsEnvironmentTemplateTarget(target)) ||
         ParseWebhookRoute(target).kind == WebhookRouteKind::kEndpoint;
}

inline constexpr std::string_view kHostedEnvironmentsPath = "/v1/agents/environments";
enum class HostedRouteKind { kNone, kCollection, kResource, kFiles };
struct HostedRoute {
  HostedRouteKind kind = HostedRouteKind::kNone;
  std::string_view id;
};
inline HostedRoute ParseHostedRoute(std::string_view target) {
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  if (path == kHostedEnvironmentsPath) return {HostedRouteKind::kCollection, {}};
  if (!path.starts_with("/v1/agents/environments/")) return {};
  path.remove_prefix(kHostedEnvironmentsPath.size() + 1);
  const auto slash = path.find('/');
  const auto id = path.substr(0, slash);
  if (!id.starts_with("environment_") || id.size() <= 12 ||
      id.starts_with("environment_template_") || !ValidApplicationId(id))
    return {};
  if (slash == path.npos) return {HostedRouteKind::kResource, id};
  if (path.substr(slash) == "/files") return {HostedRouteKind::kFiles, id};
  return {};
}

inline bool IsManagedAgentTarget(std::string_view target) {
  return ParseAutomationRoute(target).kind != AutomationRouteKind::kNone ||
         ParseHostedRoute(target).kind != HostedRouteKind::kNone ||
         IsVaultTarget(target) || IsEnvironmentTemplateTarget(target) ||
         IsAgentRegistrationTarget(target) ||
         ParseAgentSessionRoute(target).kind != AgentSessionRouteKind::kNone;
}

inline bool ManagedAgentMethodAllowed(std::string_view method,
                                      std::string_view target) {
  using Kind = AgentSessionRouteKind;
  const auto automation = ParseAutomationRoute(target).kind;
  if (automation != AutomationRouteKind::kNone)
    return AutomationMethodAllowed(method, automation);
  const auto hosted = ParseHostedRoute(target).kind;
  if (hosted != HostedRouteKind::kNone)
    return method == "GET" || (method == "POST" && hosted != HostedRouteKind::kResource);
  if (IsEnvironmentTemplateTarget(target))
    return EnvironmentTemplateMethodAllowed(method, target);
  const auto vault = ParseVaultRoute(target).kind;
  if (vault != VaultRouteKind::kNone)
    return method == "GET" || method == "POST" ||
           (method == "DELETE" && (vault == VaultRouteKind::kVault ||
                                   vault == VaultRouteKind::kCredential));
  switch (ParseAgentSessionRoute(target).kind) {
    case Kind::kNone: return AgentRegistrationMethodAllowed(method, target);
    case Kind::kEvents: return method == "GET" || method == "POST";
    case Kind::kCollection: return method == "GET" || method == "POST";
    case Kind::kSession: return method == "GET" || method == "POST" || method == "DELETE";
    case Kind::kArtifact: return method == "GET" || method == "DELETE";
    default: return method == "GET";
  }
}

inline bool IsAgentEventStream(std::string_view method, std::string_view target) {
  return method == "GET" && ParseAgentSessionRoute(target).kind == AgentSessionRouteKind::kEvents;
}
inline bool IsAgentEventSubmission(std::string_view method, std::string_view target) {
  return method == "POST" && ParseAgentSessionRoute(target).kind == AgentSessionRouteKind::kEvents;
}

inline bool IsManagedAgentObservation(std::string_view method,
                                      std::string_view target) {
  return (method == "GET" || method == "DELETE") &&
         ParseAgentSessionRoute(target).kind != AgentSessionRouteKind::kArtifactContent &&
         !IsAgentEventStream(method, target) && ManagedAgentMethodAllowed(method, target);
}

enum class EvalRouteKind { kNone, kCollection, kEval, kRuns, kRun, kCancel,
                           kOutputs, kOutput, kReport };
struct EvalRoute {
  EvalRouteKind kind = EvalRouteKind::kNone;
  std::string_view eval{}, run{}, output{};
};
inline EvalRoute ParseEvalRoute(std::string_view target) {
  if (target.find('#') != target.npos) return {};
  auto path = target.substr(0, target.find('?'));
  using Kind = EvalRouteKind;
  if (path == "/v1/evals") return {Kind::kCollection};
  if (!path.starts_with("/v1/evals/")) return {};
  path.remove_prefix(10);
  const auto eval = path.substr(0, path.find('/'));
  if (!eval.starts_with("eval_") || eval.size() <= 5 || !ValidApplicationId(eval))
    return {};
  path.remove_prefix(eval.size());
  if (path.empty()) return {Kind::kEval, eval};
  if (path == "/runs") return {Kind::kRuns, eval};
  if (!path.starts_with("/runs/")) return {};
  path.remove_prefix(6);
  const auto run = path.substr(0, path.find('/'));
  if (!run.starts_with("evalrun_") || run.size() <= 8 || !ValidApplicationId(run))
    return {};
  path.remove_prefix(run.size());
  if (path.empty()) return {Kind::kRun, eval, run};
  if (path == "/cancel") return {Kind::kCancel, eval, run};
  if (path == "/report") return {Kind::kReport, eval, run};
  if (path == "/output_items") return {Kind::kOutputs, eval, run};
  if (!path.starts_with("/output_items/")) return {};
  path.remove_prefix(14);
  if (!path.starts_with("outputitem_") || path.size() <= 11 ||
      !ValidApplicationId(path)) return {};
  return {Kind::kOutput, eval, run, path};
}
// Older Python SDKs cancel with POST on the run itself.
inline EvalRoute EvalOperation(std::string_view method, std::string_view target) {
  auto route = ParseEvalRoute(target);
  if (method == "POST" && route.kind == EvalRouteKind::kRun)
    route.kind = EvalRouteKind::kCancel;
  return route;
}
inline bool IsEvalTarget(std::string_view target) {
  return ParseEvalRoute(target).kind != EvalRouteKind::kNone;
}
inline std::string_view EvalAllow(EvalRouteKind kind) {
  using Kind = EvalRouteKind;
  switch (kind) {
    case Kind::kCollection:
    case Kind::kRuns: return "GET, POST";
    case Kind::kEval:
    case Kind::kRun: return "GET, POST, DELETE";
    case Kind::kCancel: return "POST";
    case Kind::kOutputs:
    case Kind::kReport:
    case Kind::kOutput: return "GET";
    case Kind::kNone: return {};
  }
  return {};
}
inline bool EvalMethodAllowed(std::string_view method, std::string_view target) {
  const auto allow = EvalAllow(ParseEvalRoute(target).kind);
  return (method == "GET" || method == "POST" || method == "DELETE") &&
         allow.find(method) != allow.npos;
}
inline bool IsEvalObservation(std::string_view method, std::string_view target) {
  return (method == "GET" || method == "DELETE") &&
         EvalMethodAllowed(method, target);
}

inline bool IsPromptTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/prompts" || path.starts_with("/v1/prompts/");
}

inline bool PromptMethodAllowed(std::string_view method,
                                 std::string_view target) {
  if (target.find('#') != target.npos) return false;
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/prompts";
  if (path == root) return method == "GET" || method == "POST";
  if (!path.starts_with("/v1/prompts/")) return false;
  path.remove_prefix(root.size() + 1);
  const auto end = path.find('/');
  if (!ValidApplicationId(path.substr(0, end))) return false;
  if (end == path.npos)
    return method == "GET" || method == "POST" || method == "DELETE";
  path.remove_prefix(end);
  if (path == "/versions") return method == "POST";
  return path.starts_with("/versions/") &&
         ValidApplicationId(path.substr(10)) && method == "GET";
}

inline bool IsPromptObservation(std::string_view method,
                                 std::string_view target) {
  return (method == "GET" || method == "DELETE") &&
         PromptMethodAllowed(method, target);
}

inline bool IsStoredChatTarget(std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return path == "/v1/chat/completions" ||
         path.starts_with("/v1/chat/completions/");
}

inline bool StoredChatMethodAllowed(std::string_view method,
                                    std::string_view target) {
  if (target.find('#') != target.npos) return false;
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/chat/completions";
  if (path == root) return method == "GET" || method == "POST";
  if (!path.starts_with("/v1/chat/completions/")) return false;
  path.remove_prefix(root.size() + 1);
  const auto end = path.find('/');
  if (!ValidApplicationId(path.substr(0, end))) return false;
  if (end == path.npos)
    return method == "GET" || method == "POST" || method == "DELETE";
  return path.substr(end) == "/messages" && method == "GET";
}

inline bool IsStoredChatManagement(std::string_view method,
                                   std::string_view target) {
  return StoredChatMethodAllowed(method, target) &&
         !(method == "POST" &&
           target.substr(0, target.find('?')) == "/v1/chat/completions");
}

inline bool ResponsesMethodAllowed(std::string_view method,
                                   std::string_view target) {
  if (target.find('#') != target.npos) return false;
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/responses";
  if (path == root) return method == "POST";
  if (IsResponsesCompaction(path)) return method == "POST";
  if (IsResponsesTokenCount(path)) return method == "POST";
  if (!path.starts_with("/v1/responses/")) return false;
  path.remove_prefix(root.size() + 1);
  const auto end = path.find('/');
  if (!ValidApplicationId(path.substr(0, end))) return false;
  if (end == path.npos) return method == "GET" || method == "DELETE";
  if (path.substr(end) == "/cancel") return method == "POST";
  return path.substr(end) == "/input_items" && method == "GET";
}

inline bool IsResponseCancellation(std::string_view method,
                                   std::string_view target) {
  const auto path = target.substr(0, target.find('?'));
  return method == "POST" && path.ends_with("/cancel") &&
         ResponsesMethodAllowed(method, target);
}

inline bool IsCancellationRequest(std::string_view method,
                                  std::string_view target) {
  return (method == "POST" && EvalOperation(method, target).kind ==
                                  EvalRouteKind::kCancel) ||
         (method == "POST" && ParseAssistantRunRoute(target).kind ==
                                  AssistantRunRouteKind::kCancel) ||
         (method == "POST" && target == "/v1/requests/cancel") ||
         (method == "POST" && ParseChatKitRoute(target).kind == ChatKitRouteKind::kCancel) ||
         IsResponseCancellation(method, target) ||
         IsBatchCancellation(method, target) ||
         IsVectorStoreCancellation(method, target) ||
         IsUploadCancellation(method, target);
}

inline bool IsResponsesObservation(std::string_view method,
                                   std::string_view target) {
  return (method == "GET" || method == "DELETE") &&
         ResponsesMethodAllowed(method, target);
}

// The media handlers run before application dispatch. Include SIP controls
// which may send a second command to a peer, but never WebSocket upgrades.
inline bool IsUnreceiptedMediaWrite(std::string_view method,
                                    std::string_view target) {
  if (method == "DELETE")
    return VoiceMethodAllowed(method, target) ||
           RealtimeTraceMethodAllowed(method, target);
  return method == "POST" &&
         (VoiceMethodAllowed(method, target) ||
          IsRealtimeCredentialTarget(target) ||
          IsLiveMediaCreate(method, target) || IsSipReject(method, target) ||
          IsSipHangup(method, target) || IsSipRefer(method, target));
}

// These operations can start new work, issue a secret or mutate a newer
// revision. There is no HTTP receipt to associate a retry with the original
// write. Keep this decision identical in the parser, ingress and dispatcher.
// Session events and hosted environments have their own receipt semantics.
inline bool IsUnreceiptedApplicationWrite(std::string_view method,
                                          std::string_view target) {
  if (method != "POST" && method != "DELETE") return false;
  if (IsAssistantsV2Target(target))
    return AssistantMethodAllowed(method, target) &&
           ParseAssistantRunRoute(target).kind != AssistantRunRouteKind::kCancel;
  if (method == "DELETE" && (ResponsesMethodAllowed(method, target) ||
                             EvalMethodAllowed(method, target)))
    return true;
  if (method == "POST" && VideoCharacterMethodAllowed(method, target))
    return true;
  if (ChatKitMethodAllowed(method, target))
    return ParseChatKitRoute(target).kind != ChatKitRouteKind::kCancel;
  if (WebhookMethodAllowed(method, target) || PromptMethodAllowed(method, target))
    return true;
  if (IsAgentRegistrationTarget(target) || IsVaultTarget(target) ||
      IsEnvironmentTemplateTarget(target) ||
      ParseAutomationRoute(target).kind != AutomationRouteKind::kNone)
    return ManagedAgentMethodAllowed(method, target);
  return false;
}

// Shared ingress/backend route recognition. Query semantics remain the native
// endpoint's responsibility; no normalization changes the forwarded target.
inline bool ConversationMethodAllowed(std::string_view method,
                                      std::string_view target) {
  if (target.find('#') != target.npos) return false;
  auto path = target.substr(0, target.find('?'));
  constexpr std::string_view root = "/v1/conversations";
  if (path == root) return method == "POST";
  if (!path.starts_with("/v1/conversations/")) return false;
  path.remove_prefix(root.size() + 1);
  const auto end = path.find('/');
  if (!ValidApplicationId(path.substr(0, end))) return false;
  if (end == path.npos)
    return method == "GET" || method == "POST" || method == "DELETE";
  path.remove_prefix(end);
  if (path == "/items") return method == "GET" || method == "POST";
  if (path.starts_with("/items/") && ValidApplicationId(path.substr(7)))
    return method == "GET" || method == "DELETE";
  return false;
}

// Application requests served on the bounded observation partition. Keep the
// public gateway, HTTP listener and tenant admission on the same route policy.
inline bool IsApplicationObservation(std::string_view method,
                                     std::string_view path) {
  return RealtimeTraceMethodAllowed(method, path) ||
         IsMcpTunnelMetadata(method, path) || IsVoiceMetadata(method, path) ||
         IsAssistantObservation(method, path) ||
         IsResponsesObservation(method, path) ||
         IsVectorStoreObservation(method, path) ||
         (method == "GET" && !VideoCharacterId(path).empty()) ||
         IsEvalObservation(method, path) || IsSafetyRead(method, path) ||
         IsChatKitObservation(method, path) ||
         ((method == "GET" || method == "DELETE") &&
          WebhookMethodAllowed(method, path)) ||
         IsBatchObservation(method, path) || IsFileMetadata(method, path) ||
         IsSkillObservation(method, path) ||
         IsContainerObservation(method, path) ||
         IsManagedAgentObservation(method, path) ||
         IsPromptObservation(method, path) ||
         IsStoredChatManagement(method, path);
}

}  // namespace q4t::server
