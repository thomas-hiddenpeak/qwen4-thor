#include "q4t/server/responses_item_shape.h"

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <set>

#include "q4t/server/responses_item_types_data.h"
#include "q4t/trace/sha256.h"
#include "q4t/test.h"

Q4T_TEST(responses_item_shape_matches_actual_sdk_type_oracle) {
  namespace fs = std::filesystem;
  using namespace q4t::server;
  const char* override = std::getenv("Q4T_ITEM_SHAPE_VECTORS");
  const auto path = override ? fs::path(override)
                             : fs::path(__FILE__).parent_path() /
                                   "fixtures/responses_items/sdk_vectors.json";
  std::ifstream input(path);
  Q4T_CHECK(input.good());
  const std::string text{std::istreambuf_iterator<char>(input), {}};
  q4t::io::Json document;
  Q4T_CHECK(q4t::io::ParseJson(text, &document));
  Q4T_CHECK(document.GetString("profile") == "q4t-sdk-item-shape-oracle-v1");
  Q4T_CHECK(document.GetString("validation_mode") ==
            "concrete-sdk-union-members");
  const auto* http = document.Find("http_source");
  Q4T_CHECK(http && http->IsObject() &&
            http->GetString("component") == "WebSearchToolCall");
  Q4T_CHECK(http->GetString("sha256") ==
            "718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057");
  const auto& data = item_types::kData;
  const auto hash = q4t::trace::HexDigest(q4t::trace::Sha256(
      {reinterpret_cast<const uint8_t*>(data.data()), data.size()}));
  Q4T_CHECK(document.GetString("graph_sha256") == hash);
  const auto* vectors = document.GetArray("vectors");
  Q4T_CHECK(vectors && vectors->array.size() >= 600);
  size_t passed = 0, differences = 0, http_only = 0;
  std::set<std::string> http_shapes;
  std::set<std::string> observed_shapes;
  std::ofstream report;
  if (const auto* root = std::getenv("Q4T_TEST_OUTPUT_DIR"))
    report.open(fs::path(root) / "item-shape-differential.log");
  for (const auto& vector : vectors->array) {
    const auto shape = vector.GetString("shape");
    const bool shell = shape == "shell_auto" || shape == "shell_reference";
    Q4T_CHECK(shell || shape == "input_item" || shape == "output_item" ||
              shape == "conversation_item");
    observed_shapes.insert(shape);
    ChatPlanError error;
    const auto* value = vector.Find("input");
    Q4T_CHECK(value != nullptr);
    const bool sdk_expected = vector.GetBool("accepted");
    bool expected = sdk_expected;
    if (const auto* wire = vector.Find("http_accepted")) {
      Q4T_CHECK(wire->IsBool() && !sdk_expected && !value->Has("action") &&
                value->GetString("type") == "web_search_call");
      expected = wire->boolean;
      if (expected) {
        ++http_only;
        http_shapes.insert(shape);
      }
    }
    const auto status = [&] {
      if (shell) {
        return ValidateHostedShellEnvironment(*value, &error, "environment");
      }
      const auto kind = shape == "input_item"    ? ResponsesItemShape::kInput
                        : shape == "output_item" ? ResponsesItemShape::kOutput
                                                 : ResponsesItemShape::kConversation;
      return ValidateResponsesItemShape(*value, kind, &error);
    }();
    const bool equal = status.ok() == expected;
    if (equal)
      ++passed;
    else {
      ++differences;
      std::fprintf(stderr,
                   "Item shape mismatch: %s expected=%d native=%d %s %s\n",
                   vector.GetString("name").c_str(), expected,
                   status.ok(), error.param.c_str(), status.message().c_str());
    }
    if (report)
      report << vector.GetString("name") << ' ' << equal << ' '
             << expected << ' ' << status.ok() << ' '
             << error.code << ' ' << error.param << '\n';
  }
  std::printf("Item vectors: %zu matched, %zu differed, %zu HTTP-only\n",
              passed, differences, http_only);
  const std::set<std::string> expected_shapes = {
      "input_item", "output_item", "conversation_item"};
  Q4T_CHECK(http_only == 3 && http_shapes == expected_shapes);
  auto all_shapes = expected_shapes;
  all_shapes.insert("shell_auto");
  all_shapes.insert("shell_reference");
  Q4T_CHECK(observed_shapes == all_shapes);
  Q4T_CHECK(differences == 0);
  return true;
}
