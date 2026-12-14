#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#define main ContractMain
#include "../../tests/test_main.cpp"
#undef main
int GrammarProcessFixture(int, char**);
int PdfSandboxFixture(int, char**);
int main(int argc, char** argv) {
  for (auto run : {q4t::server::MaybeRunFileDocumentWorker,
                   q4t::server::MaybeRunFilePdfWorker,
                   GrammarProcessFixture, PdfSandboxFixture}) {
    int code = run(argc, argv);
    if (code >= 0) return code;
  }
  return ContractMain(argc, argv);
}
