// Entry for the real Files, Batch and Evals CPU transport fixture.
#include "q4t/server/object_store.h"

int FilesApiFixture(int argc, char** argv);

int main(int argc, char** argv) {
  const int worker = q4t::server::MaybeRunObjectWorker(argc, argv);
  return worker >= 0 ? worker : FilesApiFixture(argc, argv);
}
