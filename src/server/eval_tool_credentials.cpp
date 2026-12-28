#include "eval_tool_credentials.h"

#include <algorithm>

#include "container_tool_credentials.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/request_json.h"
#include "q4t/server/state_cipher.h"

namespace q4t::server::eval_detail {
namespace {
using namespace object_detail;
constexpr auto kSealed = "sampling_tool_credentials";

Json* SamplingTools(Json& source) {
  if (!source.Has("sampling_params")) return nullptr;
  auto& options = Field(source, "sampling_params");
  return options.GetArray("tools") ? &Field(options, "tools") : nullptr;
}
bool Binding(const ObjectRequest& run, const Json& tools,
             StateCipherBinding* binding) {
  std::string digest;
  if (!InputValueIdentity(tools, &digest, 65536)) return false;
  *binding = {"q4t-evals", run.id, "sampling-tool-credentials",
              std::move(digest)};
  return true;
}
void CleanClaim(Json& data) {
  if (!data.Has("sampling_request")) return;
  auto& request = Field(data, "sampling_request");
  if (request.GetArray("tools"))
    RemovePrivateToolFields(Field(request, "tools"));
  if (request.GetArray("input"))
    RemovePrivateDiscoveryFields(Field(request, "input"));
}
}  // namespace

void CleanEvalResource(Json& resource) {
  if (resource.GetString("object") == "eval.run" &&
      resource.Has("data_source")) {
    if (auto* tools = SamplingTools(Field(resource, "data_source")))
      RemovePrivateToolFields(*tools);
  } else if (resource.GetString("object") == "eval.run.output_item" &&
             resource.Has("sample")) {
    auto& sample = Field(resource, "sample");
    if (sample.GetArray("input_tools"))
      RemovePrivateToolFields(Field(sample, "input_tools"));
  }
}

ObjectReply ProtectEvalRun(ObjectStore& objects, const StateAccess& access,
                           ObjectRequest& run) {
  CleanClaim(run.data);
  if (!run.data.Has("resource") ||
      !Field(run.data, "resource").Has("data_source"))
    return InvalidRecord();
  auto* tools =
      SamplingTools(Field(Field(run.data, "resource"), "data_source"));
  Json fields;
  if (!tools || !RemovePrivateToolFields(*tools, &fields)) return {};
  StateCipherBinding binding;
  if (run.data.Has(kSealed) || !Binding(run, *tools, &binding))
    return InvalidRecord();
  auto plain = OutputJson(fields);
  ScopeExit wipe([&] { CryptoWipe(&plain); });
  std::string sealed;
  auto reply = StateCipher(objects).Seal(plain, binding, access, &sealed);
  if (reply.ok()) Set(&run.data, kSealed, String(std::move(sealed)));
  return reply;
}

ObjectReply BindEvalSamplingTools(ObjectStore& objects,
                                  const StateAccess& access,
                                  const ObjectRequest& run, Json& source) {
  const auto* sealed = run.data.Find(kSealed);
  if (!sealed) return {};
  auto* tools = SamplingTools(source);
  StateCipherBinding binding;
  if (!sealed->IsString() || !tools || !Binding(run, *tools, &binding))
    return InvalidRecord();
  std::string plain;
  ScopeExit wipe([&] { CryptoWipe(&plain); });
  auto result = StateCipher(objects).Open(sealed->str, binding, access, &plain);
  if (!result.ok()) return result;
  Json fields;
  if (!io::ParseJson(plain, &fields, true, kApplicationJsonLimits) ||
      !BindPrivateToolFields(*tools, fields))
    return InvalidRecord();
  return {};
}

void RetireEvalToolCredentials(Json& data) {
  if (data.Has("resource")) CleanEvalResource(Field(data, "resource"));
  CleanClaim(data);
  std::erase_if(data.object,
                [](const auto& field) { return field.first == kSealed; });
}
}  // namespace q4t::server::eval_detail
