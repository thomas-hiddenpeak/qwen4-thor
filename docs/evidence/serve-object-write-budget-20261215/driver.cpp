int GrammarProcessFixture(int argc, char** argv);
#include "q4t/server/object_store.h"
#define main BatchTestMain
#include "test_main.cpp"
#undef main
int main(int argc, char** argv) {
  const int fixture = GrammarProcessFixture(argc, argv);
  if (fixture >= 0) return fixture;
  int worker = q4t::server::MaybeRunObjectWorker(argc, argv);
  if (worker >= 0) return worker;
  return BatchTestMain(argc, argv);
}
