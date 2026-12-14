// Only the ordinary test runner and the real object worker are required.
#include "q4t/server/object_store.h"
#define main BatchTestMain
#include "test_main.cpp"
#undef main
int main(int argc, char** argv) {
  int worker = q4t::server::MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  return BatchTestMain(argc, argv);
}
