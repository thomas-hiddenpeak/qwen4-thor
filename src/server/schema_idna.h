#pragma once

#include <stdexcept>
#include <string>
#include <string_view>

#include "q4t/status.h"

namespace q4t::server {

class SchemaDependencyUnavailable : public std::runtime_error {
 public:
  using std::runtime_error::runtime_error;
};

// Validate a single ASCII xn-- label. Ordinary LDH labels are handled by Host.
bool CheckSchemaIdnaLabel(std::string_view label);
using SchemaNfc = Status (*)(std::string_view, std::string*);
bool CheckSchemaIdnaLabel(std::string_view label, SchemaNfc normalize);

}  // namespace q4t::server
