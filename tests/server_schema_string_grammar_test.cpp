#include "../src/server/schema_string_grammar.h"

#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <tuple>

#include "../src/server/grammar/grammar.h"

#include "../src/server/schema_string.h"
#include "q4t/server/custom_tools.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using q4t::io::Json;
Json Parse(const std::string& text) {
  Json value;
  const auto status = q4t::io::ParseJson(text, &value, true);
  if (!status) throw std::runtime_error(status.message());
  return value;
}
const std::vector<std::string>& Vocabulary() {
  static const auto tokens = [] {
    std::vector<std::string> result(257);
    for (int c = 0; c < 256; ++c) result[c + 1] = char(c);
    return result;
  }();
  return tokens;
}
bool Corpus(const std::string& format) {
  const auto schema =
      Parse("{\"type\":\"string\",\"format\":\"" + format + "\"}");
  const auto language = CompileSchemaStringSyntax({&schema});
  const auto grammar = grammar::CompileEbnf(language);
  const auto path = std::filesystem::path(__FILE__).parent_path() /
                    "fixtures/schema_formats" / (format + ".json");
  std::ifstream file(path);
  Q4T_CHECK(file.good());
  const auto corpus =
      Parse(std::string(std::istreambuf_iterator<char>(file), {}));
  size_t checked = 0;
  for (const auto& group : corpus.array) {
    for (const auto& test : group.GetArray("tests")->array) {
      const auto* data = test.Find("data");
      if (!data->IsString()) continue;
      ++checked;
      grammar::Matcher matcher(grammar, Vocabulary(), {0});
      const bool syntax = matcher.AcceptString(EncodeCustomInput(data->str)) &&
                          matcher.AcceptToken(0) && matcher.IsTerminated();
      // Syntax can be broader for native IDNA/timezone constraints, but every
      // valid value must remain generatable and combined checks must agree.
      const bool accepted = syntax && SchemaFormatValid(format, data->str);
      if (accepted != test.GetBool("valid")) {
        std::fprintf(stderr, "%s: %s (syntax=%d)\n", format.c_str(),
                     test.GetString("description").c_str(), syntax);
        return false;
      }
    }
  }
  Q4T_CHECK(checked > 10);
  return true;
}
}  // namespace

Q4T_TEST(schema_string_syntax_date_and_datetime_external_corpus) {
  return Corpus("date") && Corpus("date-time");
}
Q4T_TEST(schema_string_syntax_time_and_duration_external_corpus) {
  return Corpus("time") && Corpus("duration");
}
Q4T_TEST(schema_string_syntax_ip_external_corpus) {
  return Corpus("ipv4") && Corpus("ipv6");
}
Q4T_TEST(schema_string_syntax_hostname_email_uuid_external_corpus) {
  return Corpus("hostname") && Corpus("email") && Corpus("uuid");
}
Q4T_TEST(schema_string_syntax_intersects_formats_patterns_and_lengths) {
  const auto one =
      Parse(R"({"type":"string","format":"date","pattern":"^2024-"})");
  const auto two = Parse(
      R"({"type":"string","minLength":10,"maxLength":10,"pattern":"-02-"})");
  const auto language = CompileSchemaStringSyntax({&one, &two});
  const auto grammar = grammar::CompileEbnf(language);
  for (const auto& [value, valid] :
       std::vector<std::pair<std::string, bool>>{{"2024-02-29", true},
                                                 {"2023-02-28", false},
                                                 {"2024-03-01", false},
                                                 {"2024-02-30", false},
                                                 {"2024-02-2", false}}) {
    grammar::Matcher matcher(grammar, Vocabulary(), {0});
    const bool accepted = matcher.AcceptString(EncodeCustomInput(value)) &&
                          matcher.AcceptToken(0) && matcher.IsTerminated();
    Q4T_CHECK(accepted == valid);
  }
  return true;
}

Q4T_TEST(schema_string_syntax_counted_length_unicode_and_escape_boundaries) {
  const auto one = Parse(R"({"type":"string","minLength":1,"maxLength":300})");
  const auto two = Parse(R"({"type":"string","maxLength":256})");
  const auto language = CompileSchemaStringSyntax({&one, &two});
  const auto grammar = grammar::CompileEbnf(language);
  const std::string scalar_cases[] = {"x", "中", "🚀", "\n", "\"", "\\", "<"};
  for (const auto& scalar : scalar_cases) {
    for (const auto count : {0, 1, 255, 256, 257, 300}) {
      std::string text;
      for (int i = 0; i < count; ++i) text += scalar;
      grammar::Matcher matcher(grammar, Vocabulary(), {0});
      const auto encoded = EncodeCustomInput(text);
      // Feed individual bytes: partial UTF-8 and multi-byte JSON escapes must
      // count as one decoded scalar, never as several length-counter units.
      bool accepted = true;
      for (const unsigned char c : encoded) {
        if (!matcher.AcceptToken(c + 1)) {
          accepted = false;
          break;
        }
      }
      accepted = accepted && matcher.AcceptToken(0) && matcher.IsTerminated();
      Q4T_CHECK(accepted == (count >= 1 && count <= 256));
    }
  }
  const auto empty = Parse(R"({"type":"string","maxLength":0})");
  const auto empty_grammar = grammar::CompileEbnf(CompileSchemaStringSyntax({&empty}));
  grammar::Matcher matcher(empty_grammar, Vocabulary(), {0});
  Q4T_CHECK(matcher.AcceptString("\"\"") && matcher.AcceptToken(0));
  return true;
}

Q4T_TEST(schema_string_syntax_large_length_compact_exact_boundaries) {
  const auto schema =
      Parse(R"({"type":"string","minLength":1,"maxLength":65536})");
  const auto language = CompileSchemaStringSyntax({&schema});
  Q4T_CHECK(language.size() < 32768);
  const auto grammar = grammar::CompileEbnf(language);
  for (const auto count : {0, 1, 65535, 65536, 65537}) {
    for (const std::string scalar : {"a", "中", "🚀", "\n", "\""}) {
      std::string text;
      for (int i = 0; i < count; ++i) text += scalar;
      grammar::Matcher matcher(grammar, Vocabulary(), {0});
      const bool accepted = matcher.AcceptString(EncodeCustomInput(text)) &&
                            matcher.AcceptToken(0) && matcher.IsTerminated();
      Q4T_CHECK(accepted == (count >= 1 && count <= 65536));
    }
  }
  return true;
}

Q4T_TEST(schema_string_syntax_large_lower_and_interval_bounds) {
  const std::pair<int, int> bounds[] = {
      {4095, 4097}, {65536, 65536}, {1025, -1}, {0, 65536}};
  for (const auto& [minimum, maximum] : bounds) {
    const auto schema = Parse(
        "{\"type\":\"string\",\"minLength\":" + std::to_string(minimum) +
        (maximum < 0 ? "" : ",\"maxLength\":" + std::to_string(maximum)) + '}');
    const auto language = CompileSchemaStringSyntax({&schema});
    Q4T_CHECK(language.size() < 32768);
    const auto grammar =
        grammar::CompileEbnf(language);
    for (const int count :
         {0, minimum - 1, minimum, minimum + 1, maximum, maximum + 1}) {
      if (count < 0) continue;
      grammar::Matcher matcher(grammar, Vocabulary(), {0});
      const bool accepted =
          matcher.AcceptString(EncodeCustomInput(std::string(count, '<'))) &&
          matcher.AcceptToken(0) && matcher.IsTerminated();
      Q4T_CHECK(accepted ==
                (count >= minimum && (maximum < 0 || count <= maximum)));
    }
  }
  return true;
}

Q4T_TEST(schema_string_search_terminates_only_actual_line_comments) {
  for (const auto& [pattern, good, bad] :
       std::vector<std::tuple<std::string, std::string, std::string>>{
           {"(?x)a{2} ? #note #中文", "baab", "b"},
           {"(?x)a #", "ba", "b"},
           {"(?x)a #line\nb", "abc", "a"},
           {R"((?x)\#)", "a#", "a"},
           {"a#note", "a#note", "a"},
           {"(?x:a)(?-x:#)", "a#", "a"},
           {"[a#]", "#", "b"}}) {
    const auto schema = Parse(R"({"type":"string","pattern":)" +
                              EncodeCustomInput(pattern) + "}");
    const auto syntax = CompileSchemaStringSyntax({&schema});
    const auto grammar =
        grammar::CompileEbnf(syntax);
    for (const auto& sample : {good, bad}) {
      grammar::Matcher matcher(grammar, Vocabulary(), {0});
      bool compiled = matcher.AcceptString(EncodeCustomInput(sample)) &&
                      matcher.AcceptToken(0) && matcher.IsTerminated();
      size_t work = 100000;
      bool accepted = false;
      Q4T_CHECK(CheckSchemaString(schema, sample, &work, &accepted));
      Q4T_CHECK(accepted == (sample == good) && compiled == accepted);
    }
  }
  return true;
}
