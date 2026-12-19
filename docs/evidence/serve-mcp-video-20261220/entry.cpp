#include "q4t/test.h"
#include "q4t/server/object_store.h"
#include "q4t/io/base64.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#include "q4t/server/file_video.h"
#include "q4t/server/file_webp.h"
#include "q4t/server/files.h"
#include "q4t/server/tool_result_schema.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  if (int code = MaybeRunFileDocumentWorker(argc, argv); code >= 0)
    return code;
  if (int code = MaybeRunFileWebpWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFileVideoWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFilePdfWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunToolResultWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  return q4t::test::RunTests({
      "responses_mcp_video_history_accepts_only_prepared_frames",
      "responses_mcp_state_catalog_rejects_forgery_scope_and_model",
      "responses_mcp_history_catalog_restores_metadata_without_weakening_schema",
      "responses_mcp_video_model_review_and_restart_use_same_temporal_sample",
      "responses_mcp_video_work_budget_is_zero_after_cross_call_exhaustion",
      "responses_discovery_continuations_keep_video_input_locations",
  });
}
