#include "q4t/test.h"
#include "q4t/server/program_worker.h"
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
  if (int code = MaybeRunProgramWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFileDocumentWorker(argc, argv); code >= 0)
    return code;
  if (int code = MaybeRunFileWebpWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFileVideoWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunFilePdfWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunToolResultWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  return q4t::test::RunTests({
      "responses_program_api_batch_sheet_prompt_origin",
      "responses_program_api_batch_file_after_proof",
      "responses_program_api_batch_remote_after_proof",
      "responses_program_api_batch_program_sheet_recovery",
      "responses_program_api_background_sheet_transfer",
      "responses_program_api_background_sheet_admission",
      "responses_program_api_sheet_checkpoint_continuation",
      "responses_program_api_sheet_stateless_continuation",
      "responses_program_api_history_budgets_use_consistent_forms",
      "responses_program_api_new_file_after_inline_replay",
      "responses_program_api_stateless_video_result_binds_child",
      "responses_program_api_video_child_result_reaches_program_once",
      "responses_program_api_video_result_binds_the_next_child",
      "responses_program_api_media_is_prepared_reviewed_and_replayable",
      "responses_program_api_resume_errors_address_submitted_results",
      "responses_program_api_stored_resume_sse_and_final_answer",
      "responses_program_api_stateless_and_changed_schema_keep_original_authority",
      "responses_program_api_frozen_queue_preserves_program_result_contract",
      "responses_program_api_conversation_restart_and_compaction_keep_authority",
      "responses_program_api_inline_document_and_video_are_frozen",
      "responses_program_api_count_authenticates_without_running_program",
  });
}
