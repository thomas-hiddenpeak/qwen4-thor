#include "q4t/server/object_store.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/tool_result_schema.h"
extern "C" int __real_main(int, char**);
extern "C" int __wrap_main(int argc, char** argv) {
  int code = q4t::server::MaybeRunProgramWorker(argc, argv);
  if (code >= 0) return code;
  code = q4t::server::MaybeRunToolResultWorker(argc, argv);
  if (code >= 0) return code;
  code = q4t::server::MaybeRunObjectWorker(argc, argv);
  return code >= 0 ? code : __real_main(argc, argv);
}
