#include "q4t/test.h"
#include "q4t/server/object_store.h"
#include "q4t/server/tool_result_schema.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  if (int code = MaybeRunToolResultWorker(argc, argv); code >= 0) return code;
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  return q4t::test::RunAllTests();
}
