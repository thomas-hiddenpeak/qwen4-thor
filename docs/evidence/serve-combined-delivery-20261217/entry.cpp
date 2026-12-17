#include "q4t/server/file_video.h"
#include "q4t/server/file_webp.h"
#include "q4t/server/shell_network.h"
#include <string_view>

#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#include "q4t/server/object_store.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/tool_result_schema.h"
#include "q4t/test.h"


#include "q4t/server/structured_decoder.h"
#include "q4t/server/mcp_transport.h"
int FilesApiFixture(int, char**);
int ResponsesApiFixture(int, char**);
int ResponsesJobsFixture(int, char**);

int main(int argc, char** argv) {
  using namespace q4t::server;
  for (const auto start : {MaybeRunGrammarWorker, MaybeRunMcpWorker, FilesApiFixture, ResponsesApiFixture, ResponsesJobsFixture, MaybeRunObjectWorker, MaybeRunProgramWorker,
                           MaybeRunToolResultWorker, MaybeRunFileDocumentWorker,
                           MaybeRunFilePdfWorker, MaybeRunFileVideoWorker, MaybeRunFileWebpWorker, MaybeRunShellResourceWorker}) {
    const int status = start(argc, argv);
    if (status >= 0) return status;
  }
  if (argc == 1) return q4t::test::RunAllTests();
  if (std::string_view(argv[1]) == "--list") {
    for (const auto& test : q4t::test::Registry())
      std::puts(test.name.c_str());
    return 0;
  }
  return q4t::test::RunTests(std::vector<std::string>(argv + 1, argv + argc));
}
