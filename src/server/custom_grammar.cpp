#include "q4t/server/custom_grammar.h"

#include <algorithm>
#include <cstdio>
#include <stdexcept>
#include <vector>

#include "custom_regex.h"
#include "q4t/server/custom_tools.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"
#include "schema_grammar.h"
#include "schema_idna.h"
#include "schema_string.h"
#include "schema_string_grammar.h"

#ifdef Q4T_ENABLE_XGRAMMAR
#include "grammar/syntax.h"
#endif

namespace q4t::server {
#ifdef Q4T_ENABLE_XGRAMMAR
namespace {
using Range = std::pair<int, int>;
constexpr size_t kExpansionLimit = 512 * 1024;

void Require(bool valid) {
  if (!valid) throw std::runtime_error("invalid custom grammar");
}
void Bound(size_t size) {
  if (size > kExpansionLimit)
    throw std::length_error("custom grammar expansion exceeds bound");
}
std::string Literal(std::string_view value) {
  return '"' + detail::JsonEscape(std::string(value)) + '"';
}
const io::Json* Field(const io::Json& value, const std::string& name) {
  const auto* field = value.Find(name);
  Require(field != nullptr);
  return field;
}
std::string Codepoint(int value) {
  char text[16];
  if (value <= 0xffff)
    std::snprintf(text, sizeof(text), "\\u%04x", value);
  else
    std::snprintf(text, sizeof(text), "\\U%08x", value);
  return text;
}
std::vector<Range> Merge(std::vector<Range> ranges) {
  std::sort(ranges.begin(), ranges.end());
  std::vector<Range> result;
  for (const auto& [low, high] : ranges) {
    Require(low >= 0 && high >= low && high <= 0x10ffff);
    if (!result.empty() && low <= result.back().second + 1)
      result.back().second = std::max(result.back().second, high);
    else
      result.emplace_back(low, high);
  }
  return result;
}
std::vector<Range> Without(const std::vector<Range>& ranges,
                           const std::vector<Range>& excluded) {
  std::vector<Range> result;
  for (const auto& [low, high] : ranges) {
    int begin = low;
    for (const auto& [left, right] : excluded) {
      if (right < begin) continue;
      if (left > high) break;
      if (left > begin) result.emplace_back(begin, left - 1);
      begin = std::max(begin, right + 1);
    }
    if (begin <= high) result.emplace_back(begin, high);
  }
  return result;
}
std::string CharacterClass(const grammar::Expression& node) {
  auto ranges = Merge(node.ranges);
  if (node.negate) ranges = Without({{0, 0x10ffff}}, ranges);
  const auto normal = Without(
      ranges, {{0, 31}, {34, 34}, {60, 60}, {92, 92}, {0xd800, 0xdfff}});
  std::vector<std::string> branches;
  if (!normal.empty()) {
    std::string text = "[";
    for (const auto& [low, high] : normal) {
      text += Codepoint(low);
      if (low != high) text += '-' + Codepoint(high);
    }
    branches.push_back(text + ']');
  }
  for (int c = 0; c <= 92; ++c) {
    if (c > 31 && c != 34 && c != 60 && c != 92) continue;
    if (std::none_of(ranges.begin(), ranges.end(), [&](Range range) {
          return c >= range.first && c <= range.second;
        }))
      continue;
    auto encoded = EncodeCustomInput(std::string(1, static_cast<char>(c)));
    const auto text = encoded.substr(1, encoded.size() - 2);
    branches.push_back(Literal(text));
  }
  if (branches.empty()) return "[^\\u0000-\\U0010ffff]";
  std::string output = "(";
  for (const auto& branch : branches) {
    if (output.size() > 1) output += " | ";
    output += branch;
  }
  return output + ')';
}

// Re-encode each source scalar as one JSON string unit. Calls and repetition
// operate on the resulting units, never on individual bytes of an escape.
class Encoder {
 public:
  explicit Encoder(
      std::vector<std::pair<std::string, std::string>> regexes = {})
      : regexes_(std::move(regexes)) {}
  std::string Encode(const grammar::Syntax& syntax) {
    auto root = Add(syntax, true);
    return "root ::= " + Literal("\"") + ' ' + root + ' ' + Literal("\"") +
           '\n' + rules_;
  }

 private:
  std::string Bytes(const std::string& text, bool replace) {
    if (replace) {
      for (const auto& [marker, source] : regexes_)
        if (marker == text) return Add(grammar::ParseEbnf(source), false);
    }
    auto json = EncodeCustomInput(text);
    return Literal(json.substr(1, json.size() - 2));
  }
  std::string Add(const grammar::Syntax& syntax, bool replace) {
    using E = grammar::Expression;
    if (syntax.definitions.size() > 8192 || syntax.nodes.size() > 65536)
      throw std::length_error("custom grammar node bound");
    const auto prefix = "q4t_g" + std::to_string(next_++) + '_';
    const auto expr = [&](int id) { return prefix + std::to_string(id); };
    for (size_t i = 0; i < syntax.nodes.size(); ++i) {
      auto& node = syntax.nodes[i];
      std::string body;
      switch (node.kind) {
        case E::kBytes:
          body = Bytes(node.text, replace);
          break;
        case E::kScalars:
          body = CharacterClass(node);
          break;
        case E::kCall:
          body = expr(syntax.definitions.at(node.text));
          break;
        case E::kChoice:
        case E::kSequence:
          for (auto child : node.children) {
            if (!body.empty()) body += node.kind == E::kChoice ? " | " : " ";
            body += expr(child);
          }
          if (body.empty()) body = "\"\"";
          break;
        case E::kRepeat:
          body = expr(node.children.front()) + '{' +
                 std::to_string(node.minimum) + ',' +
                 (node.maximum < 0 ? "" : std::to_string(node.maximum)) + '}';
          break;
      }
      rules_ += expr(i) + " ::= " + body + '\n';
      Bound(rules_.size());
    }
    return expr(syntax.root);
  }
  std::vector<std::pair<std::string, std::string>> regexes_;
  int next_ = 0;
  std::string rules_;
};

io::Json String(std::string value) {
  io::Json out;
  out.type = io::Json::Type::kString;
  out.str = std::move(value);
  return out;
}
void Expand(io::Json* node, int depth) {
  Require(depth < 32);
  if (node->GetString("type") == "json_schema") return;
  if (node->GetString("type") == "q4t_schema") {
    const bool completion_only = node->GetBool("completion_only");
    Require(!completion_only ||
            (!node->GetBool("strict") && !node->GetString("scope").empty()));
    OutputSchemaGraph graph;
    const auto status = graph.Init(
        *Field(*node, "schema"), node->GetBool("strict"), nullptr, "schema",
        completion_only ? OutputSchemaPurpose::kToolResult
                        : OutputSchemaPurpose::kGeneration);
    if (!status) {
      if (status.message().starts_with("schema_resource_exhausted:"))
        throw std::length_error("schema graph resource limit");
      throw std::runtime_error("invalid schema graph");
    }
    // Check client syntax before wrapping search expressions or simplifying
    // enum/optional branches. Keep generated-format failures on the worker
    // error path. The request handler never parses untrusted regexes.
    for (const auto* term : graph.Nodes()) {
      if (const auto* pattern = term->Find("pattern"))
        ValidateSchemaPattern(pattern->str);
    }
    if (completion_only) {
      // Its original schema remains mandatory in SchemaTokenGuard. This
      // lexical envelope admits additional keys and optional properties.
      const auto parsed = io::ParseJson(
          R"({"type":"json_schema","json_schema":{"type":"object",)"
          R"("additionalProperties":true},"any_order":false,)"
          R"("max_whitespace_cnt":16})",
          node);
      Require(parsed.ok());
      return;
    }
    const auto grammar = CompileOutputSchemaEbnf(
        graph, CompileSchemaStringSyntax, CheckSchemaString,
        node->GetBool("require_content"));
    node->object = {{"type", String("grammar")},
                    {"syntax", String("ebnf")},
                    {"grammar", String(grammar)}};
    return;
  }
  if (node->GetString("type") == "q4t_custom") {
    const auto syntax = node->GetString("syntax");
    const auto definition = node->GetString("definition");
    Require(syntax == "text" || syntax == "regex" || syntax == "lark");
    const auto lark =
        syntax == "lark" ? PrepareCustomLark(definition) : CustomLarkSource{};
    auto language =
        syntax == "text" ? grammar::ParseEbnf("root ::= [\\u0000-\\U0010ffff]*")
        : syntax == "regex" ? grammar::ParseEbnf(CustomRegexEbnf(definition))
                            : grammar::ParseLark(lark.text);
    const auto encoded = Encoder(lark.regexes).Encode(language);
    node->object = {{"type", String("grammar")},
                    {"syntax", String("ebnf")},
                    {"grammar", String(encoded)}};
    return;
  }
  for (auto& [key, value] : node->object) {
    (void)key;
    Expand(&value, depth + 1);
  }
  for (auto& value : node->array) Expand(&value, depth + 1);
}
}  // namespace
#endif

std::string ExpandCustomGrammarFormats(std::string_view structural_tag) {
  if (structural_tag.find("\"q4t_custom\"") == structural_tag.npos &&
      structural_tag.find("\"q4t_schema\"") == structural_tag.npos &&
      structural_tag.find("\"q4t_guard\"") == structural_tag.npos)
    return std::string(structural_tag);
#ifdef Q4T_ENABLE_XGRAMMAR
  io::Json value;
  Require(io::ParseJson(std::string(structural_tag), &value, true,
                        {64, 262144, 2 * 1024 * 1024, true, true})
              .ok());
  std::erase_if(value.object,
                [](const auto& member) { return member.first == "q4t_guard"; });
  Expand(&value, 0);
  auto result = OutputJson(value);
  Bound(result.size());
  return result;
#else
  throw std::runtime_error("custom grammar backend is not built");
#endif
}

std::string EncodeJsonStringGrammar(std::string_view ebnf) {
#ifdef Q4T_ENABLE_XGRAMMAR
  Bound(ebnf.size());
  return Encoder().Encode(grammar::ParseEbnf(ebnf));
#else
  (void)ebnf;
  throw std::runtime_error("schema grammar backend is not built");
#endif
}

}  // namespace q4t::server
