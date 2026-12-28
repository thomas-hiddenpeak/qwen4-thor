#include "program.h"

#include <algorithm>
#include <map>
#include <set>
#include <stdexcept>

#include "q4t/io/json.h"
#include "q4t/server/http_response.h"
#include "q4t/server/output_schema.h"

namespace q4t::server::grammar {
namespace {
using Json = io::Json;
using View = std::string_view;
using Words = std::vector<std::string>;
void Check(bool ok) {
  if (!ok) throw std::runtime_error("invalid structural output description");
}
void Limit(bool ok) {
  if (!ok) throw std::length_error("structural output format budget");
}
const Json& Field(const Json& parent, const char* key) {
  auto* value = parent.Find(key);
  Check(value != nullptr);
  return *value;
}
Words Strings(const Json* array) {
  Words result;
  if (array) {
    Check(array->IsArray());
    for (auto& value : array->array) {
      Check(value.IsString());
      result.push_back(value.str);
    }
  }
  return result;
}

// Prefix states track partial delimiters. A completed exclusion has no
// ordinary-text transition. Its structural alternative, if any, must match.
int Text(Builder& b, const Words& excludes, int after, bool json = false) {
  std::map<std::string, int> prefixes;
  prefixes[""] = b.Reserve();
  const int start = prefixes.at("");
  std::set<std::string> blocked;
  for (auto& word : excludes) {
    Check(!word.empty());
    Limit(word.size() <= 128);
    blocked.insert(word);
    for (size_t n = 1; n < word.size(); ++n) {
      auto [it, fresh] = prefixes.try_emplace(word.substr(0, n));
      if (fresh) it->second = b.Reserve();
      Limit(prefixes.size() <= 512);
    }
  }
  int exit = after;
  if (json) {
    exit = b.Byte('"', '"', after);
    int escape = b.Emit(
        ParseEbnf(R"ebnf(root ::= [\"\\/bfnrt] | "u" [0-9A-Fa-f]{4})ebnf"),
        start);
    exit = b.Fork(exit, b.Byte('\\', '\\', escape));
    exit = b.Fork(exit,
                  b.Emit(ParseEbnf(R"(root ::= [\u0080-\U0010ffff])"), start));
  }
  for (auto& [prefix, address] : prefixes) {
    int edges = exit;
    int low = 0, previous = -1;
    // JSON string bodies must use a Unicode scalar or an explicit escape.
    const int last = json ? 127 : 255;
    for (int byte = 0; byte <= last + 1; ++byte) {
      int target = -1;
      if (byte <= last &&
          !(json && (byte < 32 || byte == '"' || byte == '\\'))) {
        auto suffix = prefix + char(byte);
        while (!blocked.contains(suffix) && !prefixes.contains(suffix))
          suffix.erase(0, 1);
        if (!blocked.contains(suffix)) target = prefixes.at(suffix);
      }
      if (target != previous) {
        if (previous >= 0)
          edges = b.Fork(edges, b.Byte(low, byte - 1, previous));
        low = byte;
        previous = target;
      }
    }
    b.Bind(address, edges);
  }
  return json ? b.Byte('"', '"', start) : start;
}

// Handles the simple, ordered schema subset selected by PlanOutputConstraints.
// Advanced schemas use the same graph compiler and semantic guard as before.
class Schema {
 public:
  Schema(Builder& builder, const Json& format)
      : b_(builder), excludes_(Strings(format.Find("excludes"))) {
    auto whitespace = format.GetInt("max_whitespace_cnt", 16);
    Limit(whitespace >= 0 && whitespace <= 65536);
    space_ = Rule(R"([ \t\r\n]{0,)" + std::to_string(whitespace) + "}");
  }
  int Build(const Json& schema, bool xml, int after) {
    if (xml) {
      Check(schema.GetString("type") == "object");
      return Object(schema, true, after);
    }
    return b_.Jump(Value(schema, false), after);
  }

 private:
  int Rule(std::string source) {
    return b_.Emit(ParseEbnf("root ::= " + std::move(source)), 0);
  }
  int Ws(int after) { return b_.Jump(space_, after); }
  int Comma(int after) { return Ws(b_.Byte(',', ',', Ws(after))); }
  int Basic(const std::string& type) {
    if (auto found = basic_.find(type); found != basic_.end())
      return found->second;
    int start = b_.Reserve();
    basic_.emplace(type, start);
    int code;
    if (type == "string") {
      code = Text(b_, excludes_, 0, true);
    } else if (type == "xml") {
      code = Text(b_, excludes_, 0);
    } else if (type == "integer") {
      code = Rule(R"("0" | "-"? [1-9] [0-9]*)");
    } else if (type == "number") {
      code = Rule(
          R"("-"? ("0" | [1-9] [0-9]*) ("." [0-9]+)? ([eE] [+\-]? [0-9]+)?)");
    } else if (type == "boolean") {
      code = b_.Fork(b_.Literal("true", 0), b_.Literal("false", 0));
    } else if (type == "null") {
      code = b_.Literal("null", 0);
    } else if (type == "object" || type == "array") {
      bool object = type == "object";
      int element = Basic("any");
      if (object) {
        auto value = Ws(b_.Byte(':', ':', Ws(element)));
        element = b_.Jump(Basic("string"), value);
      }
      code = List(object, element, 0, -1);
    } else {
      Check(type == "any");
      code = -1;
      for (auto name :
           {"string", "number", "boolean", "null", "object", "array"})
        code = b_.Fork(code, Basic(name));
    }
    b_.Bind(start, code);
    return start;
  }
  int List(bool object, int item, int minimum, int maximum) {
    Limit(minimum >= 0 && minimum <= 64 && maximum <= 64 &&
          (maximum == -1 || maximum >= minimum));
    auto end = b_.Literal(object ? "}" : "]", 0);
    int tail = Ws(end);
    if (maximum < 0) {
      int loop = b_.Reserve();
      b_.Bind(loop, b_.Fork(tail, Comma(b_.Jump(item, loop))));
      tail = loop;
    }
    int required = std::max(1, minimum);
    int last = tail;
    for (int i = required; i < maximum; ++i)
      tail = b_.Fork(last, Comma(b_.Jump(item, tail)));
    for (int i = 1; i < required; ++i) tail = Comma(b_.Jump(item, tail));
    int body = maximum == 0 ? end : b_.Jump(item, tail);
    if (!minimum) body = b_.Fork(body, end);
    return b_.Literal(object ? "{" : "[", Ws(body));
  }
  int Object(const Json& schema, bool xml, int after) {
    const auto& props = Field(schema, "properties");
    Check(props.IsObject() && !schema.GetBool("additionalProperties"));
    auto required = Strings(schema.Find("required"));
    int end = xml ? after : b_.Byte('}', '}', after);
    // "first" and "rest" distinguish whether a comma is needed. Optional
    // fields share both suffixes instead of expanding subsets of keys.
    int first = end, rest = Ws(end);
    for (auto i = props.object.rbegin(); i != props.object.rend(); ++i) {
      const auto& [name, property] = *i;
      bool mandatory =
          std::find(required.begin(), required.end(), name) != required.end();
      int value = Value(property, xml);
      int field;
      if (xml) {
        int close = b_.Literal("</parameter>", rest);
        bool raw =
            property.GetString("type") == "string" && !property.Has("enum");
        int inside =
            raw ? b_.Jump(value, close) : Ws(b_.Jump(value, Ws(close)));
        field = b_.Literal("<parameter=" + name + ">", inside);
      } else {
        int inside = Ws(b_.Byte(':', ':', Ws(b_.Jump(value, rest))));
        field = b_.Literal("\"" + detail::JsonEscape(name) + "\"", inside);
      }
      int more = xml ? Ws(field) : Comma(field);
      first = mandatory ? field : b_.Fork(field, first);
      rest = mandatory ? more : b_.Fork(more, rest);
    }
    return xml ? Ws(first) : b_.Byte('{', '{', Ws(first));
  }
  int Value(const Json& schema, bool xml) {
    int alternatives = -1;
    if (auto* choices = schema.GetArray("enum")) {
      for (auto& value : choices->array)
        alternatives = b_.Fork(
            alternatives,
            b_.Literal(xml && value.IsString() ? value.str : OutputJson(value),
                       0));
    } else {
      const auto& type = Field(schema, "type");
      auto types = type.IsArray() ? Strings(&type) : Words{type.str};
      for (auto& name : types) {
        int item;
        if (name == "object" && !schema.GetBool("additionalProperties")) {
          item = Object(schema, false, 0);
        } else if (name == "array" && schema.Has("items")) {
          item =
              List(false, Value(Field(schema, "items"), false),
                   schema.GetInt("minItems", 0), schema.GetInt("maxItems", -1));
        } else {
          item = Basic(xml && name == "string" ? "xml" : name);
        }
        alternatives = b_.Fork(alternatives, item);
      }
    }
    Check(alternatives >= 0);
    return alternatives;
  }
  Builder& b_;
  Words excludes_;
  std::map<std::string, int> basic_;
  int space_;
};

class Format {
 public:
  Compiled Build(const Json& tag) {
    Check(tag.GetString("type") == "structural_tag");
    return b_.Finish(Visit(Field(tag, "format"), 0));
  }

 private:
  int Tags(const Json& node, bool triggered, int after) {
    auto& tags = Field(node, "tags");
    Check(tags.IsArray() && !tags.array.empty());
    bool single = node.GetBool("stop_after_first");
    int again = single ? after : b_.Reserve();
    int choices = -1;
    for (auto& tag : tags.array) {
      Check(tag.GetString("type") == "tag");
      choices = b_.Fork(choices, Visit(tag, again));
    }
    if (triggered) {
      auto excluded = Strings(node.Find("excludes"));
      auto triggers = Strings(node.Find("triggers"));
      excluded.insert(excluded.end(), triggers.begin(), triggers.end());
      int text = Text(b_, excluded, b_.Fork(choices, after));
      if (!single) b_.Bind(again, text);
      return node.GetBool("at_least_one") ? Text(b_, excluded, choices) : text;
    }
    if (!single)
      b_.Bind(again,
              b_.Fork(after, b_.Literal(node.GetString("separator"), choices)));
    return node.GetBool("at_least_one") ? choices : b_.Fork(choices, after);
  }
  int Visit(const Json& node, int after) {
    auto type = node.GetString("type");
    if (type == "sequence" || type == "or") {
      auto& list = Field(node, "elements");
      Check(list.IsArray() && !list.array.empty());
      int head = type == "or" ? -1 : after;
      for (auto i = list.array.rbegin(); i != list.array.rend(); ++i)
        head = type == "or" ? b_.Fork(head, Visit(*i, after)) : Visit(*i, head);
      return head;
    }
    if (type == "tag") {
      auto end = b_.Literal(node.GetString("end"), after);
      return b_.Literal(node.GetString("begin"),
                        Visit(Field(node, "content"), end));
    }
    if (type == "tags_with_separator" || type == "triggered_tags")
      return Tags(node, type == "triggered_tags", after);
    if (type == "any_text")
      return Text(b_, Strings(node.Find("excludes")), after);
    if (type == "grammar")
      return b_.Emit(ParseEbnf(node.GetString("grammar")), after);
    if (type == "json_schema")
      return Schema(b_, node).Build(Field(node, "json_schema"),
                                    node.GetString("style") == "qwen_xml",
                                    after);
    throw std::runtime_error("unknown structural output format");
  }
  Builder b_;
};
}  // namespace

Compiled CompileFormat(View text) {
  Json document;
  Check(io::ParseJson(std::string(text), &document, true,
                      {64, 262144, 2 * 1024 * 1024, true, true})
            .ok());
  return Format().Build(document);
}
}  // namespace q4t::server::grammar
