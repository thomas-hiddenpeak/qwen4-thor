// C++ adaptation of the default NLTK 3.9.2 Porter stemmer.
// Apache-2.0. See third_party/licenses/nltk-porter for authors and terms.
// The grader passes lowercase Unicode scalars, never UTF-8 byte positions.
#include "eval_meteor.h"

#include <utility>

namespace q4t::server::meteor {
namespace {
using Word = std::u32string_view;
using Rule = std::pair<Word, Word>;
struct Pattern {
  int measure = 0;
  bool vowel = false;
  bool consonant = false;
  bool cvc = false;
};
Pattern Inspect(Word word) {
  Pattern p;
  unsigned tail = 0;
  for (const auto c : word) {
    bool consonant = Word(U"aeiou").find(c) == Word::npos;
    if (c == U'y') consonant = !p.consonant;
    if (p.vowel && !p.consonant && consonant) ++p.measure;
    p.vowel |= !consonant;
    p.consonant = consonant;
    tail = (tail << 1) | consonant;
  }
  p.cvc = (word.size() == 2 && (tail & 3) == 1) ||
          (word.size() >= 3 && (tail & 7) == 5 &&
           Word(U"wxy").find(word.back()) == Word::npos);
  return p;
}

void Step1b(std::u32string& w) {
  if (w.ends_with(U"ied")) {
    w.erase(w.size() - (w.size() == 4 ? 1 : 2));
    return;
  }
  if (w.ends_with(U"eed")) {
    if (Inspect(Word(w).substr(0, w.size() - 3)).measure) w.pop_back();
    return;
  }
  for (Word suffix : {U"ed", U"ing"}) {
    if (!w.ends_with(suffix)) continue;
    const auto n = w.size() - suffix.size();
    const auto pattern = Inspect(Word(w).substr(0, n));
    if (!pattern.vowel) return;
    w.erase(n);
    if (w.ends_with(U"at") || w.ends_with(U"bl") || w.ends_with(U"iz")) {
      w += U'e';
    } else if (n > 1 && w[n - 2] == w.back() && pattern.consonant) {
      if (Word(U"lsz").find(w.back()) == Word::npos) w.pop_back();
    } else if (w.ends_with(U"*d")) {
      // NLTK also tries the double-consonant marker as a literal suffix.
      // Its replacement is the last character of the intermediate word.
      w.erase(n - 2, 1);
    } else if (pattern.measure == 1 && pattern.cvc) {
      w += U'e';
    }
    return;
  }
}

void Apply(std::u32string& w, std::initializer_list<Rule> rules) {
  for (auto [ending, replacement] : rules) {
    if (!w.ends_with(ending)) continue;
    const auto cut = w.size() - ending.size();
    const auto length = cut + (ending == U"logi");
    if (Inspect(Word(w).substr(0, length)).measure)
      w.replace(cut, ending.size(), replacement);
    return;
  }
}
}  // namespace

std::u32string Stem(std::u32string w) {
  constexpr Rule irregular[] = {
      {U"sky", U"sky"},          {U"skies", U"sky"},
      {U"dying", U"die"},        {U"lying", U"lie"},
      {U"tying", U"tie"},        {U"news", U"news"},
      {U"innings", U"inning"},   {U"inning", U"inning"},
      {U"outings", U"outing"},   {U"outing", U"outing"},
      {U"cannings", U"canning"}, {U"canning", U"canning"},
      {U"howe", U"howe"},        {U"proceed", U"proceed"},
      {U"exceed", U"exceed"},    {U"succeed", U"succeed"}};
  if (w.size() <= 2) return w;
  for (auto [word, stem] : irregular)
    if (w == word) return std::u32string(stem);

  if (w.size() == 4 && w.ends_with(U"ies"))
    w.pop_back();
  else if (w.ends_with(U"sses") || w.ends_with(U"ies"))
    w.erase(w.size() - 2);
  else if (!w.ends_with(U"ss") && w.ends_with(U"s"))
    w.pop_back();
  Step1b(w);
  if (w.size() > 2 && w.back() == U'y' &&
      Inspect(Word(w).substr(0, w.size() - 1)).consonant)
    w.back() = U'i';

  if (w.ends_with(U"alli") && Inspect(Word(w).substr(0, w.size() - 4)).measure)
    w.erase(w.size() - 2);
  Apply(w, {{U"ational", U"ate"}, {U"tional", U"tion"}, {U"enci", U"ence"},
            {U"anci", U"ance"},   {U"izer", U"ize"},    {U"bli", U"ble"},
            {U"alli", U"al"},     {U"entli", U"ent"},   {U"eli", U"e"},
            {U"ousli", U"ous"},   {U"ization", U"ize"}, {U"ation", U"ate"},
            {U"ator", U"ate"},    {U"alism", U"al"},    {U"iveness", U"ive"},
            {U"fulness", U"ful"}, {U"ousness", U"ous"}, {U"aliti", U"al"},
            {U"iviti", U"ive"},   {U"biliti", U"ble"},  {U"fulli", U"ful"},
            {U"logi", U"log"}});
  Apply(w, {{U"icate", U"ic"},
            {U"ative", U""},
            {U"alize", U"al"},
            {U"iciti", U"ic"},
            {U"ical", U"ic"},
            {U"ful", U""},
            {U"ness", U""}});
  for (Word suffix : {U"al", U"ance", U"ence", U"er", U"ic", U"able", U"ible",
                      U"ant", U"ement", U"ment", U"ent", U"ion", U"ou", U"ism",
                      U"ate", U"iti", U"ous", U"ive", U"ize"}) {
    if (!w.ends_with(suffix)) continue;
    const auto stem = Word(w).substr(0, w.size() - suffix.size());
    if (Inspect(stem).measure > 1 &&
        (suffix != U"ion" || stem.back() == U's' || stem.back() == U't'))
      w.erase(stem.size());
    break;
  }
  if (w.ends_with(U'e')) {
    auto p = Inspect(Word(w).substr(0, w.size() - 1));
    if (p.measure > 1 || (p.measure == 1 && !p.cvc)) w.pop_back();
  }
  if (w.ends_with(U"ll") &&
      Inspect(Word(w).substr(0, w.size() - 1)).measure > 1)
    w.pop_back();
  return w;
}
}  // namespace q4t::server::meteor
