#include "q4t/server/file_document_worker.h"
#include "q4t/server/object_store.h"
#include "q4t/test.h"

int main(int argc, char** argv) {
  if (int code = q4t::server::MaybeRunObjectWorker(argc, argv); code >= 0)
    return code;
  if (int code = q4t::server::MaybeRunFileDocumentWorker(argc, argv); code >= 0)
    return code;
  return q4t::test::RunAllTests();
}
