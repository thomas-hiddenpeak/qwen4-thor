#include "q4t/server/tool_result_contracts.h"

#include <algorithm>
#include <array>
#include <map>
#include <optional>
#include <set>
#include <tuple>
#include <unordered_map>

#include "object_protocol.h"
#include "q4t/server/input_contract.h"
#include "q4t/server/input_snapshot_bindings.h"
#include "q4t/server/tool_result_schema.h"

namespace q4t::server {
namespace {
using namespace object_detail;
constexpr size_t kMaxBytes = 8 * 1024 * 1024;
bool NeedsId(const Json& item) {
  const auto* id = item.Find("call_id");
  return (!id || id->IsNull()) &&
         item.GetString("type") == "function_call_output";
}

// Index the four combinations of optional name and namespace. Views in the
// index point only into immutable function calls, never into edited outputs.
using Filter = std::optional<std::string_view>;
using Selector = std::tuple<std::string_view, Filter, Filter>;
Filter Text(const Json& item, const char* key) {
  const auto* field = item.Find(key);
  if (!field || !field->IsString()) return std::nullopt;
  return field->str;
}
Filter Parent(const Json& item) {
  const auto* caller = item.Find("caller");
  if (!caller || caller->IsNull() || caller->GetString("type") == "direct")
    return std::string_view{};
  const auto id = Text(*caller, "caller_id");
  if (caller->GetString("type") == "program" && id && !id->empty()) return id;
  return std::nullopt;
}
class PendingFunctions {
 public:
  void Observe(const Json& item) {
    const auto type = item.GetString("type");
    const auto id = Text(item, "call_id");
    if (!id || id->empty()) return;
    if (type == "function_call_output") {
      const auto it = calls_.find(*id);
      if (it == calls_.end()) return;
      if (Parent(item) != std::get<0>(it->second.front())) {
        consistent_ = false;
        return;
      }
      for (const auto& key : it->second) index_.at(key).erase(*id);
      calls_.erase(it);
    } else if (type == "function_call" || type == "custom_tool_call") {
      if (!seen_.insert(*id).second) consistent_ = false;
      if (type != "function_call") return;
      const auto parent = Parent(item);
      const auto name = Text(item, "name");
      const auto space = Text(item, "namespace").value_or("");
      if (!parent || !name || name->empty() ||
          Text(item, "status").value_or("completed") != "completed")
        return;
      auto& keys = calls_[*id];
      keys = {Selector{*parent, {}, {}}, Selector{*parent, name, {}},
              Selector{*parent, {}, space}, Selector{*parent, name, space}};
      for (const auto& key : keys) index_[key].insert(*id);
    }
  }

  Filter Match(const Json& output) const {
    const auto parent = Parent(output);
    if (!consistent_ || !parent) return std::nullopt;
    for (const auto* key : {"name", "namespace"}) {
      const auto* field = output.Find(key);
      if (field && !field->IsNull() && !field->IsString()) return std::nullopt;
    }
    const auto it =
        index_.find({*parent, Text(output, "name"), Text(output, "namespace")});
    if (it == index_.end() || it->second.size() != 1) return std::nullopt;
    return *it->second.begin();
  }

 private:
  bool consistent_ = true;
  std::set<std::string_view> seen_;
  std::map<std::string_view, std::array<Selector, 4>> calls_;
  std::map<Selector, std::set<std::string_view>> index_;
};

ObjectReply Invalid() {
  return Error(503, "tool_result_contract_invalid",
               "Stored tool result contract is inconsistent");
}
template <typename Visitor>
void VisitDeclarations(const Json& tools, const std::string& prefix,
                       Visitor visit) {
  if (tools.IsArray()) {
    for (size_t i = 0; i < tools.array.size(); ++i) {
      const auto& tool = tools.array[i];
      const auto path = prefix + '[' + std::to_string(i) + ']';
      if (tool.GetString("type") != "namespace") {
        visit(tool, "", path);
      } else if (const auto* children = tool.GetArray("tools")) {
        for (size_t j = 0; j < children->array.size(); ++j)
          visit(children->array[j], tool.GetString("name"),
                path + ".tools[" + std::to_string(j) + ']');
      }
    }
  }
}
// Catalog replacement uses the public (namespace, name) slot. A model name
// may alias both kinds globally, but encode the kind inside a namespace.
// Neither spelling identifies the applicable result contract. The request
// and history own these values until Binding copies the invocation schema.
using ToolSlot = std::pair<std::string, std::string>;
using ToolDeclarations = std::map<ToolSlot, const Json*>;
void AddDeclarations(const Json& tools, bool initial,
                     ToolDeclarations* result) {
  VisitDeclarations(
      tools, "",
      [&](const Json& tool, const std::string& space, const std::string&) {
        if (initial && tool.GetBool("defer_loading")) return;
        const auto type = tool.GetString("type");
        if (type != "function" && type != "custom") return;
        ToolSlot slot{space, tool.GetString("name")};
        const auto* schema = tool.Find("output_schema");
        if (type == "function" && schema && !schema->IsNull())
          result->insert_or_assign(slot, schema);
        else
          result->erase(slot);
      });
}
ToolDeclarations Declarations(const Json& request) {
  ToolDeclarations result;
  if (const auto* tools = request.GetArray("tools"))
    AddDeclarations(*tools, true, &result);
  return result;
}
bool ActivatesTools(const Json& item) {
  return (item.GetString("type") == "additional_tools" &&
          item.GetString("role") == "developer") ||
         (item.GetString("type") == "tool_search_output" &&
          item.GetString("status", "completed") == "completed");
}
void SearchSchemaChecks(const Json& tools, const std::string& prefix,
                        Json* checks) {
  for (size_t i = 0; i < tools.array.size(); ++i) {
    const auto& tool = tools.array[i];
    const auto* schema = tool.Find("parameters");
    if (tool.GetString("type") == "tool_search" && schema && !schema->IsNull())
      checks->array.push_back(Object(
          {{"schema", *schema},
           {"param",
            String(prefix + '[' + std::to_string(i) + "].parameters")}}));
  }
}
void DeclarationChecks(const Json& tools, const std::string& path,
                       Json* checks) {
  SearchSchemaChecks(tools, path, checks);
  // Validate every declaration, including deferred and superseded ones.
  VisitDeclarations(
      tools, path,
      [&](const Json& tool, const std::string&, const std::string& at) {
        const auto type = tool.GetString("type");
        if (type != "function" && type != "custom") return;
        if (const auto* schema = tool.Find("output_schema");
            schema && !schema->IsNull())
          checks->array.push_back(Object(
              {{"schema", *schema}, {"param", String(at + ".output_schema")}}));
      });
}
bool IsOutput(const Json& item) {
  const auto type = item.GetString("type");
  return type == "function_call_output" || type == "custom_tool_call_output";
}
void OutputCheck(const Json& binding, const Json& item, const std::string& path,
                 Json* checks) {
  const auto* schema = binding.Find("schema");
  const auto* output = item.Find("output");
  // Standard content arrays are deliberately outside output_schema.
  if (schema && !schema->IsNull() && output && output->IsString())
    checks->array.push_back(Object({{"schema", *schema},
                                    {"output", *output},
                                    {"param", String(path + ".output")}}));
}
Json Binding(const Json& item, const Json& schema) {
  auto result = Object({{"item_id", String(item.GetString("id"))},
                        {"call_id", String(item.GetString("call_id"))},
                        {"type", String(item.GetString("type"))},
                        {"name", String(item.GetString("name"))},
                        {"namespace", String(item.GetString("namespace"))},
                        {"schema", schema}});
  // Omitted/false and omitted/direct remain the pre-async storage contract.
  // The true execution policy must survive tool changes and reject rebinding.
  if (item.GetBool("async")) Set(&result, "async", Boolean(true));
  if (const auto* caller = item.Find("caller");
      caller && caller->GetString("type") == "program")
    Set(&result, "caller", *caller);
  return result;
}
bool Same(const Json& a, const Json& b) {
  std::string left, right;
  return InputValueIdentity(a, &left) && InputValueIdentity(b, &right) &&
         left == right;
}
ObjectReply Capacity(const Json& contracts) {
  if (contracts.array.size() > 4096 || OutputJson(contracts).size() > kMaxBytes)
    return Error(503, "tool_result_contract_capacity",
                 "Tool result contract capacity exceeded");
  return {};
}
}  // namespace

bool IsResultBoundToolCall(const io::Json& item) {
  const auto type = item.GetString("type");
  return type == "function_call" || type == "custom_tool_call";
}

ObjectReply ResolveFunctionOutputIds(std::span<const Json> history,
                                     std::span<Json> incoming,
                                     std::string_view param) {
  if (std::ranges::none_of(incoming, NeedsId)) return {};
  PendingFunctions pending;
  for (const auto& item : history) pending.Observe(item);
  for (size_t i = 0; i < incoming.size(); ++i) {
    auto& item = incoming[i];
    if (NeedsId(item)) {
      const auto match = pending.Match(item);
      if (!match) {
        auto error =
            Error(400, "invalid_request",
                  "Expected one pending function call. Supply call_id");
        const auto path = std::string(param) + "[" + std::to_string(i) + "]";
        error.value = Object({{"param", String(path + ".call_id")}});
        return error;
      }
      Set(&item, "call_id", String(std::string(*match)));
    }
    pending.Observe(item);
  }
  return {};
}

ObjectReply MergeToolResultContracts(const Json& source, const Json& items,
                                     Json* contracts) {
  if (!items.IsArray() || (!source.IsNull() && !source.IsArray()) ||
      (!contracts->IsNull() && !contracts->IsArray()))
    return Invalid();
  auto reply = Capacity(source);
  if (!reply.ok()) return reply;
  reply = Capacity(*contracts);
  if (!reply.ok()) return reply;
  std::unordered_map<std::string, const Json*> calls;
  for (const auto& item : items.array)
    if (IsResultBoundToolCall(item)) {
      const auto id = item.GetString("id");
      if (!ValidId(id) || !calls.emplace(id, &item).second) return Invalid();
    }
  auto result = Array();
  std::unordered_map<std::string, size_t> selected;
  for (const auto* list : std::array<const Json*, 2>{contracts, &source}) {
    for (const auto& binding : list->array) {
      const auto id = binding.GetString("item_id");
      const auto* schema = binding.Find("schema");
      if (!ValidId(id) || !schema || (!schema->IsNull() && !schema->IsObject()))
        return Invalid();
      const auto found = calls.find(id);
      if (found == calls.end()) continue;
      if (!Same(binding, Binding(*found->second, *schema))) return Invalid();
      const auto [prior, inserted] = selected.emplace(id, result.array.size());
      if (inserted)
        result.array.push_back(binding);
      else if (!Same(result.array[prior->second], binding))
        return Invalid();
    }
  }
  reply = Capacity(result);
  if (reply.ok()) *contracts = std::move(result);
  return reply;
}

ObjectReply BindToolResultContracts(const Json& request, const Json& items,
                                    Json* contracts,
                                    bool authenticated_program) {
  // Do not filter existing bindings here: the caller may be adding only the
  // new output to a plan that also owns historical calls.
  if (!items.IsArray() || (!contracts->IsNull() && !contracts->IsArray()))
    return Invalid();
  auto declarations = Declarations(request);
  auto result = contracts->IsArray() ? *contracts : Array();
  std::unordered_map<std::string, const Json*> known;
  for (const auto& binding : contracts->array)
    if (!known.emplace(binding.GetString("item_id"), &binding).second)
      return Invalid();
  for (const auto& item : items.array) {
    if (ActivatesTools(item)) {
      if (const auto* definitions = item.GetArray("tools"))
        AddDeclarations(*definitions, false, &declarations);
    }
    if (!IsResultBoundToolCall(item)) continue;
    const auto id = item.GetString("id");
    if (!ValidId(id)) return Invalid();
    const auto bound = known.find(id);
    if (bound != known.end()) {
      const auto* schema = bound->second->Find("schema");
      if (!schema || !Same(*bound->second, Binding(item, *schema)))
        return Invalid();
      continue;
    }
    // Public declarations cannot establish or change a program child's
    // invocation-time schema. Its owner first opens the sealed tool snapshot.
    if (const auto* caller = item.Find("caller");
        caller && caller->GetString("type") == "program" &&
        !authenticated_program)
      continue;
    const Json* schema = nullptr;
    if (item.GetString("type") == "function_call") {
      const auto declaration = declarations.find(
          {item.GetString("namespace"), item.GetString("name")});
      if (declaration != declarations.end()) schema = declaration->second;
    }
    result.array.push_back(Binding(item, schema ? *schema : Json()));
  }
  auto reply = Capacity(result);
  if (reply.ok()) *contracts = std::move(result);
  return reply;
}

ObjectReply CheckConversationToolResults(std::span<const Json> history,
                                         std::span<const Json> incoming,
                                         const Json& contracts,
                                         const StateAccess& access) {
  // Most writes carry neither a declaration nor a result. Avoid indexing
  // unrelated history and never revalidate or rewrite older stored results.
  const bool has_output = std::ranges::any_of(incoming, IsOutput);
  if (!has_output && std::ranges::none_of(incoming, ActivatesTools)) return {};
  // A null entry marks an ambiguous ID or an already answered invocation.
  std::unordered_map<std::string_view, const Json*> calls;
  if (has_output) {
    for (const auto& binding : contracts.array) {
      const auto id = Text(binding, "call_id");
      if (!id) return Invalid();
      auto [it, unique] = calls.emplace(*id, &binding);
      if (!unique) it->second = nullptr;
    }
    for (const auto& item : history) {
      if (!IsOutput(item)) continue;
      const auto it = calls.find(Text(item, "call_id").value_or(""));
      if (it != calls.end()) it->second = nullptr;
    }
  }
  auto checks = Array();
  for (size_t i = 0; i < incoming.size(); ++i) {
    const auto& item = incoming[i];
    const auto path = "items[" + std::to_string(i) + "]";
    if (ActivatesTools(item)) {
      if (const auto* tools = item.GetArray("tools"))
        DeclarationChecks(*tools, path + ".tools", &checks);
    }
    if (!IsOutput(item)) continue;
    const auto id = Text(item, "call_id");
    if (!id) continue;
    const auto call = calls.find(*id);
    // Archival fragments can contain a result without the original call.
    if (call == calls.end()) continue;
    auto mismatch = [&](const char* field) {
      auto reply = Error(400, "invalid_request",
                         "Expected one matching tool invocation");
      reply.value = Object({{"param", String(path + "." + field)}});
      return reply;
    };
    const auto* binding = call->second;
    if (!binding ||
        binding->GetString("type") + "_output" != item.GetString("type"))
      return mismatch("call_id");
    call->second = nullptr;
    if (Parent(item) != Parent(*binding)) return mismatch("caller");
    for (const auto* key : {"name", "namespace"})
      if (Nonnull(item, key) && Text(item, key) != Text(*binding, key))
        return mismatch(key);
    OutputCheck(*binding, item, path, &checks);
  }
  return ValidateToolResultSchemas(
      checks, {access.scope, access.deadline, access.cancelled});
}

ObjectReply CheckToolResultContracts(const Json& request, const Json& history,
                                     const Json& contracts,
                                     const StateAccess& access) {
  Json validated;
  auto reply = MergeToolResultContracts(contracts, history, &validated);
  if (!reply.ok()) return reply;
  std::unordered_map<std::string, const Json*> calls;
  for (const auto& binding : validated.array) {
    if (!calls.emplace(binding.GetString("call_id"), &binding).second)
      return Invalid();
  }
  auto checks = Array();
  if (const auto* tools = request.GetArray("tools"))
    DeclarationChecks(*tools, "tools", &checks);
  for (size_t i = 0; i < history.array.size(); ++i) {
    const auto& item = history.array[i];
    if (ActivatesTools(item)) {
      if (const auto* tools = item.GetArray("tools"))
        DeclarationChecks(*tools, "input[" + std::to_string(i) + "].tools",
                          &checks);
    }
    if (!IsOutput(item)) continue;
    const auto call = calls.find(item.GetString("call_id"));
    if (call == calls.end()) return Invalid();
    OutputCheck(*call->second, item, "input[" + std::to_string(i) + "]",
                &checks);
  }
  return ValidateToolResultSchemas(
      checks, {access.scope, access.deadline, access.cancelled});
}
}  // namespace q4t::server
