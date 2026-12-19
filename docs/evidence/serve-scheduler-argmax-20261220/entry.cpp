#include <string_view>
#include "q4t/test.h"

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  const auto mode = std::string_view(argv[1]);
  if (mode == "bounds")
    return q4t::test::RunTests({"model_head_argmax_workspace_bounds"});
  if (mode == "device")
    return q4t::test::RunTests({"model_head_argmax_borrowed_workspace"});
  return 2;
}
