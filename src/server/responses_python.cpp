#include "q4t/server/responses_python.h"

#include <algorithm>

#include "object_protocol.h"
#include "q4t/server/containers.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/request_json.h"
#include "q4t/server/responses_program.h"

namespace q4t::server {
using namespace object_detail;

void NormalizePythonContainerOptions(io::Json* options) {
  if (options->GetString("type") != "auto") return;
  // The interpreter accepts an explicit null for the default memory limit.
  // The standalone container creation contract requires an omitted field.
  std::erase_if(options->object, [](const auto& field) {
    return field.first == "memory_limit" && field.second.IsNull();
  });
}

Status ValidatePythonTool(const io::Json& tool, ChatPlanError* error,
                          const std::string& path) {
  auto valid = InputFields(tool, {"type", "container", "allowed_callers"},
                           &error->param, path);
  if (valid) valid = ValidateResponsesAllowedCallers(tool, error, path);
  if (!valid) return valid;
  const auto* container = tool.Find("container");
  if (container && container->IsString() &&
      container->str.starts_with("cntr_") && ValidId(container->str))
    return {};
  if (!container || !container->IsObject() ||
      container->GetString("type") != "auto") {
    *error = {"invalid_request", path + ".container", 400};
    return Status::Fail("Expected a container ID or auto configuration");
  }
  valid = InputFields(*container,
                      {"type", "file_ids", "memory_limit", "network_policy"},
                      &error->param, path + ".container");
  if (!valid) return valid;
  auto create = *container;
  NormalizePythonContainerOptions(&create);
  std::erase_if(create.object, [](const auto& p) { return p.first == "type"; });
  Set(&create, "name", String("code-interpreter"));
  valid = ValidateContainer(create, ContainerShape::kCreate, error);
  if (!valid && error->http_status == 400) {
    const auto subfield = error->param;
    error->param = path + ".container";
    if (!subfield.empty()) error->param += "." + subfield;
  }
  return valid;
}
bool ParsePythonCode(const std::string& arguments, std::string* code) {
  Json args;
  if (!io::ParseJson(arguments, &args, true, kSchemaJsonLimits) ||
      !args.IsObject() || args.object.size() != 1)
    return false;
  const auto* value = args.Find("code");
  if (!value || !value->IsString() || value->str.empty() ||
      value->str.size() > (64 << 10))
    return false;
  *code = value->str;
  return true;
}

std::string ProgramPythonContainerId(const Json& program,
                                     const Json& declaration) {
  const auto* container = declaration.Find("container");
  if (container && container->IsString()) return container->str;
  return "cntr_" + Digest(program.GetString("id") + "/python").substr(0, 32);
}

io::Json PythonToolFunction() {
  return Object(
      {{"type", String("function")},
       {"function",
        Object({{"name", String(kPythonToolName)},
                {"description",
                 String("Execute Python 3 in the selected container. Read and "
                        "write project files under "
                        "/mnt/data (the working directory) and read mounted "
                        "skills under /mnt/skills. "
                        "Use print() to return the calculated result.")},
                {"strict", Boolean(false)},
                {"parameters",
                 Object({{"type", String("object")},
                         {"properties",
                          Object({{"code",
                                   Object({{"type", String("string")}})}})},
                         {"required", Array({String("code")})},
                         {"additionalProperties", Boolean(false)}})}})}});
}
}  // namespace q4t::server
