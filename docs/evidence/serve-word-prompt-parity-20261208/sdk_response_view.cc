// Project a saved Response through the compiled HTTP view for a given SDK.
#include <iostream>
#include <iterator>
#include <string>

#include "q4t/io/json.h"
#include "q4t/server/http_request.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "q4t/server/responses_output.h"

int main(int argc, char** argv) {
  using namespace q4t::server;
  if (argc != 3) return 2;
  const std::string language = argv[1];
  if (language != "python" && language != "js") return 2;
  const auto client = language == "python" ? ResponsesSdkLanguage::kPython
                                           : ResponsesSdkLanguage::kJavaScript;
  const auto profile = ClassifyResponsesClient(client, argv[2]);
  detail::HttpResponseContext context(detail::HttpResponseContext::Detached{});
  context.SetResponsesView(profile.view, profile.stream_output_text);
  const std::string raw(std::istreambuf_iterator<char>(std::cin), {});
  q4t::io::Json value;
  if (raw.size() > (1U << 20) || !q4t::io::ParseJson(raw, &value) ||
      value.GetString("object") != "response") return 2;
  std::cout << OutputJson(ResponsesWireValue(std::move(value)));
  return std::cout ? 0 : 1;
}
