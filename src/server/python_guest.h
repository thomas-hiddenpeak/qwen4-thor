// CPython 3.12 ABI used by the disposable guest process. Keep the engine
// independent of libpython and its development headers. No object layout,
// Python macros or host-source strings cross this boundary.
#pragma once

#include <dlfcn.h>

#include <cstddef>
#include <cstdint>
#include <initializer_list>
#include <string>
#include <string_view>
#include <utility>

namespace q4t::server::detail::guest {
struct Object;
using Ptr = Object*;
using Size = std::ptrdiff_t;
using Handler = Ptr (*)(Ptr, Ptr, Ptr);

// PyMethodDef with the METH_VARARGS | METH_KEYWORDS calling convention.
struct Method {
  const char* name;
  Handler handler;
  int flags = 0x1 | 0x2;
  const char* doc = nullptr;
};

#define Q4T_GUEST_API(X)                                   \
  X(void, Py_InitializeEx, int)                            \
  X(void, Py_SetPath, const wchar_t*)                      \
  X(void, Py_DecRef, Ptr)                                  \
  X(void, Py_IncRef, Ptr)                                  \
  X(Ptr, PyImport_ImportModule, const char*)               \
  X(Ptr, PyObject_GetAttrString, Ptr, const char*)         \
  X(int, PyObject_SetAttrString, Ptr, const char*, Ptr)    \
  X(int, PyObject_IsTrue, Ptr)                             \
  X(int, PyObject_IsInstance, Ptr, Ptr)                    \
  X(Ptr, PyObject_Str, Ptr)                                \
  X(Ptr, PyObject_Type, Ptr)                               \
  X(Ptr, PyObject_Call, Ptr, Ptr, Ptr)                     \
  X(Ptr, PyObject_CallObject, Ptr, Ptr)                    \
  X(Ptr, PyObject_GetIter, Ptr)                            \
  X(Ptr, PyIter_Next, Ptr)                                 \
  X(Ptr, PyCFunction_NewEx, Method*, Ptr, Ptr)             \
  X(Ptr, PyInstanceMethod_New, Ptr)                        \
  X(Ptr, PyCapsule_New, void*, const char*, void (*)(Ptr)) \
  X(void*, PyCapsule_GetPointer, Ptr, const char*)         \
  X(Ptr, PyErr_Occurred)                                   \
  X(void, PyErr_SetString, Ptr, const char*)               \
  X(void, PyErr_SetObject, Ptr, Ptr)                       \
  X(Ptr, PyErr_GetRaisedException)                         \
  X(Ptr, PyErr_NoMemory)                                   \
  X(Ptr, PyUnicode_FromStringAndSize, const char*, Size)   \
  X(const char*, PyUnicode_AsUTF8AndSize, Ptr, Size*)      \
  X(Ptr, PyUnicode_Substring, Ptr, Size, Size)             \
  X(Ptr, PyLong_FromLongLong, long long)                   \
  X(Ptr, PyLong_FromString, const char*, char**, int)      \
  X(long long, PyLong_AsLongLong, Ptr)                     \
  X(Ptr, PyFloat_FromDouble, double)                       \
  X(double, PyFloat_AsDouble, Ptr)                         \
  X(Ptr, PyBool_FromLong, long)                            \
  X(Ptr, PyBytes_FromStringAndSize, const char*, Size)     \
  X(Ptr, PyBytes_FromObject, Ptr)                          \
  X(int, PyBytes_AsStringAndSize, Ptr, char**, Size*)      \
  X(Ptr, PyTuple_New, Size)                                \
  X(Size, PyTuple_Size, Ptr)                               \
  X(int, PyTuple_SetItem, Ptr, Size, Ptr)                  \
  X(Ptr, PyTuple_GetItem, Ptr, Size)                       \
  X(Ptr, PyList_New, Size)                                 \
  X(int, PyList_Append, Ptr, Ptr)                          \
  X(Ptr, PyDict_New)                                       \
  X(int, PyDict_SetItem, Ptr, Ptr, Ptr)                    \
  X(int, PyDict_SetItemString, Ptr, const char*, Ptr)      \
  X(Ptr, PyDict_GetItemString, Ptr, const char*)           \
  X(int, PyDict_Next, Ptr, Size*, Ptr*, Ptr*)              \
  X(Ptr, PyOS_FSPath, Ptr)                                 \
  X(Ptr, PyMemoryView_FromObject, Ptr)                     \
  X(Size, PyObject_Size, Ptr)                              \
  X(int, PySequence_SetSlice, Ptr, Size, Size, Ptr)        \
  X(Ptr, PyEval_EvalCode, Ptr, Ptr, Ptr)

struct Api {
#define Q4T_DECLARE(result, name, ...) result (*name)(__VA_ARGS__) = nullptr;
  Q4T_GUEST_API(Q4T_DECLARE)
#undef Q4T_DECLARE
  Ptr none = nullptr;
  bool Load() {
    auto* lib = dlopen("libpython3.12.so.1.0", RTLD_NOW | RTLD_GLOBAL);
    if (!lib) return false;
#define Q4T_BIND(result, name, ...)                           \
  name = reinterpret_cast<decltype(name)>(dlsym(lib, #name)); \
  if (!name) return false;
    Q4T_GUEST_API(Q4T_BIND)
#undef Q4T_BIND
    none = static_cast<Ptr>(dlsym(lib, "_Py_NoneStruct"));
    if (!none) return false;
    for (const char* flag :
         {"Py_IsolatedFlag", "Py_IgnoreEnvironmentFlag", "Py_NoSiteFlag",
          "Py_DontWriteBytecodeFlag", "Py_UTF8Mode"}) {
      auto* setting = static_cast<int*>(dlsym(lib, flag));
      if (!setting) return false;
      *setting = 1;
    }
    Py_SetPath(L"/usr/lib/python3.12:/usr/lib/python3.12/lib-dynload");
    Py_InitializeEx(0);
    return true;
  }
};
#undef Q4T_GUEST_API

// One invocation, one thread, one exec. No interpreter state is reused.
inline Api api;
struct Raised {};
inline void Check(int result) {
  if (result < 0) throw Raised{};
}
class Ref {
 public:
  explicit Ref(Ptr object) : object_(object) {
    if (!object) throw Raised{};
  }
  Ref(const Ref&) = delete;
  Ref& operator=(const Ref&) = delete;
  Ref(Ref&& other) noexcept : object_(other.Release()) {}
  ~Ref() {
    if (object_) api.Py_DecRef(object_);
  }
  operator Ptr() const { return object_; }
  Ptr Release() { return std::exchange(object_, nullptr); }

 private:
  Ptr object_;
};

inline Ref Retain(Ptr obj) {
  if (!obj) throw Raised{};
  api.Py_IncRef(obj);
  return Ref(obj);
}
inline Ref None() { return Retain(api.none); }
inline Ref Str(std::string_view s) {
  return Ref(
      api.PyUnicode_FromStringAndSize(s.empty() ? "" : s.data(), s.size()));
}
inline std::string Text(Ptr obj) {
  Size n = 0;
  const char* data = api.PyUnicode_AsUTF8AndSize(obj, &n);
  if (!data) throw Raised{};
  return {data, static_cast<size_t>(n)};
}
inline Ref Integer(int64_t n) { return Ref(api.PyLong_FromLongLong(n)); }
inline Ref Bool(bool b) { return Ref(api.PyBool_FromLong(b)); }
inline bool Truth(Ptr obj) {
  int value = api.PyObject_IsTrue(obj);
  Check(value);
  return value;
}
inline bool Instance(Ptr obj, Ptr type) {
  int value = api.PyObject_IsInstance(obj, type);
  Check(value);
  return value;
}
inline int64_t Index(Ptr obj) {
  auto value = api.PyLong_AsLongLong(obj);
  if (value == -1 && api.PyErr_Occurred()) throw Raised{};
  return value;
}
inline Ref Import(const char* name) {
  return Ref(api.PyImport_ImportModule(name));
}
inline Ref Get(Ptr obj, const char* key) {
  return Ref(api.PyObject_GetAttrString(obj, key));
}
inline void Set(Ptr obj, const char* key, Ptr value) {
  Check(api.PyObject_SetAttrString(obj, key, value));
}
inline Ref Tuple(std::initializer_list<Ptr> values) {
  Ref tuple(api.PyTuple_New(values.size()));
  Size i = 0;
  for (auto value : values) {
    Check(api.PyTuple_SetItem(tuple, i++, Retain(value).Release()));
  }
  return tuple;
}
inline Ref Call(Ptr fn, std::initializer_list<Ptr> values = {},
                Ptr kw = nullptr) {
  auto args = Tuple(values);
  return Ref(kw ? api.PyObject_Call(fn, args, kw)
                : api.PyObject_CallObject(fn, args));
}
inline Ref Dict() { return Ref(api.PyDict_New()); }
inline void Put(Ptr dict, const char* key, Ptr value) {
  Check(api.PyDict_SetItemString(dict, key, value));
}
inline Ref Function(Method& method) {
  return Ref(api.PyCFunction_NewEx(&method, nullptr, nullptr));
}

// Only these adapters can return into CPython. Always preserve the pending
// exception when an API operation fails. C++ exceptions stay in the worker.
template <Ref (*HandlerFn)(Ptr, Ptr)>
Ptr Dispatch(Ptr, Ptr args, Ptr keywords) noexcept {
  try {
    return HandlerFn(args, keywords).Release();
  } catch (...) {
    if (!api.PyErr_Occurred()) api.PyErr_NoMemory();
    return nullptr;
  }
}
}  // namespace q4t::server::detail::guest
