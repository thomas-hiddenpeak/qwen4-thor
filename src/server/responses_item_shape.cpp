#include "q4t/server/responses_item_shape.h"

#include <algorithm>
#include <cmath>
#include <tuple>
#include <unordered_set>

#include "q4t/io/base64.h"
#include "q4t/server/application_routes.h"
#include "q4t/server/completion_response.h"
#include "q4t/server/decision_plan.h"
#include "q4t/server/decision_types_data.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/live_shape.h"
#include "q4t/server/live_types_data.h"
#include "q4t/server/mcp_content.h"
#include "q4t/server/multi_agent_types_data.h"
#include "q4t/server/agent_session.h"
#include "q4t/server/agent_environment.h"
#include "q4t/server/environment_types_data.h"
#include "q4t/server/agent_session_types_data.h"
#include "q4t/server/agent_registration.h"
#include "q4t/server/vault_credential_types_data.h"
#include "vault_credential_internal.h"
#include "q4t/server/assistant_registry.h"
#include "q4t/server/assistant_types_data.h"
#include "q4t/server/skill_types_data.h"
#include "q4t/server/skills.h"
#include "q4t/server/container_types_data.h"
#include "q4t/server/containers.h"
#include "q4t/server/agent_registration_types_data.h"
#include "q4t/server/agent_automation.h"
#include "q4t/server/automation_types_data.h"
#include "q4t/server/evals.h"
#include "q4t/server/eval_types_data.h"
#include "q4t/server/chatkit.h"
#include "q4t/server/chatkit_types_data.h"
#include "q4t/server/webhook_types_data.h"
#include "q4t/server/webhook.h"
#include "q4t/server/realtime_conversation.h"
#include "q4t/server/responses_item_types_data.h"
#include "q4t/server/realtime_shape.h"
#include "q4t/server/realtime_types_data.h"

namespace q4t::server {
namespace {
using io::Json;
struct Graph {
  Json value;
  Status status;
  const bool item_types;
  Graph(std::string_view data, std::string_view profile)
      : item_types(profile == "q4t-openai-item-types-v1") {
    io::JsonParseLimits limits;
    limits.max_values = 100000;
    limits.max_string_bytes = 1024 * 1024;
    limits.reject_duplicate_keys = true;
    status = io::ParseJson(std::string(data), &value, false, limits);
    const auto* nodes = value.GetArray("nodes");
    if (status &&
        (value.GetString("profile") != profile || !nodes ||
         nodes->array.empty() || nodes->array.size() > 4096 ||
         !value.Find("roots") || !value.Find("roots")->IsObject()))
      status = Status::Fail("invalid compiled item contract");
  }
};
const Graph& Types() {
  static const Graph graph(item_types::kData, "q4t-openai-item-types-v1");
  return graph;
}
const Graph& RealtimeTypes() {
  static const Graph graph(realtime_types::kData,
                            "q4t-openai-realtime-types-v1");
  return graph;
}
const Graph& EnvironmentTypes() {
  static const Graph graph(environment_types::kData,
                           "q4t-openai-environment-types-v1");
  return graph;
}
const Graph& LiveTypes() {
  static const Graph graph(live_types::kData, "q4t-openai-live-types-v1");
  return graph;
}
std::string FieldPath(std::string_view path, std::string_view name) {
  // A rejected arbitrary key cannot expand an error response without bound.
  if (name.size() > 128) return std::string(path) + "[<long_key>]";
  return InputParamPath(path, name);
}
struct Failure {
  std::string path;
  std::string message;
  bool resource = false;
  bool internal = false;
};
class Validator {
 public:
  Validator(const Graph& graph, bool field_bounds)
      : nodes_(graph.value.GetArray("nodes")->array),
        field_bounds_(field_bounds),
        item_types_(graph.item_types) {}
  bool Match(int64_t index, const Json& value, const std::string& path,
             size_t depth, Failure* failure, size_t* matched_fields = nullptr) {
    if (++work_ > 2 * 1024 * 1024 || depth > 64)
      return Fail(path, "Item validation resource limit exceeded", failure,
                  true);
    if (index < 0 || static_cast<size_t>(index) >= nodes_.size())
      return Internal(path, failure);
    const auto& node = nodes_[index];
    const auto kind = node.GetString("kind");
    if (kind == "any") return true;
    if (kind == "never")
      return Fail(path, "Value is not a JSON data type", failure);
    if (kind == "null")
      return value.IsNull() || Fail(path, "Expected null", failure);
    if (kind == "string")
      return value.IsString() || Fail(path, "Expected text", failure);
    if (kind == "integer")
      return IsInputInteger(value) || Fail(path, "Expected an integer", failure);
    if (kind == "number")
      return value.IsNumber() || Fail(path, "Expected number", failure);
    if (kind == "boolean")
      return value.IsBool() || Fail(path, "Expected boolean", failure);
    if (kind == "literal") {
      const auto* expected = node.Find("value");
      if (!expected) return Internal(path, failure);
      const bool same =
          expected->type == value.type &&
          ((value.IsString() && expected->str == value.str) ||
           (value.IsNumber() && expected->number == value.number) ||
           (value.IsBool() && expected->boolean == value.boolean) ||
           value.IsNull());
      return same || Fail(path, "Value is outside the item enum", failure);
    }
    if (kind == "union") {
      const auto* variants = node.GetArray("variants");
      if (!variants || variants->array.empty()) return Internal(path, failure);
      // Field name length must not let a different item's "type" error
      // obscure e.g. a bad "id". Rank failures only. A valid alternative
      // still wins, and resource or contract failures still stop validation.
      const auto* tag =
          item_types_ && value.IsObject() ? value.Find("type") : nullptr;
      Failure best;
      std::tuple<bool, size_t, size_t> best_rank{};
      for (const auto& variant : variants->array) {
        Failure attempt;
        size_t matched = 0;
        if (Match(variant.AsInt(-1), value, path, depth, &attempt,
                  tag ? &matched : nullptr))
          return true;
        if (attempt.resource || attempt.internal) {
          *failure = std::move(attempt);
          return false;
        }
        const bool same_tag =
            tag && tag->IsString() && DeclaresType(variant.AsInt(-1), tag->str);
        // Several message variants share a tag. Prefer the variant
        // that validated more of this object's fields before failing.
        const auto rank = std::tuple{same_tag, matched, attempt.path.size()};
        if (rank >= best_rank) {
          best_rank = rank;
          best = std::move(attempt);
        }
      }
      *failure = std::move(best);
      return false;
    }
    if (kind == "array" || kind == "tuple") {
      if (!value.IsArray()) return Fail(path, "Expected an array", failure);
      const auto* tuple = node.GetArray("elements");
      if (kind == "tuple" && (!tuple || node.GetInt("required", -1) < 0))
        return Internal(path, failure);
      if (kind == "tuple" &&
          (value.array.size() < static_cast<size_t>(node.GetInt("required")) ||
           value.array.size() > tuple->array.size()))
        return Fail(path, "Invalid tuple length", failure);
      for (size_t i = 0; i < value.array.size(); ++i) {
        const auto child = kind == "array" ? node.GetInt("element", -1)
                                           : tuple->array[i].AsInt(-1);
        if (!Match(child, value.array[i], path + '[' + std::to_string(i) + ']',
                   depth + 1, failure))
          return false;
      }
      return true;
    }
    if (kind == "object") {
      if (!value.IsObject()) return Fail(path, "Expected an object", failure);
      const auto* fields = node.GetArray("fields");
      const auto* additional = node.Find("additional");
      if (!fields || !additional) return Internal(path, failure);
      std::unordered_set<std::string> present;
      for (const auto& [name, item] : value.object) {
        if (++work_ > 2 * 1024 * 1024)
          return Fail(path, "Item validation resource limit exceeded", failure,
                      true);
        if (!present.insert(name).second)
          return Fail(FieldPath(path, name), "Duplicate item field", failure);
        const auto field = std::find_if(
            fields->array.begin(), fields->array.end(),
            [&](const auto& field) { return field.GetString("name") == name; });
        if (field == fields->array.end() && additional->IsNull())
          return Fail(FieldPath(path, name), "Unknown item field", failure);
        const auto child = field == fields->array.end()
                               ? additional->AsInt(-1)
                               : field->GetInt("type", -1);
        if (field_bounds_ && field != fields->array.end()) {
          const auto* bounds = field->Find("bounds");
          if (bounds && !WithinBounds(item, *bounds))
            return Fail(FieldPath(path, name), "Field exceeds its size bounds",
                        failure);
        }
        if (!Match(child, item, FieldPath(path, name), depth + 1, failure))
          return false;
        if (matched_fields) ++*matched_fields;
      }
      for (const auto& field : fields->array) {
        const auto name = field.GetString("name");
        if (!field.GetBool("optional") && !present.contains(name))
          return Fail(FieldPath(path, name), "Required item field is missing",
                      failure);
      }
      return true;
    }
    return Internal(path, failure);
  }

 private:
  bool DeclaresType(int64_t index, std::string_view tag) const {
    // Match already checked the variant index. The type child may not
    // have been visited if another field failed first.
    const auto* fields = nodes_[index].GetArray("fields");
    if (!fields) return false;
    for (const auto& field : fields->array) {
      if (field.GetString("name") != "type") continue;
      const auto child = field.GetInt("type", -1);
      if (child < 0 || static_cast<size_t>(child) >= nodes_.size())
        return false;
      const auto& type = nodes_[child];
      if (type.GetString("kind") == "literal")
        return type.GetString("value") == tag;
      // Optional discriminators are represented by a union of literals.
      const auto* choices = type.GetArray("variants");
      if (!choices) return false;
      for (const auto& choice : choices->array) {
        const auto id = choice.AsInt(-1);
        if (id >= 0 && static_cast<size_t>(id) < nodes_.size() &&
            nodes_[id].GetString("kind") == "literal" &&
            nodes_[id].GetString("value") == tag)
          return true;
      }
      return false;
    }
    return false;
  }

  static bool TextWithinBounds(std::string_view text, const Json& bounds) {
    // UTF-8 was validated by the request parser. Schema lengths count scalars.
    const auto count = std::count_if(text.begin(), text.end(),
        [](unsigned char byte) { return (byte & 0xc0) != 0x80; });
    return count >= bounds.GetInt("minLength") &&
           (!bounds.Has("maxLength") || count <= bounds.GetInt("maxLength"));
  }
  static bool WithinBounds(const Json& item, const Json& bounds) {
    if (item.IsNumber()) {
      const auto* types = bounds.GetArray("type");
      if (types && std::ranges::any_of(types->array, [](const Json& value) {
            return value.str == "integer";
          }) && !IsInputInteger(item)) return false;
      return (!bounds.Has("minimum") || item.number >= bounds.GetNumber("minimum")) &&
             (!bounds.Has("maximum") || item.number <= bounds.GetNumber("maximum"));
    }
    if (item.IsString() && (bounds.Has("minLength") || bounds.Has("maxLength")))
      return TextWithinBounds(item.str, bounds);
    if (item.IsArray()) {
      if ((bounds.Has("maxItems") && item.array.size() >
           static_cast<size_t>(bounds.GetInt("maxItems"))) ||
          item.array.size() < static_cast<size_t>(bounds.GetInt("minItems")))
        return false;
      const auto* elements = bounds.Find("items");
      return !elements || std::ranges::all_of(item.array, [&](const Json& v) {
        return !v.IsString() || TextWithinBounds(v.str, *elements);
      });
    }
    if (item.IsObject() && bounds.Has("maxProperties")) {
      if (item.object.size() > static_cast<size_t>(bounds.GetInt("maxProperties")))
        return false;
      const auto& names = *bounds.Find("propertyNames");
      const auto& values = *bounds.Find("additionalProperties");
      return std::ranges::all_of(item.object, [&](const auto& entry) {
        return TextWithinBounds(entry.first, names) &&
               (!entry.second.IsString() || TextWithinBounds(entry.second.str, values));
      });
    }
    return true;  // Nullability and field types are checked by the SDK graph.
  }
  static bool Fail(const std::string& path, std::string message,
                   Failure* failure, bool resource = false) {
    *failure = {path, std::move(message), resource, false};
    return false;
  }
  static bool Internal(const std::string& path, Failure* failure) {
    *failure = {path, "Compiled item contract is invalid", false, true};
    return false;
  }
  const std::vector<Json>& nodes_;
  bool field_bounds_;
  bool item_types_;
  size_t work_ = 0;
};
Status InvalidMetadata(ChatPlanError* error, std::string path,
                       const char* message) {
  *error = {"invalid_request", std::move(path), 400};
  return Status::Fail(message);
}

// The SDK graph checks types, but uses number for both offsets and bytes.
// Input citations are relative to the original part, before prompt rendering.
Status CheckCitation(const Json& ref, size_t length, const std::string& path,
                     ChatPlanError* error) {
  const auto type = ref.GetString("type");
  const bool container = type == "container_file_citation";
  if (type == "url_citation") {
    const auto* uri = ref.Find("url");
    if (!uri || !uri->IsString() || !McpResourceUri(uri->str))
      return InvalidMetadata(error, path + ".url",
                             "Citation requires an absolute URI");
  } else {
    if (!container && type != "file_path" && type != "file_citation")
      return InvalidMetadata(error, path + ".type", "Unknown citation type");
    const auto* file = ref.Find("file_id");
    if (!file || !file->IsString() || file->str.empty() ||
        (container && !ValidApplicationId(file->str)))
      return InvalidMetadata(error, path + ".file_id",
                             "Invalid citation file ID");
    if (container && !ValidApplicationId(ref.GetString("container_id")))
      return InvalidMetadata(error, path + ".container_id",
                             "Invalid citation container ID");
    if (type != "file_path") {
      const auto* name = ref.Find("filename");
      if (!name || !name->IsString())
        return InvalidMetadata(error, path + ".filename",
                               "Missing citation filename");
      const auto& value = name->str;
      if (value.empty() ||
          (container &&
           (value.size() > 1024 || value == "." || value == ".." ||
            std::ranges::any_of(value, [](unsigned char c) {
              return c < 32 || c == 127 || c == '/' || c == '\\' || c == ':';
            }))))
        return InvalidMetadata(error, path + ".filename",
                               "Invalid citation filename");
    }
  }
  const auto offset = [&](const char* field) -> Status {
    const auto* value = ref.Find(field);
    if (!value || !IsInputInteger(*value) || value->number < 0 ||
        value->number > static_cast<double>(length))
      return InvalidMetadata(error, path + "." + field,
                             "Citation offset outside text part");
    return {};
  };
  if (type == "file_path" || type == "file_citation") return offset("index");
  auto status = offset("start_index");
  if (status) status = offset("end_index");
  if (!status) return status;
  if (ref.Find("end_index")->number <= ref.Find("start_index")->number)
    return InvalidMetadata(error, path + ".end_index",
                           "Citation requires a nonempty range");
  return {};
}

Status CheckScore(const Json& row, const std::string& path,
                  ChatPlanError* error) {
  const auto* score = row.Find("logprob");
  if (!score || !score->IsNumber() || !std::isfinite(score->number) ||
      score->number > 0)
    return InvalidMetadata(error, path + ".logprob",
                           "Invalid token log probability");
  const auto* bytes = row.GetArray("bytes");
  if (!bytes)
    return InvalidMetadata(error, path + ".bytes", "Missing token bytes");
  for (size_t i = 0; i < bytes->array.size(); ++i) {
    const auto& byte = bytes->array[i];
    if (!IsInputInteger(byte) || byte.number < 0 || byte.number > 255)
      return InvalidMetadata(error, path + ".bytes[" + std::to_string(i) + ']',
                             "Expected a token byte");
  }
  return {};
}

// Never look up cited resources or rewrite a stored message on read.
Status CheckHistoryParts(const Json& item, const char* field,
                         std::string_view path, ChatPlanError* error) {
  const auto* parts = item.GetArray(field);
  if (!parts) return {};
  for (size_t i = 0; i < parts->array.size(); ++i) {
    const auto& part = parts->array[i];
    if (part.GetString("type") != "output_text") continue;
    const auto base = FieldPath(path, field) + '[' + std::to_string(i) + ']';
    if (const auto* refs = part.GetArray("annotations");
        refs && !refs->array.empty()) {
      const auto* text = part.Find("text");
      if (!text || !text->IsString())
        return InvalidMetadata(error, base + ".text", "Missing cited text");
      const auto length = Utf8Characters(text->str);
      for (size_t j = 0; j < refs->array.size(); ++j) {
        auto status = CheckCitation(
            refs->array[j], length,
            base + ".annotations[" + std::to_string(j) + ']', error);
        if (!status) return status;
      }
    }
    const auto* scores = part.GetArray("logprobs");
    if (!scores) continue;
    for (size_t j = 0; j < scores->array.size(); ++j) {
      const auto& row = scores->array[j];
      const auto at = base + ".logprobs[" + std::to_string(j) + ']';
      auto status = CheckScore(row, at, error);
      if (!status) return status;
      const auto* top = row.GetArray("top_logprobs");
      if (!top)
        return InvalidMetadata(error, at + ".top_logprobs",
                               "Missing token candidates");
      for (size_t k = 0; k < top->array.size(); ++k) {
        status = CheckScore(top->array[k],
                            at + ".top_logprobs[" + std::to_string(k) + ']',
                            error);
        if (!status) return status;
      }
    }
  }
  return {};
}

Status Validate(const Graph& graph, const Json& item, const char* root,
                ChatPlanError* error, std::string_view path,
                bool field_bounds = false) {
  if (!error) return Status::Fail("Missing item validation error owner");
  *error = {};
  if (!graph.status) {
    *error = {"item_contract_unavailable", std::string(path), 503};
    return graph.status;
  }
  Validator validator(graph, field_bounds);
  Failure failure;
  if (validator.Match(graph.value.Find("roots")->GetInt(root, -1), item,
                      std::string(path), 0, &failure))
    return {};
  *error = {failure.internal   ? "item_contract_unavailable"
            : failure.resource ? "item_validation_limit_exceeded"
                               : "invalid_request",
            std::move(failure.path),
            failure.internal || failure.resource ? 503 : 400};
  return Status::Fail(std::move(failure.message));
}
// Creation limits apply to uploaded bytes. Stored workspace copies and
// previous files retained by a metadata-only update are outside this request.
Status CheckInlineFile(const Json& file, const std::string& param,
                       size_t* total, ChatPlanError* error) {
  if (file.GetString("type") != "inline") return {};
  const auto* data = file.Find("data");
  size_t size = 0;
  constexpr size_t kPerFile = 5 * 1024 * 1024;
  constexpr size_t kPerRequest = 2 * kPerFile;
  if (!data || !data->IsString() || !io::Base64DecodedSize(data->str, &size)) {
    *error = {"invalid_request", param, 400};
    return Status::Fail("Expected canonical base64 file data");
  }
  if (size > kPerFile || size > kPerRequest - *total) {
    *error = {"invalid_request", param, 400};
    return Status::Fail(size > kPerFile ? "Inline file exceeds 5 MiB"
                                       : "Inline files exceed 10 MiB per request");
  }
  *total += size;
  return {};
}

}  // namespace

Status ValidateResponsesHistoryMetadata(const Json& item, std::string_view path,
                                        ChatPlanError* error) {
  if (!error) return Status::Fail("Missing history validation error owner");
  if (item.GetString("type", "message") == "message" &&
      item.GetString("role") != "assistant") {
    const auto* phase = item.Find("phase");
    if (phase && !phase->IsNull()) {
      *error = {"invalid_request", FieldPath(path, "phase"), 400};
      return Status::Fail("Only assistant messages have a phase");
    }
  }
  if (item.GetString("type") == "multi_agent_call_output")
    return CheckHistoryParts(item, "output", path, error);
  if (item.GetString("role") == "assistant")
    return CheckHistoryParts(item, "content", path, error);
  return {};
}

Status vault_detail::ValidateCredential(const Json& value, CredentialShape shape,
                                      ChatPlanError* error) {
  static const Graph graph(vault_credential_types::kData,
                           "q4t-openai-vault-credential-types-v1");
  const char* root = "";
  switch (shape) {
    case CredentialShape::kCreate: root = "create"; break;
    case CredentialShape::kAuthCreate: root = "auth_create"; break;
    case CredentialShape::kAuthRotate: root = "auth_rotate"; break;
    case CredentialShape::kResource: root = "resource"; break;
  }
  return Validate(graph, value, root, error, "");
}

Status ValidateEnvironmentTemplate(const Json& value, EnvironmentTemplateShape shape,
                                   ChatPlanError* error) {
  const char* root = "";
  switch (shape) {
    case EnvironmentTemplateShape::kStoredDefinition:
    case EnvironmentTemplateShape::kCreate: root = "template_create"; break;
    case EnvironmentTemplateShape::kUpdate: root = "template_update"; break;
    case EnvironmentTemplateShape::kResource: root = "template_resource"; break;
  }
  const bool incoming = shape == EnvironmentTemplateShape::kCreate ||
                        shape == EnvironmentTemplateShape::kUpdate;
  const auto valid = Validate(EnvironmentTypes(), value, root, error, "", incoming);
  const auto* files = value.GetArray("files");
  if (!valid || !incoming || !files) return valid;
  size_t total = 0;
  for (size_t i = 0; i < files->array.size(); ++i) {
    auto bytes = CheckInlineFile(files->array[i],
                                 "files[" + std::to_string(i) + "].data",
                                 &total, error);
    if (!bytes) return bytes;
  }
  return {};
}

Status ValidateEnvironment(const Json& value, EnvironmentShape shape,
                           ChatPlanError* error) {
  const char* root = "";
  switch (shape) {
    case EnvironmentShape::kCreate: root = "environment_create"; break;
    case EnvironmentShape::kResource: root = "environment_resource"; break;
    case EnvironmentShape::kQuery: root = "environment_query"; break;
    case EnvironmentShape::kFileCreate: root = "file_create"; break;
    case EnvironmentShape::kFileResource: root = "file_resource"; break;
    case EnvironmentShape::kFileQuery: root = "file_query"; break;
  }
  auto valid = Validate(EnvironmentTypes(), value, root, error, "");
  if (!valid || shape != EnvironmentShape::kFileCreate) return valid;
  size_t total = 0;
  return CheckInlineFile(value, "data", &total, error);
}

Status ValidateAgentSession(const Json& value, AgentSessionShape shape,
                            ChatPlanError* error) {
  static const Graph graph(agent_session_types::kData,
                           "q4t-openai-agent-session-types-v1");
  const char* root = "";
  switch (shape) {
    case AgentSessionShape::kCreate: root = "create"; break;
    case AgentSessionShape::kUpdate: root = "update"; break;
    case AgentSessionShape::kResource: root = "resource"; break;
    case AgentSessionShape::kDeleted: root = "deleted"; break;
    case AgentSessionShape::kQuery: root = "query"; break;
    case AgentSessionShape::kInputEvent: root = "input_event"; break;
    case AgentSessionShape::kEvent: root = "event"; break;
    case AgentSessionShape::kItem: root = "item"; break;
    case AgentSessionShape::kTurn: root = "turn"; break;
    case AgentSessionShape::kSubagent: root = "subagent"; break;
  }
  auto valid = Validate(graph, value, root, error, "");
  if (valid && shape == AgentSessionShape::kCreate &&
      value.Has("stream_options") && !value.GetBool("stream")) {
    *error = {"invalid_request", "stream_options", 400};
    return Status::Fail("Session stream options require stream=true");
  }
  return valid;
}

Status ValidateSkill(const Json& value, SkillShape shape, ChatPlanError* error) {
  static const Graph graph(skill_types::kData, "q4t-openai-skill-types-v1");
  const char* root = "";
  switch (shape) {
    case SkillShape::kResource: root = "resource"; break;
    case SkillShape::kVersion: root = "version_resource"; break;
    case SkillShape::kQuery: root = "query"; break;
    case SkillShape::kVersionQuery: root = "version_query"; break;
    case SkillShape::kUpdate: root = "update"; break;
  }
  return Validate(graph, value, root, error, "");
}

Status ValidateHostedShellEnvironment(const Json& environment,
                                      ChatPlanError* error,
                                      std::string_view path) {
  const auto kind = environment.GetString("type");
  if (kind == "container_auto")
    return Validate(Types(), environment, "shell_auto", error, path, true);
  if (kind == "container_reference")
    return Validate(Types(), environment, "shell_reference", error, path);
  *error = {"invalid_request", FieldPath(path, "type"), 400};
  return Status::Fail("Invalid shell environment");
}

Status ValidateContainer(const Json& value, ContainerShape shape,
                         ChatPlanError* error) {
  static const Graph graph(container_types::kData,
                           "q4t-openai-container-types-v1");
  const char* root = "";
  switch (shape) {
    case ContainerShape::kCreate:
      root = "create";
      break;
    case ContainerShape::kCreated:
      root = "created";
      break;
    case ContainerShape::kResource:
      root = "resource";
      break;
    case ContainerShape::kListItem:
      root = "list_item";
      break;
    case ContainerShape::kQuery:
      root = "query";
      break;
    case ContainerShape::kFileCreated:
      root = "file_created";
      break;
    case ContainerShape::kFileResource:
      root = "file_resource";
      break;
    case ContainerShape::kFileListItem:
      root = "file_list_item";
      break;
    case ContainerShape::kFileQuery:
      root = "file_query";
      break;
  }
  return Validate(graph, value, root, error, "", true);
}

Status ValidateAssistant(const Json& value, AssistantShape shape,
                         ChatPlanError* error) {
  static const Graph graph(assistant_types::kData,
                           "q4t-openai-assistant-types-v1");
  const char* root = "";
  switch (shape) {
    case AssistantShape::kCreate: root = "create"; break;
    case AssistantShape::kUpdate: root = "update"; break;
    case AssistantShape::kResource: root = "resource"; break;
    case AssistantShape::kQuery: root = "query"; break;
    case AssistantShape::kThreadCreate: root = "thread_create"; break;
    case AssistantShape::kThreadUpdate: root = "thread_update"; break;
    case AssistantShape::kThreadResource: root = "thread_resource"; break;
    case AssistantShape::kMessageCreate: root = "message_create"; break;
    case AssistantShape::kMessageUpdate: root = "message_update"; break;
    case AssistantShape::kMessageResource: root = "message_resource"; break;
    case AssistantShape::kMessageQuery: root = "message_query"; break;
    case AssistantShape::kRunCreate: root = "run_create"; break;
    case AssistantShape::kThreadRunCreate: root = "thread_run_create"; break;
    case AssistantShape::kRunSubmit: root = "run_submit"; break;
    case AssistantShape::kRunUpdate: root = "run_update"; break;
    case AssistantShape::kRunListQuery: root = "run_list_query"; break;
    case AssistantShape::kRunResource: root = "run_resource"; break;
    case AssistantShape::kStepResource: root = "step_resource"; break;
    case AssistantShape::kStepListQuery: root = "step_list_query"; break;
    case AssistantShape::kStepQuery: root = "step_query"; break;
  }
  return Validate(graph, value, root, error, "", true);
}

Status ValidateEval(const Json& value, const char* root, ChatPlanError* error) {
  static const Graph graph(eval_types::kData, "q4t-openai-eval-types-v1");
  return Validate(graph, value, root, error, "", true);
}

Status ValidateChatKit(const Json& value, const char* root,
                       ChatPlanError* error) {
  static const Graph graph(chatkit_types::kData, "q4t-openai-chatkit-types-v1");
  return Validate(graph, value, root, error, "", true);
}

Status ValidateChatKitBrowserRequest(const Json& value, ChatPlanError* error) {
  static const Graph graph(chatkit_types::kBrowserInput,
                           "q4t-openai-chatkit-browser-input-v1");
  if (!error) return Status::Fail("Missing browser validation error owner");
  const auto* type = value.Find("type");
  if (graph.status && (!type || !type->IsString() ||
                       !graph.value.Find("roots")->Has(type->str))) {
    *error = {"invalid_request", "type", 400};
    return Status::Fail("Expected a known ChatKit browser operation");
  }
  // The ASR decoder distinguishes bad encoding, size (413) and MIME (415).
  const auto operation = value.GetString("type");
  return Validate(graph, value, operation.c_str(), error, "",
                  operation != "input.transcribe");
}

Status ValidateWebhook(const Json& value, const char* root,
                       ChatPlanError* error) {
  static const Graph graph(webhook_types::kData, "q4t-openai-webhook-types-v1");
  return Validate(graph, value, root, error, "", true);
}

Status ValidateAutomation(const Json& value, AutomationShape shape,
                          ChatPlanError* error) {
  static const Graph graph(automation_types::kData, "q4t-openai-automation-types-v1");
  const char* root = "";
  switch (shape) {
    case AutomationShape::kCreate: root = "create"; break;
    case AutomationShape::kUpdate: root = "update"; break;
    case AutomationShape::kResource: root = "resource"; break;
    case AutomationShape::kDeleted: root = "deleted"; break;
    case AutomationShape::kQuery: root = "query"; break;
    case AutomationShape::kInvocation: root = "invocation"; break;
    case AutomationShape::kInvocationQuery: root = "invocation_query"; break;
  }
  return Validate(graph, value, root, error, "");
}

Status ValidateAgentRegistration(const Json& value, AgentRegistrationShape shape,
                                 ChatPlanError* error) {
  static const Graph graph(agent_registration_types::kData,
                           "q4t-openai-agent-registration-types-v1");
  const char* root = "";
  switch (shape) {
    case AgentRegistrationShape::kCreate: root = "create"; break;
    case AgentRegistrationShape::kUpdate: root = "update"; break;
    case AgentRegistrationShape::kResource: root = "resource"; break;
    case AgentRegistrationShape::kDeleted: root = "deleted"; break;
  }
  return Validate(graph, value, root, error, "");
}

Status ValidateMultiAgentShape(const Json& value, MultiAgentShape shape,
                               ChatPlanError* error, std::string_view path) {
  static const Graph graph(multi_agent_types::kData,
                           "q4t-openai-multi-agent-types-v1");
  const char* root = "";
  switch (shape) {
    case MultiAgentShape::kConfiguration: root = "configuration"; break;
    case MultiAgentShape::kInputCall: root = "input_call"; break;
    case MultiAgentShape::kInputResult: root = "input_result"; break;
    case MultiAgentShape::kOutputCall: root = "output_call"; break;
    case MultiAgentShape::kOutputResult: root = "output_result"; break;
    case MultiAgentShape::kOutputMessage: root = "output_message"; break;
  }
  return Validate(graph, value, root, error, path);
}

Status ParseResponseIncludes(const Json& values,
                             std::vector<std::string>* selections,
                             ChatPlanError* error) {
  constexpr std::string_view allowed[] = {
      "file_search_call.results",
      "web_search_call.results",
      "web_search_call.action.sources",
      "message.input_image.image_url",
      "computer_call_output.output.image_url",
      "code_interpreter_call.outputs",
      "reasoning.encrypted_content",
      "message.output_text.logprobs"};
  if (!values.IsArray()) {
    *error = {"invalid_request", "include", 400};
    return Status::Fail("include requires an array");
  }
  std::vector<std::string> unique;
  for (size_t i = 0; i < values.array.size(); ++i) {
    const auto& item = values.array[i];
    if (!item.IsString() || !std::ranges::contains(allowed, item.str)) {
      *error = {"invalid_request", "include[" + std::to_string(i) + "]", 400};
      return Status::Fail("Invalid include option");
    }
    if (!std::ranges::contains(unique, item.str)) unique.push_back(item.str);
  }
  *selections = std::move(unique);
  return {};
}

std::string ResponsesClientResultType(const Json& call) {
  const auto type = call.GetString("type");
  if (type == "mcp_approval_request") return "mcp_approval_response";
  if (type == "tool_search_call")
    return call.GetString("execution") == "client" ? "tool_search_output" : "";
  if (type == "shell_call") {
    const auto* env = call.Find("environment");
    if (!env || env->GetString("type") != "local") return {};
  } else if (type != "function_call" && type != "custom_tool_call" &&
             type != "computer_call" && type != "local_shell_call" &&
             type != "apply_patch_call") {
    return {};
  }
  return type + "_output";
}

Status ValidateResponsesItemShape(const Json& item, ResponsesItemShape shape,
                                  ChatPlanError* error, std::string_view path,
                                  bool multi_agent) {
  if (multi_agent && shape != ResponsesItemShape::kConversation) {
    const auto type = item.GetString("type");
    const bool input = shape == ResponsesItemShape::kInput;
    if (type == "message" && item.GetString("role") == "assistant" &&
        item.Has("agent")) {
      auto status = ValidateMultiAgentShape(
          item, MultiAgentShape::kOutputMessage, error, path);
      if (!status || !input) return status;
      return ValidateResponsesHistoryMetadata(item, path, error);
    }
    if (type == "multi_agent_call")
      return ValidateMultiAgentShape(item, input ? MultiAgentShape::kInputCall
                                                 : MultiAgentShape::kOutputCall,
                                     error, path);
    if (type == "multi_agent_call_output") {
      auto status = ValidateMultiAgentShape(
          item, input ? MultiAgentShape::kInputResult
                      : MultiAgentShape::kOutputResult,
          error, path);
      if (!status || !input) return status;
      return ValidateResponsesHistoryMetadata(item, path, error);
    }
  }
  // An assistant's submitted text, images and files remain input parts on
  // public pages. Never mix them with generated output_text/refusal parts.
  const auto* parts = item.GetArray("content");
  const bool assistant = item.GetString("role") == "assistant";
  const bool retained_input =
      assistant && parts && !parts->array.empty() &&
      std::ranges::all_of(parts->array, [](const Json& part) {
        const auto kind = part.GetString("type");
        return kind == "input_text" || kind == "input_image" ||
               kind == "input_file";
      });
  if (shape == ResponsesItemShape::kInput && item.Has("id") &&
      item.GetString("type") == "message" &&
      (!assistant || retained_input)) {
    if (!ValidApplicationId(item.GetString("id"))) {
      *error = {"invalid_request", FieldPath(path, "id"), 400};
      return Status::Fail("Invalid input message ID");
    }
    auto status = Validate(Types(), item, "conversation_item", error, path);
    if (!status) return status;
    status = ValidateResponsesHistoryMetadata(item, path, error);
    if (!status) return status;
    auto input = item;
    // Validate a copy against the SDK input union. The short assistant
    // form lacks status. Typed non-assistant input lacks a nullable phase.
    std::erase_if(input.object, [assistant](const auto& field) {
      return field.first == "id" ||
             field.first == (assistant ? "status" : "phase");
    });
    return Validate(Types(), input, "input_item", error, path);
  }
  const char* root = shape == ResponsesItemShape::kInput    ? "input_item"
                     : shape == ResponsesItemShape::kOutput ? "output_item"
                     : shape == ResponsesItemShape::kConversation
                         ? "conversation_item"
                         : "";
  auto status = Validate(Types(), item, root, error, path);
  if (status && shape != ResponsesItemShape::kOutput)
    status = ValidateResponsesHistoryMetadata(item, path, error);
  if (status && item.GetString("type") == "local_shell_call_output" &&
      item.Has("call_id") && item.GetString("call_id").empty()) {
    *error = {"invalid_request", FieldPath(path, "call_id"), 400};
    return Status::Fail("Local shell call ID must be nonempty");
  }
  if (status && item.GetString("type") == "mcp_approval_response" &&
      item.Has("request_id") &&
      item.GetString("request_id") != item.GetString("approval_request_id")) {
    *error = {"invalid_request", FieldPath(path, "request_id"), 400};
    return Status::Fail("Approval request identifiers disagree");
  }
  return status;
}
Status ValidateDecisionShape(const Json& value, DecisionShape shape,
                             ChatPlanError* error) {
  static const Graph graph(decision_types::kData,
                           "q4t-openai-decision-types-v1");
  return Validate(graph, value, shape == DecisionShape::kRequest ? "request" : "decision",
                  error, shape == DecisionShape::kRequest ? "body" : "decision");
}
Status ValidateRealtimeShape(const Json& value, RealtimeShape shape,
                             ChatPlanError* error, std::string_view path) {
  const char* root = "";
  switch (shape) {
    case RealtimeShape::kItem: root = "conversation_item"; break;
    case RealtimeShape::kClientEvent: root = "client_event"; break;
    case RealtimeShape::kServerEvent: root = "server_event"; break;
    case RealtimeShape::kResponseCreate: root = "response_create"; break;
    case RealtimeShape::kSession: root = "session"; break;
    case RealtimeShape::kResponse: root = "response"; break;
    case RealtimeShape::kCallAccept: root = "call_accept"; break;
    case RealtimeShape::kCallRefer: root = "call_refer"; break;
    case RealtimeShape::kCallReject: root = "call_reject"; break;
    case RealtimeShape::kClientSecretCreate: root = "client_secret_create"; break;
    case RealtimeShape::kClientSecretCreated: root = "client_secret_created"; break;
    case RealtimeShape::kTranslationSecretCreate:
      root = "translation_secret_create";
      break;
    case RealtimeShape::kTranslationSecretCreated:
      root = "translation_secret_created";
      break;
    case RealtimeShape::kTranslationSessionCreate:
      root = "translation_session_create";
      break;
    case RealtimeShape::kTranslationSessionUpdate:
      root = "translation_session_update";
      break;
    case RealtimeShape::kTranslationSession:
      root = "translation_session";
      break;
    case RealtimeShape::kTranslationClientEvent:
      root = "translation_client_event";
      break;
    case RealtimeShape::kTranslationServerEvent:
      root = "translation_server_event";
      break;
  }
  return Validate(RealtimeTypes(), value, root, error, path);
}
Status ValidateLiveShape(const Json& value, LiveShape shape,
                         ChatPlanError* error, std::string_view path) {
  size_t storage = 0;
  if (!MeasureRealtimeStorage(value, 16ULL << 20, &storage)) {
    if (error) *error = {"item_validation_limit_exceeded", std::string(path), 503};
    return Status::Fail("Live event exceeds validation storage limit");
  }
  const char* root = "";
  switch (shape) {
    case LiveShape::kClientEvent: root = "client_event"; break;
    case LiveShape::kServerEvent: root = "server_event"; break;
    case LiveShape::kSessionStart: root = "session_start"; break;
    case LiveShape::kSessionUpdate: root = "session_update"; break;
    case LiveShape::kSession: root = "session"; break;
    case LiveShape::kMediaCreate: root = "media_create"; break;
    case LiveShape::kMediaCreated: root = "media_created"; break;
    case LiveShape::kSidebandClient: root = "sideband_client"; break;
    case LiveShape::kSidebandServer: root = "sideband_server"; break;
    case LiveShape::kForkClient: root = "fork_client"; break;
    case LiveShape::kForkServer: root = "fork_server"; break;
    case LiveShape::kSessionAccept: root = "session_accept"; break;
    case LiveShape::kSessionFork: root = "session_fork"; break;
    case LiveShape::kSessionForked: root = "session_forked"; break;
    case LiveShape::kSessionRefer: root = "session_refer"; break;
    case LiveShape::kSessionReject: root = "session_reject"; break;
  }
  return Validate(LiveTypes(), value, root, error, path);
}
}  // namespace q4t::server
