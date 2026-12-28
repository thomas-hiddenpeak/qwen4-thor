#include "../src/server/custom_regex.h"
#include "../src/server/schema_number_grammar.h"

#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

#include "../src/server/grammar/grammar.h"

#include "q4t/io/json.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
q4t::io::Json Parse(const std::string& text) {
  q4t::io::Json value;
  if (!q4t::io::ParseJson(text, &value, true))
    throw std::runtime_error("invalid schema language fixture");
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
grammar::Compiled Compile(const std::string& ebnf) {
  return grammar::CompileEbnf(ebnf);
}
bool Accepts(const grammar::Compiled& compiled,
             const std::string& text) {
  grammar::Matcher matcher(compiled, Vocabulary(), {0});
  return matcher.AcceptString(text) && matcher.AcceptToken(0) &&
         matcher.IsTerminated();
}
bool Language(const std::string& ebnf, const std::vector<std::string>& yes,
              const std::vector<std::string>& no) {
  const auto compiled = Compile(ebnf);
  for (const auto& text : yes) {
    if (!Accepts(compiled, text)) {
      std::fprintf(stderr, "expected accept: %s\n", text.c_str());
      return false;
    }
  }
  for (const auto& text : no) {
    if (Accepts(compiled, text)) {
      std::fprintf(stderr, "expected reject: %s\n", text.c_str());
      return false;
    }
  }
  return true;
}
}  // namespace

Q4T_TEST(schema_language_intersection_search_length_and_assertions) {
  Q4T_CHECK(
      Language(SchemaRegexEbnf({R"((?s:.*)(?:a\bb)(?s:.*))", R"((?s:.{1,8}))"}),
               {}, {"ab", "a b", ""}));
  Q4T_CHECK(Language(
      SchemaRegexEbnf({R"((?s:.*)(?:\b中国\b)(?s:.*))", R"((?s:.{2,4}))"}),
      {"中国", " 中国 ", "中国!", "\n中国"},
      {"x中国", "中国人", " 中国 !", ""}));
  Q4T_CHECK(Language(SchemaRegexEbnf({R"((?m:^a$)\n(?m:^b$))", R"((?s:.{3}))"}),
                     {"a\nb"}, {"a\r\nb", "a\nb\n", "ab"}));
  return true;
}

Q4T_TEST(schema_language_matcher_unicode_fullmatch_and_work_bound) {
  const auto pattern = R"((?s:.*)(?:\b中国\b)(?s:.*))";
  for (const auto& [text, expected] :
       std::vector<std::pair<std::string, bool>>{{"中国", true},
                                                 {"中", false},
                                                 {"中国!", true},
                                                 {" 中国产", false},
                                                 {"😀中国\n", true}}) {
    size_t work = 1000000;
    Q4T_CHECK(SchemaRegexMatches(pattern, text, &work) == expected);
  }
  size_t work = 0;
  bool exhausted = false;
  try {
    (void)SchemaRegexMatches(".*", "text", &work);
  } catch (const std::length_error&) {
    exhausted = true;
  }
  Q4T_CHECK(exhausted);
  return true;
}

Q4T_TEST(schema_language_counted_chains_preserve_holes_and_dead_prefixes) {
  Q4T_CHECK(Language(
      SchemaRegexEbnf({R"((?s:.*)(?:^[a-z]+$)(?s:.*))", R"((?s:.{1,256}))"}),
      {"a", "hello", std::string(256, 'z')},
      {"", "A", "a\n", std::string(257, 'z')}));
  Q4T_CHECK(Language(SchemaRegexEbnf(
      {R"((?s:.*)(?:^(?:a{1,3}|a{7,8})$)(?s:.*))", R"((?s:.{1,256}))"}),
      {"a", "aaa", "aaaaaaa", "aaaaaaaa"},
      {"", "aaaa", "aaaaa", "aaaaaa", "aaaaaaaaa"}));
  const auto grammar = Compile(SchemaRegexEbnf(
      {R"((?s:.*)(?:^[^\n]*$)(?s:.*))", R"((?s:.{1,256}))"}));
  grammar::Matcher matcher(grammar, Vocabulary(), {0});
  Q4T_CHECK(matcher.AcceptString("title"));
  Q4T_CHECK(!matcher.AcceptString("\n"));
  Q4T_CHECK(matcher.AcceptToken(0));
  return true;
}

Q4T_TEST(schema_language_single_pattern_rejects_impossible_prefixes) {
  // A schema with only pattern has no length/format intersection. Search
  // wrapping must not leave a prefix that can never satisfy its anchors.
  const auto grammar = Compile(SchemaRegexEbnf(
      {R"((?s:.*)(?:^(left_to_right|right_to_left|up|down|stationary)$)(?s:.*))"}));
  const std::vector<std::string> words{
      "left_to_right", "right_to_left", "up", "down", "stationary"};
  for (const auto& prefix : std::vector<std::string>{
           "", "l", "left_", "right", "rightward", "right_to_left", "up",
           "upward", "down", "stationary", "stationary\n", " x", "\n"}) {
    bool expected = false;
    for (const auto& word : words) expected |= word.starts_with(prefix);
    grammar::Matcher matcher(grammar, Vocabulary(), {0});
    Q4T_CHECK(matcher.AcceptString(prefix) == expected);
  }
  const auto bounded = Compile(SchemaRegexEbnf(
      {R"((?s:.*)(?:^[^\n]*$)(?s:.*))"}));
  grammar::Matcher matcher(bounded, Vocabulary(), {0});
  Q4T_CHECK(matcher.AcceptString("title"));
  Q4T_CHECK(!matcher.AcceptString("\n"));
  Q4T_CHECK(matcher.AcceptToken(0));
  return true;
}

Q4T_TEST(schema_language_number_exact_range_and_multiple) {
  std::fprintf(stderr, "numeric case: positive tenths\n");
  Q4T_CHECK(Language(
      SchemaNumberGrammar(Parse(R"({"minimum":0.1,"exclusiveMaximum":0.4,
                                    "multipleOf":0.1})"),
                          false),
      {"0.1", "0.10", "0.2", "0.3", "0.3000"},
      {"0", "0.4", "0.399", "0.30000000000000004", "-0.1"}));
  std::fprintf(stderr, "numeric case: signed quarters\n");
  Q4T_CHECK(Language(
      SchemaNumberGrammar(Parse(R"({"exclusiveMinimum":-1.25,"maximum":1.5,
                                    "multipleOf":0.25})"),
                          false),
      {"-1", "-0.25", "0", "0.25", "1.50"},
      {"-1.25", "-1.2501", "0.3", "1.50001", "2"}));
  std::fprintf(stderr, "numeric case: exact large integer\n");
  Q4T_CHECK(Language(SchemaNumberGrammar(Parse(R"({"minimum":9007199254740992,
                                    "maximum":9007199254740994,
                                    "multipleOf":3})"),
                                         true),
                     {"9007199254740993"},
                     {"9007199254740992", "9007199254740994"}));
  return true;
}

Q4T_TEST(schema_language_number_fractional_bounds_are_not_rounded) {
  Q4T_CHECK(
      Language(SchemaNumberGrammar(
                   Parse(R"({"minimum":0.0012,"maximum":0.0013})"), false),
               {"0.0012", "0.00120", "0.001201", "0.00129", "0.0013"},
               {"0", "0.001", "0.00119", "0.001301", "0.01"}));
  Q4T_CHECK(Language(SchemaNumberGrammar(Parse(R"({"exclusiveMinimum":-0.0013,
                                    "exclusiveMaximum":-0.0012})"),
                                         false),
                     {"-0.001201", "-0.00129"},
                     {"-0.0012", "-0.0013", "-0.001", "0", "0.00121"}));
  return true;
}

Q4T_TEST(schema_language_number_scaled_modulo_integer_oracle) {
  for (const auto& [step, scale] : std::vector<std::pair<std::string, int>>{
           {"3", 3}, {"30", 30}, {"0.3", 3}}) {
    const auto compiled = Compile(SchemaNumberGrammar(
        Parse("{\"multipleOf\":" + step + '}'), step != "0.3"));
    for (int value = -40; value <= 40; ++value) {
      const auto text = std::to_string(value);
      const bool expected =
          step == "0.3" ? (value * 10) % scale == 0 : value % scale == 0;
      Q4T_CHECK(Accepts(compiled, text) == expected);
    }
  }
  Q4T_CHECK(Language(SchemaNumberGrammar(Parse(R"({"multipleOf":300})"), false),
                     {"0", "-0", "300", "-600.00", "3000.0"},
                     {"3", "30", "330", "300.01", "0.3"}));
  return true;
}

Q4T_TEST(schema_language_number_integer_bounds_and_empty_range) {
  Q4T_CHECK(
      Language(SchemaNumberGrammar(
                   Parse(R"({"minimum":-1.5,"exclusiveMaximum":2})"), true),
               {"-1", "0", "1"}, {"-2", "2", "1.0", "-1.5"}));
  Q4T_CHECK(
      Language(SchemaNumberGrammar(Parse(R"({"minimum":1,"exclusiveMinimum":2,
                                    "maximum":3,"exclusiveMaximum":2})"),
                                   true),
               {}, {"0", "1", "2", "3", ""}));
  return true;
}

Q4T_TEST(schema_language_invalid_and_capacity_errors_are_distinct) {
  bool invalid = false, capacity = false;
  try {
    (void)SchemaRegexEbnf({"[broken"});
  } catch (const std::length_error&) {
    return false;
  } catch (const std::runtime_error&) {
    invalid = true;
  }
  try {
    (void)SchemaRegexEbnf({"a{1000000}"});
  } catch (const std::length_error&) {
    capacity = true;
  }
  Q4T_CHECK(invalid && capacity);
  return true;
}

Q4T_TEST(schema_language_native_regex_unicode_tables_and_class_algebra) {
  for (const auto& [pattern, yes, no] :
       std::vector<std::tuple<std::string, std::string, std::string>>{
           {R"((?i:[a-z--[aeiou]]))", "K", "A"},
           {R"((?i:Σ))", "ς", "S"},
           {R"((?i-u:k))", "K", "K"},
           {R"(\p{Assigned})", "\xee\x80\x80", "\xcd\xb8"},
           {R"(\p{Age=1.1})", "a", "😀"},
           {R"(\p{Script_Extensions=Hira})", "ー", "漢"},
           {R"(\p{Is_Greek})", "Ω", "O"},
           {R"([\p{sc=Han}&&\pL])", "字", "。"},
           {R"([a-c~~b-d])", "d", "b"},
           {R"((?x)( ?: a ) ( ?P<名字> 字 ))", "a字", "a 字"},
           {"(?x)( # note\n ?: a )", "a", "b"},
           {R"((?mR:^ab$\r\n^cd$))", "ab\r\ncd", "ab\ncd"},
           {R"(\b{start-half}字\b{end-half})", "字", "!"},
           // 0.8.8 accepts != as a separator. Only uppercase P negates.
           {R"(\p{gc!=L})", "a", "1"},
           {R"(\P{gc!=L})", "1", "a"}}) {
    size_t work = 100000;
    Q4T_CHECK(SchemaRegexMatches(pattern, yes, &work));
    Q4T_CHECK(!SchemaRegexMatches(pattern, no, &work));
  }
  return true;
}

Q4T_TEST(schema_language_native_regex_invalid_names_escapes_and_encoding) {
  for (const auto& pattern : std::vector<std::string>{
           R"(\p{@word})", R"(\p{is_@digit})", R"(\P{@space})",
           R"(\p{gc=Any=ASCII})", R"((?-u:\x80))", R"((?-u:[\D&&a]))",
           R"((?<名>a)(?<名>b))", R"((?i-i:a))", R"((?=a))", R"((a)\1)",
           R"(\x{d800})", R"(a{4294967296})", "\xc0\x80", "\xed\xa0\x80",
           "\xf4\x90\x80\x80", "\xe2\x82"}) {
    bool invalid = false;
    try {
      (void)CustomRegexEbnf(pattern);
    } catch (const std::runtime_error&) {
      invalid = true;
    }
    Q4T_CHECK(invalid);
  }
  size_t work = 42;
  try {
    (void)SchemaRegexMatches(".", "\xc1\xbf", &work);
    return false;
  } catch (const std::runtime_error&) {
    Q4T_CHECK(work == 42);
  }
  return true;
}

Q4T_TEST(schema_language_native_regex_depth_work_and_byte_limits) {
  size_t work = 13;
  Q4T_CHECK(SchemaRegexMatches("^a$", "a", &work));
  Q4T_CHECK(work == 0);
  auto nested = [](size_t depth) {
    return std::string(depth, '(') + "a" + std::string(depth, ')');
  };
  Q4T_CHECK(!CustomRegexEbnf(nested(64)).empty());
  try {
    (void)CustomRegexEbnf(nested(65));
    return false;
  } catch (const std::runtime_error&) {
  }
  Q4T_CHECK(!SchemaRegexEbnf({nested(512)}).empty());
  for (const auto& patterns : std::vector<std::vector<std::string>>{
           {nested(513)},
           {std::string(16385, 'a')},
           {"a{4095}"},
           std::vector<std::string>(65, "a")}) {
    try {
      (void)SchemaRegexEbnf(patterns);
      return false;
    } catch (const std::length_error&) {
    }
  }
  return true;
}

Q4T_TEST(schema_language_native_regex_counted_suffix_and_scalar_cuts) {
  for (const auto& pattern : {"(?x:a{2} ?)", "(?x:a{2} #note\n ?)"}) {
    size_t work = 10000;
    Q4T_CHECK(SchemaRegexMatches(pattern, "aa", &work));
    Q4T_CHECK(!SchemaRegexMatches(pattern, "", &work));
    Q4T_CHECK(CustomRegexEbnf(pattern) == CustomRegexEbnf("a{2}"));
  }
  size_t work = 10000;
  Q4T_CHECK(SchemaRegexMatches("(?x:a+ ?)", "", &work));
  for (const std::string op : {"--", "~~"}) {
    const auto prefix = R"([\x{D7FF}-\x{E000})" + op;
    Q4T_CHECK(CustomRegexEbnf(prefix + R"(\x{D7FF}])") ==
              CustomRegexEbnf(R"(\x{E000})"));
    Q4T_CHECK(CustomRegexEbnf(prefix + R"(\x{E000}])") ==
              CustomRegexEbnf(R"(\x{D7FF})"));
    Q4T_CHECK(CustomRegexEbnf(prefix + R"([\x{D7FF}\x{E000}]])") ==
              CustomRegexEbnf("[a--a]"));
  }
  return true;
}

Q4T_TEST(schema_language_negation_never_restores_excluded_scalars) {
  const std::string lower = "\xed\x9f\xbf", upper = "\xee\x80\x80";
  size_t work = 10000;
  for (const auto& pattern : {R"([^\x{D7FF}\x{E000}])",
                              R"([^\x{D7FF}-\x{E000}])"}) {
    Q4T_CHECK(!SchemaRegexMatches(pattern, lower, &work));
    Q4T_CHECK(!SchemaRegexMatches(pattern, upper, &work));
    Q4T_CHECK(SchemaRegexMatches(pattern, "\xed\x9f\xbe", &work));
    Q4T_CHECK(SchemaRegexMatches(pattern, "\xee\x80\x81", &work));
    Q4T_CHECK(CustomRegexEbnf(pattern) ==
              CustomRegexEbnf(R"([^\x{D7FF}-\x{E000}])"));
  }
  return true;
}

Q4T_TEST(native_grammar_recursive_token_mask_matches_committed_step) {
  // On Thor "(())" is a single "(" token followed by the token "())".
  const std::vector<std::string> tokens{"", "(", "())", "))", ")", "())x",
                                        "", "()"};
  auto program = Compile(R"ebnf(root ::= "(" root ")" | "")ebnf");
  grammar::Matcher matcher(program, tokens, {0});
  std::vector<int32_t> mask(2, -1);
  matcher.Fill(mask);
  Q4T_CHECK(mask[0] == 0x83 && mask[1] == 0);
  Q4T_CHECK(matcher.AcceptToken(1));
  matcher.Fill(mask);
  Q4T_CHECK(mask[0] == 0x96 && mask[1] == 0);
  Q4T_CHECK(!matcher.AcceptToken(0) && !matcher.AcceptToken(5));
  Q4T_CHECK(!matcher.AcceptToken(6) && !matcher.AcceptToken(8));
  Q4T_CHECK(!matcher.IsTerminated());
  std::vector<int32_t> retry(2);
  matcher.Fill(retry);
  Q4T_CHECK(mask == retry && matcher.AcceptToken(2));
  matcher.Fill(mask);
  Q4T_CHECK(mask[0] == 1 && mask[1] == 0 && matcher.AcceptToken(0));
  Q4T_CHECK(matcher.IsTerminated() && !matcher.AcceptToken(0));
  return true;
}

Q4T_TEST(native_grammar_utf8_split_boundaries_and_multiple_stops) {
  const std::vector<std::string> tokens{
      "", "\xf0", "\x9f", "\x99\x82", "\x80", "\xc0", "\xed\xa0\x80",
      "🙂", "\xf4\x90\x80\x80", "stop", "🙂x"};
  auto program = Compile(R"(root ::= [\U0001f600-\U0001f64f])");
  grammar::Matcher matcher(program, tokens, {0, 9});
  std::vector<int32_t> mask(1);
  matcher.Fill(mask);
  Q4T_CHECK(mask[0] == 0x82);
  Q4T_CHECK(matcher.AcceptToken(1));
  matcher.Fill(mask);
  Q4T_CHECK(mask[0] == 4 && !matcher.AcceptToken(4));
  Q4T_CHECK(matcher.AcceptToken(2));
  matcher.Fill(mask);
  Q4T_CHECK(mask[0] == 8 && matcher.AcceptToken(3));
  matcher.Fill(mask);
  Q4T_CHECK(mask[0] == 0x201 && matcher.AcceptToken(9));
  return true;
}

Q4T_TEST(native_grammar_left_recursion_and_nullable_alternatives) {
  Q4T_CHECK(Language(
      "root ::= expr\nexpr ::= expr \"+\" atom | atom\n"
      "atom ::= \"(\" expr \")\" | [a-z]\n",
      {"a", "a+b+c", "((a+b)+c)", "x+(y+z)"},
      {"", "+", "a+", "(b", "c)", "a++b"}));
  Q4T_CHECK(Language(
      "root ::= prefix prefix \"x\"\nprefix ::= \"\" | prefix \"z\"\n",
      {"x", "zx", "zzzx"}, {"", "xz", "z", "zzxy"}));
  return true;
}

Q4T_TEST(native_grammar_bad_definitions_and_depth_are_bounded) {
  for (auto source : {"root ::= missing", "root ::= [z-a]",
                      "root ::= [a]{3,2}", "root ::= \"x\"\nroot ::= \"y\"",
                      "name ::= \"only\"", "root ::= (\"x\"",
                      "root ::= [\\U00110000]"}) {
    bool rejected = false;
    try {
      Compile(source);
    } catch (const std::runtime_error&) {
      rejected = true;
    }
    Q4T_CHECK(rejected);
  }
  bool bounded = false;
  try {
    Compile("root ::= " + std::string(129, '(') + "\"\"" +
            std::string(129, ')'));
  } catch (const std::length_error&) {
    bounded = true;
  }
  Q4T_CHECK(bounded);
  return true;
}
