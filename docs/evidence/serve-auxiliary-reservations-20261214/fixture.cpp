#include "q4t/server/object_store.h"
#define main ContractMain
#include "../../tests/test_main.cpp"
#undef main
int main(int argc, char** argv) {
  const int worker = q4t::server::MaybeRunObjectWorker(argc, argv);
  return worker < 0 ? ContractMain(argc, argv) : worker;
}
