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
    "file_source_google_export_plans_preserve_identity_and_resource_key",
    "file_source_explicit_exports_and_unrelated_urls_stay_intact",
    "file_source_google_url_rejects_credentials_and_ambiguous_keys",
    "file_source_inline_identity_and_chat_restriction",
    "file_source_binary_signatures_override_google_shortcut_metadata",
    "file_source_google_shortcut_requires_matching_type_and_fetch_policy",
    "file_source_shortcut_byte_budget_and_control_cancel_before_fetch",
  });
}
