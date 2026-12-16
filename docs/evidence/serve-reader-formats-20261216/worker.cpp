#include "tests/server_schema_token_guard_test.cpp"

int main(int argc, char** argv) {
  const int status = q4t::server::MaybeRunGrammarWorker(argc, argv);
  if (status >= 0) return status;
  return q4t::test::RunTests({
      "schema_guard_dependency_error_is_not_an_invalid_candidate",
      "schema_worker_idna_and_exact_number_constraints_use_same_path",
      "schema_worker_dependency_and_resource_errors_recover_per_request"});
}
