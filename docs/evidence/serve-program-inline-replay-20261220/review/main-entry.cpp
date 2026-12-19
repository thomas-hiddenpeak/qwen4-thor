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
      "responses_program_api_history_budgets_use_consistent_forms",
      "responses_program_api_new_file_after_inline_replay",
  });
}
