#include "markup_text.h"
#include <iconv.h>
#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <map>
#include "q4t/text/unicode.h"

namespace q4t::server::markup {
namespace {
using View = std::string_view;
namespace unicode = q4t::text::unicode;
struct Entity {
  View name;
  uint32_t code;
};
// HTML 4 character names and Unicode scalar values. Include apos for
// compatibility with the existing HTML and XHTML worker.
constexpr Entity kNames[] = {
    {"AElig", 198},    {"Aacute", 193},  {"Acirc", 194},    {"Agrave", 192},
    {"Alpha", 913},    {"Aring", 197},   {"Atilde", 195},   {"Auml", 196},
    {"Beta", 914},     {"Ccedil", 199},  {"Chi", 935},      {"Dagger", 8225},
    {"Delta", 916},    {"ETH", 208},     {"Eacute", 201},   {"Ecirc", 202},
    {"Egrave", 200},   {"Epsilon", 917}, {"Eta", 919},      {"Euml", 203},
    {"Gamma", 915},    {"Iacute", 205},  {"Icirc", 206},    {"Igrave", 204},
    {"Iota", 921},     {"Iuml", 207},    {"Kappa", 922},    {"Lambda", 923},
    {"Mu", 924},       {"Ntilde", 209},  {"Nu", 925},       {"OElig", 338},
    {"Oacute", 211},   {"Ocirc", 212},   {"Ograve", 210},   {"Omega", 937},
    {"Omicron", 927},  {"Oslash", 216},  {"Otilde", 213},   {"Ouml", 214},
    {"Phi", 934},      {"Pi", 928},      {"Prime", 8243},   {"Psi", 936},
    {"Rho", 929},      {"Scaron", 352},  {"Sigma", 931},    {"THORN", 222},
    {"Tau", 932},      {"Theta", 920},   {"Uacute", 218},   {"Ucirc", 219},
    {"Ugrave", 217},   {"Upsilon", 933}, {"Uuml", 220},     {"Xi", 926},
    {"Yacute", 221},   {"Yuml", 376},    {"Zeta", 918},     {"aacute", 225},
    {"acirc", 226},    {"acute", 180},   {"aelig", 230},    {"agrave", 224},
    {"alefsym", 8501}, {"alpha", 945},   {"amp", 38},       {"and", 8743},
    {"ang", 8736},     {"apos", 39},     {"aring", 229},    {"asymp", 8776},
    {"atilde", 227},   {"auml", 228},    {"bdquo", 8222},   {"beta", 946},
    {"brvbar", 166},   {"bull", 8226},   {"cap", 8745},     {"ccedil", 231},
    {"cedil", 184},    {"cent", 162},    {"chi", 967},      {"circ", 710},
    {"clubs", 9827},   {"cong", 8773},   {"copy", 169},     {"crarr", 8629},
    {"cup", 8746},     {"curren", 164},  {"dArr", 8659},    {"dagger", 8224},
    {"darr", 8595},    {"deg", 176},     {"delta", 948},    {"diams", 9830},
    {"divide", 247},   {"eacute", 233},  {"ecirc", 234},    {"egrave", 232},
    {"empty", 8709},   {"emsp", 8195},   {"ensp", 8194},    {"epsilon", 949},
    {"equiv", 8801},   {"eta", 951},     {"eth", 240},      {"euml", 235},
    {"euro", 8364},    {"exist", 8707},  {"fnof", 402},     {"forall", 8704},
    {"frac12", 189},   {"frac14", 188},  {"frac34", 190},   {"frasl", 8260},
    {"gamma", 947},    {"ge", 8805},     {"gt", 62},        {"hArr", 8660},
    {"harr", 8596},    {"hearts", 9829}, {"hellip", 8230},  {"iacute", 237},
    {"icirc", 238},    {"iexcl", 161},   {"igrave", 236},   {"image", 8465},
    {"infin", 8734},   {"int", 8747},    {"iota", 953},     {"iquest", 191},
    {"isin", 8712},    {"iuml", 239},    {"kappa", 954},    {"lArr", 8656},
    {"lambda", 955},   {"lang", 9001},   {"laquo", 171},    {"larr", 8592},
    {"lceil", 8968},   {"ldquo", 8220},  {"le", 8804},      {"lfloor", 8970},
    {"lowast", 8727},  {"loz", 9674},    {"lrm", 8206},     {"lsaquo", 8249},
    {"lsquo", 8216},   {"lt", 60},       {"macr", 175},     {"mdash", 8212},
    {"micro", 181},    {"middot", 183},  {"minus", 8722},   {"mu", 956},
    {"nabla", 8711},   {"nbsp", 160},    {"ndash", 8211},   {"ne", 8800},
    {"ni", 8715},      {"not", 172},     {"notin", 8713},   {"nsub", 8836},
    {"ntilde", 241},   {"nu", 957},      {"oacute", 243},   {"ocirc", 244},
    {"oelig", 339},    {"ograve", 242},  {"oline", 8254},   {"omega", 969},
    {"omicron", 959},  {"oplus", 8853},  {"or", 8744},      {"ordf", 170},
    {"ordm", 186},     {"oslash", 248},  {"otilde", 245},   {"otimes", 8855},
    {"ouml", 246},     {"para", 182},    {"part", 8706},    {"permil", 8240},
    {"perp", 8869},    {"phi", 966},     {"pi", 960},       {"piv", 982},
    {"plusmn", 177},   {"pound", 163},   {"prime", 8242},   {"prod", 8719},
    {"prop", 8733},    {"psi", 968},     {"quot", 34},      {"rArr", 8658},
    {"radic", 8730},   {"rang", 9002},   {"raquo", 187},    {"rarr", 8594},
    {"rceil", 8969},   {"rdquo", 8221},  {"real", 8476},    {"reg", 174},
    {"rfloor", 8971},  {"rho", 961},     {"rlm", 8207},     {"rsaquo", 8250},
    {"rsquo", 8217},   {"sbquo", 8218},  {"scaron", 353},   {"sdot", 8901},
    {"sect", 167},     {"shy", 173},     {"sigma", 963},    {"sigmaf", 962},
    {"sim", 8764},     {"spades", 9824}, {"sub", 8834},     {"sube", 8838},
    {"sum", 8721},     {"sup", 8835},    {"sup1", 185},     {"sup2", 178},
    {"sup3", 179},     {"supe", 8839},   {"szlig", 223},    {"tau", 964},
    {"there4", 8756},  {"theta", 952},   {"thetasym", 977}, {"thinsp", 8201},
    {"thorn", 254},    {"tilde", 732},   {"times", 215},    {"trade", 8482},
    {"uArr", 8657},    {"uacute", 250},  {"uarr", 8593},    {"ucirc", 251},
    {"ugrave", 249},   {"uml", 168},     {"upsih", 978},    {"upsilon", 965},
    {"uuml", 252},     {"weierp", 8472}, {"xi", 958},       {"yacute", 253},
    {"yen", 165},      {"yuml", 255},    {"zeta", 950},     {"zwj", 8205},
    {"zwnj", 8204},
};
std::string Label(View s) {
  if (s.size() > 64) return {};
  auto label = Lower(s);
  for (auto c : label)
    if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' ||
          c == '.' || c == '_'))
      return {};
  std::replace(label.begin(), label.end(), '_', '-');
  return label;
}
bool Native(View l) {
  return l.empty() || l == "utf-8" || l == "utf8" || l == "us-ascii" ||
         l == "ascii" || l == "latin1" || l == "iso-8859-1" ||
         l == "iso8859-1" || l == "windows-1252" || l == "cp1252" ||
         l == "utf-16" || l == "utf-16le" || l == "utf-16be" || l == "utf-32" ||
         l == "utf-32le" || l == "utf-32be";
}
// Some pages specify legacy character sets in HTTP. As with RTF, only
// character conversion uses the operating system's POSIX iconv interface.
class Converter {
 public:
  explicit Converter(const std::string& name)
      : descriptor_(iconv_open("UTF-8", name.c_str())) {}
  Converter(const Converter&) = delete;
  Converter& operator=(const Converter&) = delete;
  ~Converter() {
    if (descriptor_ != Missing()) iconv_close(descriptor_);
  }
  bool Convert(View data, std::string* out) {
    if (descriptor_ == Missing()) return false;
    iconv(descriptor_, nullptr, nullptr, nullptr, nullptr);
    char* src = const_cast<char*>(data.data());
    size_t n = data.size();
    while (n) {
      char buffer[8192];
      char* p = buffer;
      size_t left = sizeof(buffer);
      size_t before = n;
      auto changed = iconv(descriptor_, &src, &n, &p, &left);
      if (n >= before || (changed == size_t(-1) && errno != E2BIG))
        return false;
      out->append(buffer, sizeof(buffer) - left);
      if (out->size() > 4 * data.size()) return false;
    }
    return true;
  }

 private:
  static iconv_t Missing() { return reinterpret_cast<iconv_t>(-1); }
  iconv_t descriptor_;
};
thread_local std::map<std::string, Converter> converters;
bool Wide(View input, unsigned width, bool big, std::string* out) {
  if (input.size() % width) return false;
  auto unit = [&]() {
    uint32_t n = 0;
    for (unsigned j = 0; j < width; ++j)
      n = (n << 8) | static_cast<uint8_t>(input[big ? j : width - 1 - j]);
    input.remove_prefix(width);
    return n;
  };
  while (!input.empty()) {
    auto c = unit();
    if (width == 2 && c >= 0xd800 && c <= 0xdbff) {
      if (input.empty()) return false;
      auto tail = unit();
      if (tail < 0xdc00 || tail > 0xdfff) return false;
      c = 0x10000 + ((c - 0xd800) << 10) + tail - 0xdc00;
    }
    if (!XmlCharacter(c)) return false;
    unicode::Append(c, out);
  }
  return true;
}
}  // namespace
bool Space(char c) { return c == ' ' || c == '\r' || c == '\n' || c == '\t'; }
std::string Lower(std::string_view value) {
  std::string result(value);
  for (char& c : result)
    if (c >= 'A' && c <= 'Z') c += 32;
  return result;
}
bool XmlCharacter(uint32_t c) {
  return c == 9 || c == 10 || c == 13 || (c >= 32 && c <= 0xd7ff) ||
         (c >= 0xe000 && c <= 0xfffd) || (c >= 0x10000 && c <= 0x10ffff);
}
bool Reference(View name, bool xml, uint32_t* code) {
  if (name.empty()) return false;
  if (name.front() == '#') {
    name.remove_prefix(1);
    bool hex = name.starts_with('x') || (!xml && name.starts_with('X'));
    if (hex) name.remove_prefix(1);
    if (name.empty()) return false;
    auto [end, e] = std::from_chars(name.data(), name.data() + name.size(),
                                    *code, hex ? 16 : 10);
    return e == std::errc{} && end == name.data() + name.size() &&
           XmlCharacter(*code);
  }
  if (xml && name != "amp" && name != "lt" && name != "gt" && name != "apos" &&
      name != "quot")
    return false;
  auto* it = std::lower_bound(std::begin(kNames), std::end(kNames), name,
                              [](auto& a, View b) { return a.name < b; });
  if (it == std::end(kNames) || it->name != name) return false;
  *code = it->code;
  return true;
}
void PrepareEncoding(View charset) {
  converters.clear();
  auto prepare = [](const std::string& label) {
    if (!Native(label)) converters.try_emplace(label, label);
  };
  if (!charset.empty()) {
    prepare(Label(charset));
    return;
  }
  // Page meta and Office XML declarations are available only after sandbox
  // entry. Do not open converters or load modules on the decoding path.
  for (const auto* label :
       {"gbk",        "gb2312",      "gb18030", "euc-cn", "big5",
        "big5-hkscs", "shift-jis",   "sjis",    "euc-jp", "iso-2022-jp",
        "euc-kr",     "iso-2022-kr", "koi8-r",  "koi8-u", "cp932",
        "cp936",      "cp949",       "cp950",   "cp874",  "windows-874",
        "macintosh",  "ibm866",      "tis-620"})
    prepare(label);
  for (int i = 0; i <= 8; ++i) {
    prepare("cp125" + std::to_string(i));
    prepare("windows-125" + std::to_string(i));
  }
  for (int i = 2; i <= 16; ++i) {
    prepare("iso-8859-" + std::to_string(i));
    prepare("iso8859-" + std::to_string(i));
  }
}
bool Decode(View bytes, View charset, bool xml, std::string* out,
            View* wide_encoding) {
  if (wide_encoding) *wide_encoding = {};
  out->clear();
  auto label = Label(charset);
  if (!charset.empty() && label.empty()) return false;
  if (bytes.starts_with("\xef\xbb\xbf")) {
    if (xml && !label.empty() && label != "utf-8" && label != "utf8")
      return false;
    label = "utf-8";
    bytes.remove_prefix(3);
  }
  if (xml && bytes.size() >= 4) {
    auto decode_wide = [&](View input, unsigned width, bool big) {
      if (wide_encoding)
        *wide_encoding = width == 4 ? (big ? "utf-32be" : "utf-32le")
                                    : (big ? "utf-16be" : "utf-16le");
      return Wide(input, width, big, out);
    };
    if (bytes.starts_with(View("\xff\xfe\0\0", 4)))
      return decode_wide(bytes.substr(4), 4, false);
    if (bytes.starts_with(View("\0\0\xfe\xff", 4)))
      return decode_wide(bytes.substr(4), 4, true);
    if (bytes.starts_with("\xfe\xff"))
      return decode_wide(bytes.substr(2), 2, true);
    if (bytes.starts_with("\xff\xfe"))
      return decode_wide(bytes.substr(2), 2, false);
    if (bytes.starts_with(View("\0\0\0<", 4)))
      return decode_wide(bytes, 4, true);
    if (bytes.starts_with(View("<\0\0\0", 4)))
      return decode_wide(bytes, 4, false);
    if (bytes.starts_with(View("<\0", 2))) return decode_wide(bytes, 2, false);
    if (bytes.starts_with(View("\0<", 2))) return decode_wide(bytes, 2, true);
  }
  if (label.starts_with("utf-16") || label.starts_with("utf-32")) return false;
  if (label == "ascii" || label == "us-ascii") {
    for (unsigned char b : bytes)
      if (b >= 128) return false;
    label = "utf-8";
  }
  if (!Native(label)) {
    auto it = converters.find(label);
    return it != converters.end() && it->second.Convert(bytes, out);
  }
  if (label.empty() || label == "utf-8" || label == "utf8") {
    size_t i = 0;
    uint32_t cp;
    while (i < bytes.size() && unicode::Read(bytes, &i, &cp)) {
      if (xml && !XmlCharacter(cp)) return false;
    }
    if (i == bytes.size()) {
      out->assign(bytes);
      return true;
    }
    if (xml || !label.empty()) return false;
  }
  // HTML without a declared charset falls back to Latin-1 for non-UTF-8.
  constexpr uint16_t extension[] = {
      0x20ac, 0,      0x201a, 0x192,  0x201e, 0x2026, 0x2020, 0x2021,
      0x2c6,  0x2030, 0x160,  0x2039, 0x152,  0,      0x17d,  0,
      0,      0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2013, 0x2014,
      0x2dc,  0x2122, 0x161,  0x203a, 0x153,  0,      0x17e,  0x178};
  bool win = label == "cp1252" || label == "windows-1252";
  for (unsigned char b : bytes) {
    uint32_t c = win && b >= 128 && b < 160 ? extension[b - 128] : b;
    if (!c || (xml && !XmlCharacter(c))) return false;
    unicode::Append(c, out);
  }
  return true;
}
}  // namespace q4t::server::markup
