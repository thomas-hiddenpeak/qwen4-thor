#include "web_page_internal.h"

#include <map>
#include <initializer_list>
#include <utility>
#include <algorithm>
#include <set>

#include "file_fetch_internal.h"
#include "object_protocol.h"
#include "q4t/server/http_framing.h"
#include "q4t/server/http_response.h"
#include "q4t/text/unicode.h"
#include "markup_text.h"

namespace q4t::server::web_detail {
namespace {
using namespace object_detail;
ObjectReply Invalid() {
  return Error(422, "web_page_invalid", "Web page text cannot be decoded");
}
ObjectReply Capacity() {
  return Error(413, "web_page_capacity", "Web page extraction limit exceeded");
}
bool Space(unsigned char c) {
  return c == ' ' || c == '\n' || c == '\r' || c == '\t' || c == '\f';
}
bool Append(std::string_view value, size_t limit, std::string* output) {
  for (unsigned char c : value) {
    if (Space(c)) {
      if (output->empty() || output->back() == ' ') continue;
      c = ' ';
    }
    if (output->size() == limit) return false;
    output->push_back(c);
  }
  return true;
}
void Trim(std::string* value) {
  if (!value->empty() && value->back() == ' ') value->pop_back();
}
using View = std::string_view;
namespace unicode = q4t::text::unicode;

bool Alpha(char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'); }
bool Numeric(char c) { return c >= '0' && c <= '9'; }
bool In(View s, std::initializer_list<View> choices) {
  return std::find(choices.begin(), choices.end(), s) != choices.end();
}
void Spaces(View& s) {
  while (!s.empty() && Space(s.front())) s.remove_prefix(1);
}
bool Consume(View& s, View p) {
  if (!s.starts_with(p)) return false;
  s.remove_prefix(p.size());
  return true;
}
std::string Unescape(View raw) {
  std::string result;
  while (!raw.empty()) {
    auto pos = raw.find('&');
    result.append(raw.substr(0, pos));
    if (pos == View::npos) break;
    raw.remove_prefix(pos + 1);
    bool number = raw.starts_with('#');
    size_t n = 0;
    if (number) {
      bool hex = raw.starts_with("#x") || raw.starts_with("#X");
      n = hex ? 2 : 1;
      const size_t first = n;
      while (n < raw.size() &&
             (Numeric(raw[n]) || (hex && ((raw[n] >= 'A' && raw[n] <= 'F') ||
                                          (raw[n] >= 'a' && raw[n] <= 'f')))))
        ++n;
      if (n == first) {
        result += '&';
        continue;
      }
    } else {
      while (n < raw.size() && n <= 16 && (Alpha(raw[n]) || Numeric(raw[n])))
        ++n;
      if (n == raw.size() || raw[n] != ';') {
        result += '&';
        continue;
      }
    }
    uint32_t c;
    if (markup::Reference(raw.substr(0, n), false, &c))
      unicode::Append(c, &result);
    else if (!number) {
      result += '&';
      continue;
    }
    raw.remove_prefix(n);
    Consume(raw, ";");
  }
  return result;
}
struct Tag {
  std::string name;
  bool empty = false;
  std::map<std::string, std::string, std::less<>> attrs;
  std::string Attribute(View key) const {
    auto it = attrs.find(key);
    if (it == attrs.end() || it->second.size() > 8192) return {};
    return it->second;
  }
  bool Hidden() const {
    if (In(name, {"script", "style", "template", "noscript", "iframe", "object",
                  "svg", "canvas"}) ||
        attrs.contains("hidden") ||
        markup::Lower(Attribute("aria-hidden")) == "true")
      return true;
    auto style = markup::Lower(Attribute("style"));
    std::erase_if(style, [](unsigned char c) { return Space(c); });
    return style.find("display:none") != style.npos ||
           style.find("visibility:hidden") != style.npos;
  }
};
std::string TagName(View& data) {
  size_t n = 0;
  while (n < data.size() &&
         (Alpha(data[n]) || Numeric(data[n]) || data[n] == '-' ||
          data[n] == '_' || data[n] == ':' || data[n] == '.'))
    ++n;
  auto result = markup::Lower(data.substr(0, n));
  data.remove_prefix(n);
  return result;
}
Tag ReadTag(View& data) {
  Tag tag;
  tag.name = TagName(data);
  while (!data.empty()) {
    Spaces(data);
    if (data.empty() || Consume(data, ">")) break;
    if (Consume(data, "/>")) {
      tag.empty = true;
      break;
    }
    size_t n = 0;
    while (n < data.size() && !Space(data[n]) && data[n] != '=' &&
           data[n] != '>' && data[n] != '/')
      ++n;
    if (!n) {
      data.remove_prefix(1);
      continue;
    }
    auto key = markup::Lower(data.substr(0, n));
    data.remove_prefix(n);
    Spaces(data);
    View value;
    if (Consume(data, "=")) {
      Spaces(data);
      if (data.starts_with('"') || data.starts_with('\'')) {
        auto quote = data.front();
        data.remove_prefix(1);
        auto end = data.find(quote);
        value = data.substr(0, end);
        data.remove_prefix(end == View::npos ? data.size() : end + 1);
      } else {
        size_t end = 0;
        while (end < data.size() && data[end] != '>' && !Space(data[end]))
          ++end;
        value = data.substr(0, end);
        data.remove_prefix(end);
      }
    }
    if (In(key, {"href", "src", "title", "alt", "hidden", "aria-hidden",
                 "style", "charset", "content", "http-equiv"}) &&
        !tag.attrs.contains(key))
      tag.attrs.emplace(std::move(key), Unescape(value));
  }
  return tag;
}

bool Block(std::string_view name) {
  for (const auto block :
       {"p",          "div",   "br",      "hr",      "li",     "ul",     "ol",
        "tr",         "td",    "th",      "h1",      "h2",     "h3",     "h4",
        "h5",         "h6",    "article", "section", "header", "footer", "pre",
        "blockquote", "table", "dl",      "dt",      "dd"})
    if (name == block) return true;
  return false;
}
std::string Resolve(const file_detail::Url& base, std::string_view value) {
  if (value.empty() || value.front() == '#') return {};
  file_detail::Url next;
  return file_detail::Redirect(base, http::Trim(value), &next) ? next.Text()
                                                               : "";
}
std::string Charset(std::string_view mime) {
  const auto lower = http::Lower(mime);
  const auto at = lower.find("charset=");
  if (at == lower.npos) return {};
  auto value = http::Trim(mime.substr(at + 8));
  value = value.substr(0, value.find(';'));
  if (value.size() >= 2 && (value.front() == '\'' || value.front() == '"') &&
      value.back() == value.front())
    value = value.substr(1, value.size() - 2);
  if (value.empty() || value.size() > 64 ||
      std::any_of(value.begin(), value.end(), [](unsigned char c) {
        return !((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                 (c >= '0' && c <= '9') || c == '-' || c == '_');
      }))
    return "invalid-encoding";
  return std::string(value);
}
void Skip(View& data, View token) {
  auto end = data.find(token);
  data.remove_prefix(end == View::npos ? data.size() : end + token.size());
}
bool SkipRaw(View& input, View tag, bool* text = nullptr) {
  for (;;) {
    auto next = input.find("</");
    if (text && next) *text = true;
    if (next == View::npos) {
      input = {};
      return false;
    }
    input.remove_prefix(next + 2);
    auto end = input.substr(0, tag.size());
    if (input.size() > tag.size() && markup::Lower(end) == tag &&
        (Space(input[tag.size()]) || input[tag.size()] == '>')) {
      Skip(input, ">");
      return true;
    }
  }
}
// Read the early character-set declaration only from actual meta elements.
std::string MetaEncoding(View bytes) {
  View data = bytes.substr(0, 4096);
  while (!data.empty()) {
    auto bracket = data.find('<');
    if (bracket == View::npos) break;
    data.remove_prefix(bracket + 1);
    if (Consume(data, "!--")) {
      auto end = data.find("-->");
      if (end == View::npos) break;
      data.remove_prefix(end + 3);
      continue;
    }
    if (data.empty() || !Alpha(data.front())) continue;
    auto tag = ReadTag(data);
    if (tag.name == "meta") {
      auto label = tag.Attribute("charset");
      if (!label.empty()) return label;
      if (markup::Lower(tag.Attribute("http-equiv")) == "content-type") {
        auto content = Charset(tag.Attribute("content"));
        if (!content.empty()) return content;
      }
    }
    if (In(tag.name, {"script", "style", "title"}) && !tag.empty)
      SkipRaw(data, tag.name);
    if (In(tag.name, {"body", "template", "iframe", "textarea"})) break;
  }
  return {};
}
bool VoidTag(View tag) {
  return In(tag, {"area", "base", "basefont", "br", "col", "embed", "frame",
                  "hr", "img", "input", "isindex", "link", "meta", "param",
                  "source", "track", "wbr"});
}
bool InHead(View tag) {
  return In(tag, {"base", "link", "meta", "script", "style", "title",
                  "noscript", "template"});
}
void Within(bool ok) {
  if (!ok) throw Capacity();
}
struct Element {
  std::string name;
  bool hidden, head, title;
};
class PageReader {
 public:
  PageReader(const WebPageLimits& limits, file_detail::Url base, WebPage& page)
      : limits_(limits), base_(std::move(base)), page_(page) {}
  void Parse(View input) {
    if (input.empty()) throw Invalid();
    while (!input.empty()) {
      if (!Consume(input, "<")) {
        auto text = input.substr(0, input.find('<'));
        input.remove_prefix(text.size());
        Text(text);
        continue;
      }
      if (Consume(input, "!--")) {
        Count();
        Skip(input, "-->");
      } else if (Consume(input, "!")) {
        // No DTD or entity processing. Never fetch a referenced document.
        if (markup::Lower(input.substr(0, 7)) != "doctype") Count();
        Skip(input, ">");
      } else if (Consume(input, "?")) {
        Count();
        Skip(input, ">");
      } else if (Consume(input, "/")) {
        auto tag = TagName(input);
        Skip(input, ">");
        Close(tag);
      } else if (!input.empty() && Alpha(input.front())) {
        auto tag = ReadTag(input);
        auto raw = In(tag.name, {"script", "style"});
        Open(tag);
        if (raw && !tag.empty) {
          bool text = false;
          bool closed = SkipRaw(input, tag.name, &text);
          if (text) Count();
          if (closed) Close(tag.name);
        }
      } else
        Text("<");
    }
    while (!path_.empty()) Pop();
    Trim(&page_.title);
    Trim(&page_.text);
  }

 private:
  void Count() {
    Within(++nodes_ <= limits_.max_nodes && path_.size() < limits_.max_depth);
  }
  void Boundary(const Element& element) {
    if (!element.hidden && !element.head && Block(element.name))
      Within(Append(" ", limits_.max_text_bytes, &page_.text));
  }
  void Pop() {
    Boundary(path_.back());
    path_.pop_back();
  }
  void Close(View name) {
    for (size_t i = path_.size(); i; --i) {
      if (path_[i - 1].name != name) continue;
      while (path_.size() >= i) Pop();
      return;
    }
  }
  void Push(std::string name, bool hidden) {
    Count();
    bool head = name == "head", title = name == "title";
    if (!path_.empty()) {
      hidden |= path_.back().hidden;
      head |= path_.back().head;
      title |= path_.back().title;
    }
    path_.push_back({std::move(name), hidden, head, title});
    Boundary(path_.back());
  }
  void Text(View text) {
    if (path_.empty() || path_.back().name == "html" ||
        path_.back().name == "head") {
      Spaces(text);
      if (text.empty()) return;
      if (path_.empty()) Push("html", false);
      if (path_.back().name == "head") Pop();
      if (path_.back().name == "html") Push("body", false);
      Push("p", false);
    }
    Count();
    const auto& top = path_.back();
    if (top.hidden) return;
    if (top.title)
      Within(Append(Unescape(text), 4096, &page_.title));
    else if (!top.head)
      Within(Append(Unescape(text), limits_.max_text_bytes, &page_.text));
  }
  void Metadata(const Tag& tag) {
    if (tag.name == "base" && !have_base_) {
      auto url = Resolve(base_, tag.Attribute("href"));
      if (!url.empty()) have_base_ = file_detail::ParseUrl(url, &base_);
    } else if (tag.name == "a") {
      auto url = Resolve(base_, tag.Attribute("href"));
      if (!url.empty() && links_.insert(url).second) {
        Within(page_.links.size() < limits_.max_links);
        page_.links.push_back(std::move(url));
      }
    } else if (tag.name == "img") {
      auto url = Resolve(base_, tag.Attribute("src"));
      if (!url.empty() && images_.insert(url).second) {
        Within(page_.images.size() < limits_.max_images);
        auto caption = tag.Attribute("alt");
        if (caption.empty()) caption = tag.Attribute("title");
        Within(caption.size() <= 4096);
        page_.images.push_back({std::move(url), std::move(caption)});
      }
    }
  }
  void Open(const Tag& tag) {
    const auto& name = tag.name;
    if (name == "html" && !path_.empty()) return;
    if (path_.empty() && name != "html") Push("html", false);
    if (!path_.empty() && path_.back().name == "head" && !InHead(name)) Pop();
    if (!path_.empty() && path_.back().name == "html" && name != "body" &&
        name != "head")
      Push(InHead(name) ? "head" : "body", false);
    while (!path_.empty()) {
      const auto& last = path_.back().name;
      if ((last == "p" && Block(name) && name != "br") ||
          (last == name && In(name, {"li", "a", "tr", "option", "head"})) ||
          (In(last, {"dt", "dd"}) && In(name, {"dt", "dd"})) ||
          (In(last, {"td", "th"}) && In(name, {"td", "th", "tr"})))
        Pop();
      else
        break;
    }
    Push(name, tag.Hidden());
    if (!path_.back().hidden) Metadata(tag);
    if (tag.empty || VoidTag(name)) Pop();
  }
  const WebPageLimits& limits_;
  file_detail::Url base_;
  WebPage& page_;
  std::set<std::string> links_, images_;
  std::vector<Element> path_;
  bool have_base_ = false;
  size_t nodes_ = 1;  // Includes the HTML document type.
};
}  // namespace

void PreparePageCharset(std::string_view mime) {
  const auto type = http::Lower(http::Trim(mime.substr(0, mime.find(';'))));
  if (type == "text/html" || type == "application/xhtml+xml")
    markup::PrepareEncoding(Charset(mime));
}

ObjectReply DecodePage(const FileInputContent& input, std::string_view raw_url,
                       const WebPageLimits& limits, WebPage* output) {
  *output = {};
  file_detail::Url base;
  if (!ValidWebPageLimits(limits) || !file_detail::ParseUrl(raw_url, &base))
    return Error(500, "web_page_state_invalid", "Invalid web page owner");
  if (input.bytes.size() > limits.max_source_bytes) return Capacity();
  if (input.bytes.find('\0') != input.bytes.npos) return Invalid();
  WebPage next;
  next.url = base.Text();
  next.source_sha256 = Digest(input.bytes);
  const auto mime = http::Lower(http::Trim(
      std::string_view(input.mime_type).substr(0, input.mime_type.find(';'))));
  if (mime == "text/plain" || mime == "text/markdown") {
    if (detail::NormalizeUtf8(input.bytes) != input.bytes) return Invalid();
    if (input.bytes.size() > limits.max_text_bytes) return Capacity();
    next.text = input.bytes;
    *output = std::move(next);
    return {};
  }
  if (mime != "text/html" && mime != "application/xhtml+xml")
    return Error(415, "web_page_media_type", "Expected HTML or text web page");
  auto charset = Charset(input.mime_type);
  if (charset.empty()) charset = MetaEncoding(input.bytes);
  std::string text;
  if (!markup::Decode(input.bytes, charset, false, &text)) return Invalid();
  try {
    PageReader(limits, std::move(base), next).Parse(text);
  } catch (ObjectReply& failure) {
    return std::move(failure);
  }
  *output = std::move(next);
  return {};
}
}  // namespace q4t::server::web_detail
