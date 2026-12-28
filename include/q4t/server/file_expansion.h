// One request-owned file preparation path for generation, counting and replay.
#pragma once

#include <set>

#include "q4t/server/chat_plan.h"
#include "q4t/server/file_snapshot.h"
#include "q4t/server/file_image.h"

namespace q4t::server {
struct FileExpansionOptions {
  FileFetchOptions fetch;
  FileExtractOptions extraction;
  InputSnapshotLimits storage;
  FileImageLimits image;
  uint64_t max_source_bytes = kFileInputBytes;
  size_t max_files = 32;
  uint64_t max_rendered_bytes = 128ULL << 20;
  // Logical retained payload plus conservative structure charges, not RSS.
  uint64_t max_retained_bytes = 256ULL << 20;
  int hold_seconds = 1800;
  int summary_output_tokens = 2048;
  int total_summary_output_tokens = 8192;
};
struct FileExpansionUsage {
  uint64_t source_bytes = 0, text_bytes = 0, image_bytes = 0, pixels = 0;
  uint64_t augmentation_bytes = 0;
  uint64_t video_scanned_frames = 0, video_decoded_pixels = 0;
  uint64_t video_metadata_bytes = 0;
  // Only work performed by this preparation; replayed summaries cost no new
  // model tokens. The execution owner also accounts incomplete/failed steps.
  uint64_t model_input_tokens = 0, model_output_tokens = 0, model_steps = 0;
  size_t files = 0, images = 0, pages = 0, sheets = 0, cells = 0, embedded = 0;
  size_t videos = 0, video_frames = 0;
};
struct FileSheetStep {
  size_t file_index = 0, sheet_index = 0;
  io::Json request;
  ChatRequestPlan chat;
  std::string prompt_sha256;
};
// One submitted file can produce text, page images and video frames. The
// half-open range [first, first + count) is in the expanded item's parts.
struct RenderedFilePart {
  size_t item, first, count;
};
// Scans only typed content/output/results trees; no I/O or arbitrary metadata.
bool HasFileInputs(const io::Json& items);

// Items need stable private IDs (ResponsesState supplies these; Chat adapters
// use private IDs and remove them before normal planning). Input items remain
// unchanged. Only content/output/results trees are expanded, never metadata
// or arbitrary tool JSON. Whole-envelope validation precedes this component.
class FileExpansion {
 public:
  FileExpansion(ObjectStore* objects, FileExpansionOptions options);
  ~FileExpansion();
  FileExpansion(const FileExpansion&) = delete;
  FileExpansion& operator=(const FileExpansion&) = delete;
  // Before admitting new sources, reconstruct one inline result which a
  // subsequent program call observed. Prepare must consume the same items
  // under this scope, sharing the acquired bytes and the request budget.
  ObjectReply StageProgramResult(const io::Json& item,
                                 const BinaryAccess& access, io::Json* value);
  ObjectReply Prepare(const io::Json& items, FileInputProfile profile,
                      const io::Json& bindings, const BinaryAccess& access,
                      bool require_frozen = false, GrammarControl control = {},
                      std::string_view items_param = {},
                      FileSourceAccess policy = FileSourceAccess::kNormal);
  // Queued work can persist raw extraction before it owns a model slot.
  // After actual augmentation, Persist publishes new immutable versions;
  // caller must checkpoint Bindings() before releasing preparation holds.
  ObjectReply Persist(const BinaryAccess& access);
  ObjectReply Release(const BinaryAccess& access);
  bool PendingSheets() const;
  uint64_t PendingOutputBudget() const;
  // Resume the same queued request, not a new previous_response_id branch.
  ObjectReply RestoreSheetUsage(uint64_t input, uint64_t output,
                                uint64_t steps);
  size_t RetainedBytes() const;
  // If the enclosing record may have committed, let absolute holds expire.
  // Never turn an unknown publication into speculative dependency deletion.
  void RetainUncertainHolds() noexcept { retain_holds_ = true; }
  ObjectReply NextSheet(const ChatPlanConfig& config, FileSheetStep* step);
  // Accept only a completed real model step, with actual token accounting.
  ObjectReply CompleteSheet(const FileSheetStep& step, std::string_view output,
                            std::string_view finish_reason,
                            uint64_t input_tokens, uint64_t output_tokens);
  ObjectReply Render(const io::Json& original, io::Json* expanded,
                     std::vector<RenderedFilePart>* file_parts = nullptr) const;
  const io::Json& Bindings() const { return bindings_; }
  const FileExpansionUsage& Usage() const { return usage_; }
  bool CommitUnknown() const { return commit_unknown_; }

 private:
  friend class ResponsesExecution;
  // A queued source is a reference to raw bytes, never proof of a program
  // result. Only the final pass after program verification can consume it.
  ObjectReply FreezeBatchSources(const io::Json& items,
                                 const io::Json& bindings,
                                 const BinaryAccess& access, io::Json* inputs);
  ObjectReply RestoreBatchSources(const io::Json& inputs,
                                  const io::Json& items);
  struct Entry {
    std::string item_id, path, identity;
    io::Json cache_breakpoint;
    FileInputSnapshot snapshot;
    std::optional<FileImageInput> image;
    InputSnapshotRef reference;
    bool dirty = true;
  };
  ObjectStore* objects_;
  FileExpansionOptions options_;
  FileInputProfile profile_ = FileInputProfile::kResponses;
  std::string scope_;
  io::Json bindings_;
  io::Json batch_sources_;
  std::string batch_row_sha256_;
  // Only the original program's submitted tool results can resolve a new
  // remote source, and only in the final pass after history verification.
  std::set<std::string> batch_fetch_parts_;
  std::vector<Entry> entries_;
  std::vector<InputSnapshotHold> holds_;
  FileExpansionUsage usage_;
  ObjectReply unknown_result_;
  std::string issued_step_sha256_;
  size_t issued_file_ = 0, issued_sheet_ = 0;
  bool prepared_ = false, commit_unknown_ = false, retain_holds_ = false;
};
}  // namespace q4t::server
