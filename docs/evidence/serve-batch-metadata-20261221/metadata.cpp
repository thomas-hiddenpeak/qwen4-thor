#include <iostream>
#include <string>

#include "q4t/io/json.h"
#include "q4t/server/batch_input.h"

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    q4t::io::Json request;
    if (!q4t::io::ParseJson(line, &request, true)) return 1;
    q4t::server::BatchCreate options;
    const auto reply = q4t::server::ParseBatchCreate(request, &options);
    const auto* source = request.Find("metadata");
    if (reply.ok()) {
      if (!source || source->IsNull()) {
        if (!options.metadata.IsNull()) return 2;
      } else {
        if (!options.metadata.IsObject() ||
            options.metadata.object.size() != source->object.size())
          return 3;
        for (const auto& [key, value] : source->object) {
          const auto* actual = options.metadata.Find(key);
          if (!actual || !actual->IsString() || actual->str != value.str)
            return 4;
        }
      }
    }
    std::cout << reply.http_status << " " << options.output_ttl_seconds << "\n";
  }
}
