#include <string_view>

#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#include "q4t/server/object_store.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/tool_result_schema.h"
#include "q4t/test.h"

int ResponsesApiFixture(int argc, char** argv);

int main(int argc, char** argv) {
  using namespace q4t::server;
  for (const auto start : {MaybeRunObjectWorker, MaybeRunProgramWorker,
                           MaybeRunToolResultWorker, MaybeRunFileDocumentWorker,
                           MaybeRunFilePdfWorker, ResponsesApiFixture}) {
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
