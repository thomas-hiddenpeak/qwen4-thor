#include "file_package.h"

#include <algorithm>
#include <chrono>
#include <map>
#include <set>
#include <utility>

#include "markup_text.h"
#include "object_protocol.h"
#include "q4t/text/unicode.h"

namespace q4t::server::file_detail {
namespace {
using object_detail::Error;
ObjectReply Live(const BinaryAccess& access) {
  if (access.cancelled && access.cancelled())
    return Error(499, "request_cancelled", "Document extraction cancelled");
  if (std::chrono::steady_clock::now() >= access.deadline)
    return Error(408, "request_deadline_exceeded",
                 "Document extraction timed out");
  return {};
}
ObjectReply Invalid() {
  return Error(400, "invalid_file_document", "Invalid document container");
}
ObjectReply Capacity() {
  return Error(413, "file_document_capacity",
               "Document container capacity exceeded");
}
}  // namespace
bool ValidPackageMemberName(std::string_view name, bool directory) {
  if (name.empty() || name.size() > 1024 || name.front() == '/' ||
      name.find('\\') != name.npos || name.find(':') != name.npos)
    return false;
  if (directory && name.back() == '/') name.remove_suffix(1);
  if (name.empty()) return false;
  while (!name.empty()) {
    const auto slash = name.find('/');
    const auto part = name.substr(0, slash);
    if (part.empty() || part == "." || part == "..") return false;
    for (unsigned char c : part)
      if (c < 32 || c == 127) return false;
    if (slash == name.npos) return true;
    name.remove_prefix(slash + 1);
    if (name.empty()) return false;
  }
  return false;
}
bool ValidPackageLimits(const PackageLimits& limits) {
  return limits.max_bytes && limits.max_bytes <= (512ULL << 20) &&
         limits.max_entry_bytes && limits.max_entry_bytes <= (64ULL << 20) &&
         limits.max_entries && limits.max_entries <= 65536 &&
         limits.max_xml_nodes && limits.max_xml_nodes <= 2000000 &&
         limits.max_xml_depth && limits.max_xml_depth <= 128;
}

std::string_view XmlNode::Attribute(std::string_view key,
                                    std::string_view uri) const {
  for (const auto& attr : attributes)
    if (attr.name == key && attr.space == uri) return attr.value;
  return {};
}

namespace {
using View = std::string_view;
using markup::Space;
namespace unicode = q4t::text::unicode;
constexpr View kXml = "http://www.w3.org/XML/1998/namespace";
constexpr View kXmlns = "http://www.w3.org/2000/xmlns/";

void Require(bool ok) {
  if (!ok) throw Invalid();
}
void Budget(bool ok) {
  if (!ok) throw Capacity();
}
void Succeed(ObjectReply r) {
  if (!r.ok()) throw std::move(r);
}
bool Accept(View& input, View prefix) {
  if (!input.starts_with(prefix)) return false;
  input.remove_prefix(prefix.size());
  return true;
}
bool Spaces(View& input) {
  auto old = input.size();
  while (!input.empty() && Space(input.front())) input.remove_prefix(1);
  return input.size() != old;
}
View Before(View& input, View end) {
  auto i = input.find(end);
  Require(i != View::npos);
  auto value = input.substr(0, i);
  input.remove_prefix(i + end.size());
  return value;
}
View Quoted(View& data) {
  Spaces(data);
  Require(Accept(data, "="));
  Spaces(data);
  Require(data.starts_with('"') || data.starts_with('\''));
  auto quote = data.substr(0, 1);
  data.remove_prefix(1);
  return Before(data, quote);
}
bool Letter(char c) { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'); }
bool Digit(uint32_t c) { return c >= '0' && c <= '9'; }
bool NameStart(uint32_t c) {
  if (c < 128) return Letter(c) || c == ':' || c == '_';
  return (c >= 0xc0 && c <= 0xd6) || (c >= 0xd8 && c <= 0xf6) ||
         (c >= 0xf8 && c <= 0x2ff) || (c >= 0x370 && c <= 0x37d) ||
         (c >= 0x37f && c <= 0x1fff) || (c >= 0x200c && c <= 0x200d) ||
         (c >= 0x2070 && c <= 0x218f) || (c >= 0x2c00 && c <= 0x2fef) ||
         (c >= 0x3001 && c <= 0xd7ff) || (c >= 0xf900 && c <= 0xfdcf) ||
         (c >= 0xfdf0 && c <= 0xfffd) || (c >= 0x10000 && c <= 0xeffff);
}
View Name(View& data) {
  size_t length = 0;
  while (length < data.size()) {
    size_t i = length;
    uint32_t c;
    Require(unicode::Read(data, &i, &c));
    if (!NameStart(c) && !(length && (c == '-' || c == '.' || Digit(c) ||
                                      c == 0xb7 || (c >= 0x300 && c <= 0x36f) ||
                                      (c >= 0x203f && c <= 0x2040))))
      break;
    length = i;
    Budget(length <= 100000);
  }
  Require(length);
  const auto name = data.substr(0, length);
  data.remove_prefix(length);
  return name;
}
View Declaration(View& data) {
  if (!data.starts_with("<?xml") || data.size() <= 5 || !Space(data[5]))
    return {};
  data.remove_prefix(5);
  Spaces(data);
  Require(Accept(data, "version"));
  auto version = Quoted(data);
  Require(version.starts_with("1.") && version.size() > 2 &&
          std::all_of(version.begin() + 2, version.end(), Digit));
  bool whitespace = Spaces(data);
  View encoding;
  if (whitespace && Accept(data, "encoding")) {
    encoding = Quoted(data);
    Require(!encoding.empty() && encoding.size() <= 64 &&
            Letter(encoding.front()));
    for (char c : encoding)
      Require(Letter(c) || Digit(c) || c == '-' || c == '_' || c == '.');
    whitespace = Spaces(data);
  }
  if (whitespace && Accept(data, "standalone")) {
    auto value = Quoted(data);
    Require(value == "yes" || value == "no");
    Spaces(data);
  }
  Require(Accept(data, "?>"));
  return encoding;
}
std::string Prepare(View source) {
  View header = source;
  Accept(header, "\xef\xbb\xbf");
  auto label = Declaration(header);
  std::string decoded;
  View wide;
  Require(markup::Decode(source, label, true, &decoded, &wide));
  if (!wide.empty()) {
    View prolog = decoded;
    auto declared = markup::Lower(Declaration(prolog));
    if (declared.starts_with("utf16") || declared.starts_with("utf32"))
      declared.insert(3, "-");
    Require(declared.empty() || declared == wide ||
            declared == wide.substr(0, wide.size() - 2));
  }
  size_t at = 0, end = 0;
  while (at < decoded.size()) {
    uint32_t c;
    Require(unicode::Read(decoded, &at, &c) && markup::XmlCharacter(c));
  }
  auto cr = decoded.find('\r');
  if (cr != std::string::npos) {
    end = cr;
    for (size_t i = cr; i < decoded.size(); ++i) {
      auto b = decoded[i];
      if (b == '\r') {
        if (i + 1 < decoded.size() && decoded[i + 1] == '\n') ++i;
        b = '\n';
      }
      decoded[end++] = b;
    }
    decoded.resize(end);
  }
  return decoded;
}
struct Frame {
  View raw;
  std::string name, space;
  std::vector<View> declarations;
};

class XmlReader {
 public:
  using Callback = std::function<ObjectReply(const XmlNode&)>;
  XmlReader(const PackageLimits& limits, const BinaryAccess& access,
            const Callback& visit)
      : limits_(limits), access_(access), visit_(visit) {}
  void Parse(View data) {
    data_ = data;
    Declaration(data_);
    bool root = false;
    while (!data_.empty()) {
      if (frames_.empty() && Spaces(data_)) continue;
      Succeed(Live(access_));
      Budget(++nodes_ <= limits_.max_xml_nodes);
      if (Accept(data_, "</")) {
        Require(!frames_.empty());
        auto& top = frames_.back();
        Require(Name(data_) == top.raw);
        Spaces(data_);
        Require(Accept(data_, ">"));
        XmlNode node;
        node.kind = XmlKind::kEnd;
        node.depth = frames_.size() - 1;
        node.name = std::move(top.name);
        node.space = std::move(top.space);
        Succeed(visit_(node));
        Pop();
        continue;
      }
      Budget(frames_.size() <= limits_.max_xml_depth);
      if (Accept(data_, "<!--")) {
        auto comment = Before(data_, "-->");
        Require(comment.find("--") == View::npos && !comment.ends_with('-'));
      } else if (Accept(data_, "<?")) {
        auto target = Name(data_);
        Require(markup::Lower(target) != "xml");
        if (!Accept(data_, "?>")) {
          Require(Spaces(data_));
          Before(data_, "?>");
        }
      } else if (Accept(data_, "<![CDATA[")) {
        Require(!frames_.empty());
        XmlNode text;
        text.depth = frames_.size();
        do {
          auto value = Before(data_, "]]>");
          Account(value.size());
          text.value.append(value);
        } while (Accept(data_, "<![CDATA["));
        Succeed(visit_(text));
      } else if (Accept(data_, "<")) {
        // Never interpret DTDs or declarations, including external entities.
        Require(!data_.starts_with('!') && (!root || !frames_.empty()));
        root = true;
        Open();
      } else {
        Require(!frames_.empty());
        auto value = data_.substr(0, data_.find('<'));
        Require(value.find("]]>") == View::npos);
        data_.remove_prefix(value.size());
        XmlNode text;
        text.depth = frames_.size();
        text.value = Expand(value, false);
        Succeed(visit_(text));
      }
    }
    Require(root && frames_.empty());
    Succeed(Live(access_));
  }

 private:
  void Account(size_t n) {
    Budget(n <= limits_.max_bytes - bytes_);
    bytes_ += n;
  }
  std::string Expand(View value, bool attr) {
    if (attr) Require(value.find('<') == View::npos);
    std::string out;
    size_t poll = 0;
    while (!value.empty()) {
      if (out.size() >= poll) {
        if (poll) Succeed(Live(access_));
        poll = out.size() + 65536;
      }
      if (Accept(value, "&")) {
        auto key = Before(value, ";");
        uint32_t code;
        Require(markup::Reference(key, true, &code));
        unicode::Append(code, &out);
      } else {
        char c = value.front();
        value.remove_prefix(1);
        out.push_back(attr && Space(c) ? ' ' : c);
      }
      Budget(out.size() <= limits_.max_bytes - bytes_ &&
             (!attr || out.size() <= (1u << 20)));
    }
    Account(out.size());
    return out;
  }
  void Resolve(View raw, bool attr, std::string* local, std::string* space) {
    auto colon = raw.find(':');
    auto prefix = colon == View::npos ? View{} : raw.substr(0, colon);
    View name = raw;
    if (prefix == "xml") {
      *space = kXml;
      name = raw.substr(colon + 1);
    } else if (!attr || colon != View::npos) {
      auto binding = scopes_.find(prefix);
      if (binding != scopes_.end()) {
        *space = binding->second.back();
        if (colon != View::npos) name = raw.substr(colon + 1);
      }
    }
    Budget(name.size() <= 512 && space->size() <= 1024);
    *local = name;
  }
  void Pop() {
    for (auto key : frames_.back().declarations) {
      auto found = scopes_.find(key);
      found->second.pop_back();
      if (found->second.empty()) scopes_.erase(found);
    }
    frames_.pop_back();
  }
  void Open() {
    Frame frame;
    frame.raw = Name(data_);
    XmlNode node;
    node.depth = frames_.size();
    node.kind = XmlKind::kStart;
    std::vector<std::pair<View, std::string>> attrs;
    std::set<View> used;
    bool empty = false;
    for (;;) {
      bool gap = Spaces(data_);
      if (Accept(data_, ">")) break;
      if (Accept(data_, "/>")) {
        empty = true;
        break;
      }
      Require(gap);
      auto key = Name(data_);
      Require(used.insert(key).second);
      Budget(used.size() <= 128);
      auto value = Expand(Quoted(data_), true);
      if (key == "xmlns" || key.starts_with("xmlns:")) {
        auto prefix = key == "xmlns" ? View{} : key.substr(6);
        if (prefix == "xml") {
          Require(value == kXml);
          continue;
        }
        Require(prefix != "xmlns" && value != kXmlns && value != kXml);
        if (!prefix.empty() && value.empty()) continue;
        // Namespace attributes in the old event stream retain numeric
        // ampersands. Regular attributes and text contain decoded bytes.
        if (value.find('&') != value.npos) {
          std::string expanded;
          for (char c : value) {
            if (c == '&') {
              Account(4);
              expanded += "&#38;";
            } else
              expanded += c;
          }
          value = std::move(expanded);
        }
        Budget(prefix.size() <= 512 && value.size() <= (1u << 20));
        scopes_[prefix].push_back(value);
        frame.declarations.push_back(prefix);
        node.attributes.push_back(
            {std::string(prefix.empty() ? "xmlns" : prefix),
             std::string(kXmlns), std::move(value)});
      } else {
        attrs.emplace_back(key, std::move(value));
      }
    }
    Resolve(frame.raw, false, &node.name, &node.space);
    for (auto& [key, value] : attrs) {
      XmlAttribute attr;
      Resolve(key, true, &attr.name, &attr.space);
      attr.value = std::move(value);
      node.attributes.push_back(std::move(attr));
    }
    frame.name = node.name;
    frame.space = node.space;
    frames_.push_back(std::move(frame));
    Succeed(visit_(node));
    if (empty) {
      node.kind = XmlKind::kEnd;
      Succeed(visit_(node));
      Pop();
    }
  }
  const PackageLimits& limits_;
  const BinaryAccess& access_;
  const Callback& visit_;
  View data_;
  std::vector<Frame> frames_;
  std::map<View, std::vector<std::string>> scopes_;
  size_t nodes_ = 0;
  uint64_t bytes_ = 0;
};
}  // namespace

ObjectReply VisitXml(std::string_view bytes, const PackageLimits& limits,
                     const BinaryAccess& access,
                     const std::function<ObjectReply(const XmlNode&)>& visit) {
  if (!visit || !ValidPackageLimits(limits))
    return Error(500, "file_document_budget_invalid", "Invalid XML budget");
  if (bytes.empty()) return Invalid();
  if (bytes.size() > limits.max_entry_bytes) return Capacity();
  try {
    Succeed(Live(access));
    const auto data = Prepare(bytes);
    XmlReader(limits, access, visit).Parse(data);
    return {};
  } catch (ObjectReply& error) {
    return std::move(error);
  }
}
}  // namespace q4t::server::file_detail
