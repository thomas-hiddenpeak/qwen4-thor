// Test-only synchronous store and owned worker for one synthetic root.
// Production exposes no writable usage command or clock override.
#include <unistd.h>

#include <filesystem>
#include <iostream>
#include <memory>

#include "native_managed_usage.h"
#include "native_recovery.h"
#include "native_usage_runtime.h"

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using profiles::Member;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
constexpr auto kService = "abcdef12-4567-4890-abcd-0123456789ab";

class Fixture {
 public:
  Json Call(const Json& input) {
    const auto op = Text(input, "op");
    if (op == "children") {
      bool empty = false;
      Check(NoChildren(&empty).ok(), "test ownership unknown");
      if (empty) return Unsigned(0);
      std::vector<ProcessRecord> rows;
      Check(OwnDescendants(&rows).ok() && rows.size() == 1 &&
                rows[0].parent == getpid(),
            "expected one direct child");
      return Unsigned(rows[0].identity.pid);
    }
    if (op == "validate") {
      managed_usage::Validate(Member(input, "value"));
      return Boolean(true);
    }
    if (op == "transition") {
      managed_usage::CheckTransition(Member(input, "before"),
                                     Member(input, "after"));
      return Boolean(true);
    }
    if (op == "restore")
      return managed_usage::Restore(Member(input, "value"), Text(input, "boot"),
                                    Integer(input, "now"));
    if (op == "read") return managed_usage::Inspect(path_, kService);
    if (op == "execute")
      return managed_usage::Execute({path_, kService, {}, root_.Get()},
                                    Member(input, "request"),
                                    Integer(input, "now"));
    if (op == "open") {
      Check(!runtime_, "fixture open");
      runtime_ = std::make_unique<managed_usage::Runtime>(
          path_, kService, root_.Get(), Text(input, "boot"));
      return Boolean(true);
    }
    Check(runtime_ != nullptr, "expected fixture");
    if (op == "attach") {
      runtime_->Attach(Integer(input, "generation"), Member(input, "owner"),
                       Integer(input, "barrier"), Integer(input, "now"));
      return Boolean(true);
    }
    if (op == "begun") return Boolean(runtime_->Begun());
    if (op == "detach") return Boolean(runtime_->Detach());
    if (op == "freeze") {
      runtime_->Seal(Member(input, "snapshot"));
      return Boolean(true);
    }
    Check(op == "poll", "unknown operation");
    runtime_->Step(Integer(input, "now"), !input.GetBool("hold"));
    const auto* plan = runtime_->Plan();
    return Object({{"ready", Boolean(plan)},
                   {"exact", Boolean(plan && plan->exact)},
                   {"payload", plan ? String(plan->payload) : Json{}},
                   {"sealed", Boolean(runtime_->Sealed())}});
  }
  ~Fixture() {
    if (!runtime_) return;
    for (int i = 0; i < 1000; ++i) {
      if (runtime_->Detach()) return;
      usleep(1000);
    }
    _exit(2);
  }

 private:
  const std::string path_ =
      (std::filesystem::current_path() / "fixture").string();
  q4t::service::OwnedFd root_ = recovery::StateRoot(path_);
  std::unique_ptr<managed_usage::Runtime> runtime_;
};
}  // namespace

int main() {
  Fixture state;
  for (std::string line; std::getline(std::cin, line);) {
    try {
      Json input;
      Check(w::Parse(line, &input).ok(), "bad request");
      const auto result = Encode(state.Call(input));
      std::cout << result << std::endl;
    } catch (...) {
      std::cout << "null" << std::endl;
    }
  }
}
