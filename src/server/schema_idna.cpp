#include "schema_idna.h"

#include <dlfcn.h>

#include <array>
#include <new>
#include <string>

namespace q4t::server {
namespace {
class IdnaLibrary {
 public:
  IdnaLibrary() {
    // A fixed system SONAME, local-only symbol scope, no request-supplied path.
    // Optional native library: an unavailable backend is a request dependency
    // error, not invalid user data, and never a model health/restart signal.
    handle_ = dlopen("libidn2.so.0", RTLD_NOW | RTLD_LOCAL);
    if (!handle_) return;
    using Version = const char* (*)(const char*);
    const auto version =
        reinterpret_cast<Version>(dlsym(handle_, "idn2_check_version"));
    if (version && version("2.3.0")) {
      validate_ = reinterpret_cast<SchemaIdnaRegister>(
          dlsym(handle_, "idn2_register_u8"));
      decode_ = reinterpret_cast<Decode>(dlsym(handle_, "idn2_to_unicode_44i"));
    }
  }
  ~IdnaLibrary() {
    if (handle_) dlclose(handle_);
  }
  bool Valid(std::string_view label) const {
    if (!CheckSchemaIdnaLabel(label, validate_)) return false;
    // Some libidn2 versions accept both EN and AN digits in an RTL label.
    // RFC 5893 §2 rule 4 applies to the decoded label, not the ACE bytes.
    if (!decode_)
      throw SchemaDependencyUnavailable("IDNA2008 decoder unavailable");
    std::array<uint32_t, 63> input{}, output{};
    for (size_t i = 0; i < label.size(); ++i) {
      const char c = label[i];
      input[i] = c >= 'A' && c <= 'Z' ? c + 'a' - 'A' : c;
    }
    size_t size = output.size();
    const int result =
        decode_(input.data(), label.size(), output.data(), &size, 0);
    if (result == -100) throw std::bad_alloc();
    if (result || !size || size > output.size())
      throw SchemaDependencyUnavailable("IDNA2008 label decoding failed");
    bool european = false, arabic = false;
    for (size_t i = 0; i < size; ++i) {
      const auto c = output[i];
      // IDNA-valid EN/AN digits, including Hanifi Rohingya (Unicode 15.1).
      european |= (c >= '0' && c <= '9') || (c >= 0x6f0 && c <= 0x6f9);
      arabic |= (c >= 0x660 && c <= 0x669) || (c >= 0x10d30 && c <= 0x10d39);
    }
    return !european || !arabic;
  }

 private:
  using Decode = int (*)(const uint32_t*, size_t, uint32_t*, size_t*, int);
  void* handle_ = nullptr;
  SchemaIdnaRegister validate_ = nullptr;
  Decode decode_ = nullptr;
};
}  // namespace

bool CheckSchemaIdnaLabel(std::string_view label, SchemaIdnaRegister validate) {
  if (!validate)
    throw SchemaDependencyUnavailable(
        "IDNA2008 hostname validation requires system libidn2 >= 2.3");
  if (label.empty() || label.size() > 63 || label.find('\0') != label.npos)
    return false;
  std::string lower(label);
  for (char& c : lower)
    if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
  // Register checks NFC, A-label roundtrip, IDNA2008 derived properties,
  // CONTEXTJ/CONTEXTO, leading marks and bidi. Passing no output avoids an
  // unnecessary result allocation. It never performs a DNS lookup.
  const int result = validate(
      nullptr, reinterpret_cast<const uint8_t*>(lower.c_str()), nullptr, 0);
  if (!result) return true;
  if (result == -100) throw std::bad_alloc();  // Public IDN2_MALLOC code.
  if (result <= -200 && result > -400)
    return false;  // Encoding/label validity.
  throw SchemaDependencyUnavailable("IDNA2008 backend failed validation");
}

bool CheckSchemaIdnaLabel(std::string_view label) {
  static const IdnaLibrary library;
  return library.Valid(label);
}

}  // namespace q4t::server
