#include "tests/server_schema_token_guard_test.cpp"

int main(int argc, char** argv) {
  const int status = q4t::server::MaybeRunGrammarWorker(argc, argv);
  if (status >= 0) return status;
  return q4t::test::RunTests({
      "schema_worker_dependency_and_resource_errors_recover_per_request"});
}
