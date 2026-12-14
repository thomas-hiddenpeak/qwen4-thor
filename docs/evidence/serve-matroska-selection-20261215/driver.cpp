#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_video.h"
#include "q4t/server/object_store.h"
extern int VideoWorkerFixture(int, char**);
#define main VideoTestMain
#include "test_main.cpp"
#undef main
int main(int argc, char** argv) {
  int worker = q4t::server::MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  worker = q4t::server::MaybeRunFileDocumentWorker(argc, argv);
  if (worker >= 0) return worker;
  worker = VideoWorkerFixture(argc, argv);
  if (worker >= 0) return worker;
  worker = q4t::server::MaybeRunFileVideoWorker(argc, argv);
  return worker >= 0 ? worker : VideoTestMain(argc, argv);
}
