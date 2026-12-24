#include "skill_yaml.h"

#include <algorithm>
#include <charconv>
#include <memory>
#include <set>
#include <utility>

namespace q4t::server::skill_detail {
namespace {
struct Invalid {};
void Require(bool ok) {
  if (!ok) throw Invalid{};
}
bool Blank(char c) { return c == ' ' || c == '\t'; }
bool Break(char c) { return c == '\n' || c == '\v' || c == '\f'; }
bool Boundary(char c) { return !c || Blank(c) || Break(c); }
bool Separator(char c) { return c == ',' || c == '}' || c == ']'; }
bool Word(char c) {
  return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') ||
         (c >= 'A' && c <= 'Z') || c == '-' || c == '_';
}
void AppendPoint(unsigned point, std::string* out) {
  Require(point <= 0x10ffff && (point < 0xd800 || point > 0xdfff));
  if (point < 0x80) {
    *out += static_cast<char>(point);
    return;
  }
  int shift = point < 0x800 ? 6 : point < 0x10000 ? 12 : 18;
  const auto lead = shift == 6 ? 0xc0 : shift == 12 ? 0xe0 : 0xf0;
  *out += static_cast<char>(lead | (point >> shift));
  for (shift -= 6; shift >= 0; shift -= 6)
    *out += static_cast<char>(0x80 | ((point >> shift) & 63));
}

// ReadManifest has already validated UTF-8. Reserve the two forbidden raw
// bytes VT and FF to distinguish Unicode line and paragraph separators.
std::string Normalize(std::string_view input) {
  std::string result;
  result.reserve(input.size());
  while (!input.empty()) {
    const auto c = static_cast<unsigned char>(input.front());
    if (c == '\r' || input.starts_with("\xc2\x85")) {
      result += '\n';
      input.remove_prefix(c == '\r' && !input.starts_with("\r\n") ? 1 : 2);
    } else if (input.starts_with("\xe2\x80\xa8") ||
               input.starts_with("\xe2\x80\xa9")) {
      result += input[2] == '\xa8' ? '\v' : '\f';
      input.remove_prefix(3);
    } else {
      Require((c >= 32 || c == '\t' || c == '\n') && c != 127 &&
              !(c == 0xc2 && input.size() > 1 &&
                static_cast<unsigned char>(input[1]) < 0xa0) &&
              !input.starts_with("\xef\xbf\xbe") &&
              !input.starts_with("\xef\xbf\xbf"));
      result += input.front();
      input.remove_prefix(1);
    }
  }
  return result;
}

struct Properties {
  std::string anchor;
  bool tagged = false;
  bool string_tag = true;
  bool Empty() const { return anchor.empty() && !tagged; }
};

// Values can only refer to earlier strings. No sequences, object construction,
// merge expansion or arbitrary nesting. A null anchor denotes a mapping.
using Scalar = std::shared_ptr<const std::string>;
class Reader {
 public:
  explicit Reader(std::string_view input) : input_(Normalize(input)) {}
  SkillFields Read();

 private:
  char Peek(size_t offset = 0) const {
    return pos_ + offset < input_.size() ? input_[pos_ + offset] : 0;
  }
  size_t Column() const { return pos_ - start_; }
  bool Marker(std::string_view mark) const {
    return !Column() &&
           std::string_view(input_).substr(pos_).starts_with(mark) &&
           Boundary(Peek(mark.size()));
  }
  bool Document() const { return Marker("...") || Marker("---"); }
  bool Take(char c) {
    if (Peek() != c) return false;
    ++pos_;
    return true;
  }
  void Spaces() {
    while (Blank(Peek())) ++pos_;
  }
  std::string_view UntilBreak();
  void Newline(std::string* out = nullptr);
  void Skip(bool flow);
  void EndLine();
  void Continuation(std::string* out, bool escaped,
                    const size_t* indent = nullptr);
  std::string Name();
  void Directives();
  std::string Tag();
  Properties Prefix(bool flow);
  Properties NodePrefix(bool flow, bool mapping, size_t parent_line,
                        size_t indent);
  void Bind(const Properties& properties, const Scalar& value);
  void Escape(std::string* out);
  std::string Quote();
  std::string Plain(bool flow, bool key, size_t indent);
  std::string Block(size_t indent);
  Scalar String(Properties properties, bool flow, bool key, size_t indent);
  void Mapping(bool metadata, Properties properties);
  void Pair(bool metadata, bool flow, size_t indent, Properties properties,
            std::set<std::string>* keys);
  const std::string input_;
  size_t pos_ = 0;
  size_t start_ = 0;
  std::map<std::string, Scalar> anchors_;
  std::map<std::string, std::string> tags_;
  SkillFields fields_;
};

std::string_view Reader::UntilBreak() {
  const auto begin = pos_;
  while (Peek() && !Break(Peek())) ++pos_;
  return std::string_view(input_).substr(begin, pos_ - begin);
}
void Reader::Newline(std::string* out) {
  Require(Break(Peek()));
  const char c = input_[pos_++];
  if (out) *out += c == '\v' ? "\u2028" : c == '\f' ? "\u2029" : "\n";
  start_ = pos_;
}
void Reader::Skip(bool flow) {
  for (;;) {
    if (flow || Column())
      Spaces();
    else
      while (Take(' ')) {
      }
    if (Peek() == '#') UntilBreak();
    if (!Break(Peek())) return;
    Newline();
  }
}
void Reader::EndLine() {
  Spaces();
  if (Peek() == '#') UntilBreak();
  Require(!Peek() || Break(Peek()));
  Skip(false);
}
void Reader::Continuation(std::string* out, bool escaped,
                          const size_t* indent) {
  const bool folded = Peek() == '\n';
  std::string lines;
  do {
    Newline(&lines);
    if (indent) {
      while (Take(' ')) {
      }
      Require(Peek() != '\t' || Column() > *indent);
    }
    Spaces();
  } while (Break(Peek()));
  if (escaped || folded) {
    if (lines.size() == 1 && !escaped) *out += ' ';
    out->append(lines, folded ? 1 : 3);
  } else {
    *out += lines;
  }
}
std::string Reader::Name() {
  const auto begin = pos_;
  while (Word(Peek())) ++pos_;
  Require(pos_ > begin &&
          (Boundary(Peek()) || Separator(Peek()) || Peek() == ':' ||
           Peek() == '?' || Peek() == '[' || Peek() == '{'));
  return input_.substr(begin, pos_ - begin);
}
void Reader::Directives() {
  bool version = false, directive = false;
  while (!Column() && Take('%')) {
    directive = true;
    const auto name = Name();
    Require(Blank(Peek()));
    Spaces();
    if (name == "YAML") {
      Require(!version && Take('1') && Take('.') && (Take('1') || Take('2')));
      version = true;
    } else {
      Require(name == "TAG");
      const auto begin = pos_;
      Require(Take('!'));
      while (Word(Peek())) ++pos_;
      if (!Take('!')) Require(pos_ == begin + 1);
      const auto handle = input_.substr(begin, pos_ - begin);
      Require(Blank(Peek()));
      Spaces();
      const auto prefix = pos_;
      while (!Boundary(Peek())) ++pos_;
      Require(
          prefix != pos_ &&
          tags_.emplace(handle, input_.substr(prefix, pos_ - prefix)).second);
    }
    EndLine();
  }
  tags_.try_emplace("!", "!");
  tags_.try_emplace("!!", "tag:yaml.org,2002:");
  if (Marker("---")) {
    pos_ += 3;
    Skip(false);
  } else
    Require(!directive);
}
std::string Reader::Tag() {
  std::string uri;
  if (Take('<')) {
    while (!Take('>')) {
      Require(!Boundary(Peek()));
      uri += input_[pos_++];
    }
    Require(!uri.empty());
  } else {
    const auto start = pos_;
    while (Word(Peek())) ++pos_;
    std::string handle = "!";
    if (Take('!'))
      handle += input_.substr(start, pos_ - start);
    else
      pos_ = start;
    auto it = tags_.find(handle);
    Require(it != tags_.end());
    uri = it->second;
    const auto suffix = pos_;
    while (!Boundary(Peek()) && !Separator(Peek()) && Peek() != '[' &&
           Peek() != '{')
      uri += input_[pos_++];
    if (pos_ == suffix) {
      Require(handle == "!");
      return "!";
    }
  }
  std::string decoded;
  for (size_t i = 0; i < uri.size(); ++i) {
    if (uri[i] != '%')
      decoded += uri[i];
    else {
      Require(i + 2 < uri.size());
      unsigned n;
      auto end = uri.data() + i + 3;
      auto r = std::from_chars(end - 2, end, n, 16);
      Require(r.ec == std::errc{} && r.ptr == end);
      decoded += static_cast<char>(n);
      i += 2;
    }
  }
  return decoded;
}
Properties Reader::Prefix(bool flow) {
  Properties p;
  while (Peek() == '&' || Peek() == '!') {
    if (Take('&')) {
      Require(p.anchor.empty());
      p.anchor = Name();
    } else {
      ++pos_;
      Require(!p.tagged);
      p.tagged = true;
      const auto tag = Tag();
      p.string_tag = tag == "!" || tag == "tag:yaml.org,2002:str";
      Require(Boundary(Peek()) || (flow && Separator(Peek())));
    }
    if (flow)
      Skip(true);
    else
      Spaces();
  }
  return p;
}
Properties Reader::NodePrefix(bool flow, bool mapping, size_t parent_line,
                              size_t indent) {
  Properties result;
  while (Peek() == '!' || Peek() == '&') {
    const auto line = start_, position = pos_;
    auto next = Prefix(flow);
    Skip(flow);
    // A prefix on the same line as the first implicit key belongs to
    // that key, including its original indentation. A prefix before an
    // opening brace or on its own line belongs to the mapping.
    if (mapping && !flow && line != parent_line && start_ == line &&
        Peek() != '{') {
      pos_ = position;
      break;
    }
    Require(next.anchor.empty() || result.anchor.empty());
    Require(!next.tagged || !result.tagged);
    if (!next.anchor.empty()) result.anchor = std::move(next.anchor);
    result.tagged |= next.tagged;
    result.string_tag &= next.string_tag;
    // An empty tagged scalar may precede another tagged key.
    if (!flow && !mapping && start_ != line && Column() <= indent) break;
  }
  return result;
}
void Reader::Bind(const Properties& p, const Scalar& value) {
  if (!p.anchor.empty()) Require(anchors_.emplace(p.anchor, value).second);
}
void Reader::Escape(std::string* out) {
  if (Break(Peek())) return Continuation(out, true);
  Require(Peek());
  const char c = input_[pos_++];
  constexpr std::string_view codes = "0abtnvfre \t\"/\\";
  const auto index = codes.find(c);
  if (index != codes.npos) {
    *out += "\0\a\b\t\n\v\f\r\x1b \t\"/\\"[index];
  } else if (c == 'N' || c == '_' || c == 'L' || c == 'P') {
    AppendPoint(c == 'N'   ? 0x85
                : c == '_' ? 0xa0
                : c == 'L' ? 0x2028
                           : 0x2029,
                out);
  } else {
    const size_t width = c == 'x' ? 2 : c == 'u' ? 4 : c == 'U' ? 8 : 0;
    Require(width && width <= input_.size() - pos_);
    unsigned point;
    const char* begin = input_.data() + pos_;
    const auto r = std::from_chars(begin, begin + width, point, 16);
    Require(r.ptr == begin + width && r.ec == std::errc{});
    AppendPoint(point, out);
    pos_ += width;
  }
}
std::string Reader::Quote() {
  const char quote = input_[pos_++];
  std::string out;
  for (;;) {
    Require(Peek() && !Document());
    if (Take(quote)) {
      if (quote != '\'' || !Take(quote)) break;
      out += quote;
    } else if (quote == '"' && Take('\\')) {
      Escape(&out);
    } else {
      const auto spaces = pos_;
      Spaces();
      if (Break(Peek()))
        Continuation(&out, false);
      else if (spaces == pos_)
        out += input_[pos_++];
      else
        out.append(input_, spaces, pos_ - spaces);
    }
  }
  return out;
}

std::string Reader::Plain(bool flow, bool key, size_t indent) {
  Require(Peek() && !Boundary(Peek()) &&
          std::string_view(",[]{}#&*!|>'\"%@\x60").find(Peek()) ==
              std::string_view::npos);
  if (Peek() == '?' || Peek() == ':') Require(!flow && !Boundary(Peek(1)));
  if (Peek() == '-') Require((flow || !Boundary(Peek(1))) && !Blank(Peek(1)));
  std::string out;
  for (;;) {
    const auto begin = pos_;
    while (Peek() && !Break(Peek())) {
      if (Peek() == '#' && (pos_ == begin || Blank(input_[pos_ - 1]))) break;
      if (flow && Peek() == ':')
        Require(!Separator(Peek(1)) && Peek(1) != '?' && Peek(1) != '[' &&
                Peek(1) != '{');
      if (Peek() == ':' && Boundary(Peek(1))) break;
      if (flow && (Separator(Peek()) || Peek() == '[' || Peek() == '{')) break;
      ++pos_;
    }
    auto end = pos_;
    while (end > begin && Blank(input_[end - 1])) --end;
    Require(end != begin);
    out.append(input_, begin, end - begin);
    if ((!flow && key) || !Break(Peek())) break;
    const auto line = start_, size = out.size();
    Continuation(&out, false, flow ? nullptr : &indent);
    size_t spaces = start_;
    while (spaces < pos_ && input_[spaces] == ' ') ++spaces;
    if (!flow && Peek() == '#' && spaces - start_ > indent) {
      out.resize(size);
      break;
    }
    if (!Peek() || Peek() == '#' || Document() ||
        (flow ? Separator(Peek()) : spaces - start_ <= indent)) {
      // Leave the last line break for EndLine, without reinterpreting
      // earlier blank continuation lines as block indentation.
      pos_ = start_ - 1;
      start_ = line;
      out.resize(size);
      break;
    }
  }
  return out;
}

std::string Reader::Block(size_t indent) {
  const bool fold = input_[pos_++] == '>';
  char chomp = 0;
  size_t width = 0;
  for (int i = 0; i < 2; ++i) {
    if (!chomp && (Peek() == '-' || Peek() == '+'))
      chomp = input_[pos_++];
    else if (!width && Peek() >= '1' && Peek() <= '9')
      width = indent + (input_[pos_++] - '0');
    else
      break;
  }
  Spaces();
  if (Peek() == '#') UntilBreak();
  Require(Break(Peek()));
  Newline();
  bool previous_text = false;
  std::string out, breaks;
  size_t minimum = indent + 1;
  while (Peek()) {
    while ((!width || Column() < width) && Take(' ')) {
    }
    if (Break(Peek())) {
      if (!width) minimum = std::max(minimum, Column());
      Newline(&breaks);
      continue;
    }
    if (!width) {
      if (Column() < minimum) {
        Require(Column() <= indent);
        break;
      }
      Require(Peek() != '\t');
      width = Column();
    }
    if (Column() < width) {
      Require(Peek() != '\t');
      break;
    }
    const bool text = !Blank(Peek());
    if (fold && previous_text && text && breaks.starts_with('\n')) {
      if (breaks.size() == 1)
        out += ' ';
      else
        out.append(breaks, 1);
    } else
      out += breaks;
    breaks.clear();
    out += UntilBreak();
    previous_text = text;
    if (Peek()) Newline(&breaks);
  }
  if (chomp == '+')
    out += breaks;
  else if (!chomp && !out.empty() && !breaks.empty())
    out.append(breaks, 0, breaks.front() == '\n' ? 1 : 3);
  Skip(false);
  return out;
}

Scalar Reader::String(Properties p, bool flow, bool key, size_t indent) {
  Require(p.string_tag);
  if (Take('*')) {
    Require(p.Empty());
    auto it = anchors_.find(Name());
    Require(it != anchors_.end() && it->second);
    return it->second;
  }
  std::string text;
  if (Peek() == '"' || Peek() == '\'')
    text = Quote();
  else if (!key && !flow && (Peek() == '|' || Peek() == '>'))
    text = Block(indent);
  else if (!flow || !Separator(Peek()))
    text = Plain(flow, key, indent);
  auto value = std::make_shared<const std::string>(std::move(text));
  Bind(p, value);
  return value;
}
void Reader::Pair(bool metadata, bool flow, size_t indent, Properties p,
                  std::set<std::string>* keys) {
  const bool explicit_key = Peek() == '?' && (flow || Boundary(Peek(1)));
  if (explicit_key) {
    Require(p.Empty());
    ++pos_;
    Skip(flow);
    p = Prefix(flow);
  }
  const auto line = start_;
  const auto begin = pos_;
  const auto key = String(std::move(p), flow, !explicit_key, indent);
  Require(!key->empty() && keys->insert(*key).second);
  if (!explicit_key && !(flow && Separator(Peek()))) {
    Require(start_ == line && pos_ - begin <= 4096);
    size_t count = 0;
    for (size_t i = begin; i < pos_; ++i) count += (input_[i] & 0xc0) != 0x80;
    Require(count <= 1024);
  }
  if (explicit_key || flow)
    Skip(flow);
  else
    Spaces();
  if (!Take(':')) {
    Require(metadata && ((flow && Separator(Peek())) || explicit_key));
    return;
  }
  if (!explicit_key)
    Require(start_ == line);
  else if (!flow)
    Require(start_ != line && Column() - 1 == indent);
  Require(flow || Boundary(Peek()));
  const auto colon_line = start_;
  Skip(flow);
  auto empty = [&]() {
    return flow ? Separator(Peek())
                : !Peek() || Document() ||
                      (start_ != colon_line && Column() <= indent &&
                       Peek() != '|' && Peek() != '>');
  };
  Properties value;
  if (!empty()) {
    value =
        NodePrefix(flow, !metadata && *key == "metadata", colon_line, indent);
  }
  if (empty()) {
    Require(metadata && value.string_tag);
    Bind(value, std::make_shared<const std::string>());
    return;
  }
  if (!metadata && *key == "metadata") {
    Require(Peek() == '{' || (!flow && start_ != colon_line));
    const bool inline_map = Peek() == '{';
    Mapping(true, std::move(value));
    if (!flow && inline_map) EndLine();
    return;
  }
  const bool block = !flow && (Peek() == '|' || Peek() == '>');
  auto text = String(std::move(value), flow, false, indent);
  if (!metadata) {
    Require(*key == "name" || *key == "description" ||
            *key == "compatibility" || *key == "license" ||
            *key == "allowed-tools");
    fields_.emplace(*key, *text);
  }
  if (!flow && !block) EndLine();
}
void Reader::Mapping(bool metadata, Properties properties) {
  Bind(properties, nullptr);
  std::set<std::string> keys;
  if (Take('{')) {
    Skip(true);
    while (!Take('}')) {
      auto key = Prefix(true);
      Pair(metadata, true, 0, std::move(key), &keys);
      Skip(true);
      if (!Take(',')) {
        Require(Take('}'));
        break;
      }
      Skip(true);
    }
    return;
  }
  const auto indent = Column();
  while (Peek() && !Document() && Column() >= indent) {
    Require(Column() == indent);
    auto key = Prefix(false);
    Pair(metadata, false, indent, std::move(key), &keys);
  }
  Require(!keys.empty());
}

SkillFields Reader::Read() {
  if (input_.starts_with("\xef\xbb\xbf")) pos_ = start_ = 3;
  Skip(false);
  Directives();
  auto properties = NodePrefix(false, true, input_.npos, 0);
  const bool flow = Peek() == '{';
  Mapping(false, std::move(properties));
  if (flow) EndLine();
  while (Marker("...")) {
    pos_ += 3;
    EndLine();
  }
  Require(!Peek());
  return std::move(fields_);
}
}  // namespace

bool ParseSkillHeader(std::string_view header, SkillFields* fields) {
  try {
    *fields = Reader(header).Read();
    return true;
  } catch (const Invalid&) {
    return false;
  }
}
}  // namespace q4t::server::skill_detail
