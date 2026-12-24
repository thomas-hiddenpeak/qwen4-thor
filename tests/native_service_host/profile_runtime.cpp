// An isolated, single-threaded controller fixture. Opens only ./fixture.
// All credentials and observed generations are synthetic test inputs.
#include "native_profile_runtime.h"

#include <unistd.h>

#include <filesystem>
#include <iostream>
#include <memory>
#include <stdexcept>

namespace {
using namespace q4t::service;
using namespace q4t::service::native;
using namespace q4t::service::native::profiles;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;

Json Tick(Runtime& runtime, const Json& input) {
  auto op = Text(input, "op");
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
  const auto now = Integer(input, "ns");
  Json applied, preflight;
  if (op == "preflight") {
    auto decision =
        runtime.Preflight(now,
                          {Integer(input, "total"), Integer(input, "available"),
                           Integer(input, "sample")},
                          {Integer(input, "floor_total"),
                           Integer(input, "primary"), Integer(input, "light")},
                          input.GetBool("fault"), Integer(input, "generation"));
    preflight = Object({{"ready", Boolean(decision.ready)},
                        {"target", String(decision.target)},
                        {"reason", String(decision.reason)}});
  } else if (op == "close") {
    applied = Boolean(runtime.Close());
  } else if (op == "park") {
    applied = Boolean(runtime.Park());
  } else if (op == "unpark") {
    runtime.Unpark();
  } else {
    runtime.Step(now, !input.GetBool("freeze"));
    if (op == "switch") {
      applied = Boolean(runtime.PrepareSwitch(Text(input, "target"),
                                              Text(input, "reason"),
                                              Integer(input, "generation")));
    } else if (op == "confirm") {
      applied = Boolean(runtime.Confirm(Integer(input, "generation"),
                                        Text(input, "capacity")));
    } else {
      Check(op == "step", "wrong operation");
    }
  }
  const auto* ready = runtime.Ready();
  return Object({{"result", applied},
                 {"preflight", preflight},
                 {"reason", String(runtime.Reason())},
                 {"state", ready ? *ready : Json{}}});
}
}  // namespace

int main() {
  try {
    std::unique_ptr<Runtime> runtime;
    for (std::string line; std::getline(std::cin, line);) {
      Json input;
      Check(w::Parse(line, &input).ok(), "invalid fixture input");
      if (!runtime) {
        const auto path =
            (std::filesystem::current_path() / "fixture").string();
        auto root = Directory(path);
        runtime = std::make_unique<Runtime>(
            Binding{path, Text(input, "id"), Member(input, "bindings"),
                    root.Get()},
            Text(input, "boot"));
        std::cout << "true" << std::endl;
      } else {
        std::cout << Canonical(Tick(*runtime, input)) << std::endl;
      }
    }
    for (int i = 0; runtime && i < 500; ++i) {
      if (runtime->Close()) return 0;
      usleep(1000);
    }
  } catch (const std::exception& e) {
    std::cerr << e.what() << std::endl;
  }
  return 1;
}
