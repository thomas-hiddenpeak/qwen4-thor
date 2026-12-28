// An isolated, single-threaded controller fixture. Opens only ./fixture.
// All credentials and observed generations are synthetic test inputs.
#include "native_resource_observer.h"
#include "q4t/runtime/system_memory.h"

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

Json Tick(Runtime& runtime, std::unique_ptr<Monitor>& monitor,
          std::unique_ptr<resources::BoundMonitor>& bound, const Json& input) {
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
  if (op == "bound") {
    if (!bound)
      bound = std::make_unique<resources::BoundMonitor>(
          runtime, Member(input, "binding"));
    const auto sampled = Now();
    const auto host = q4t::runtime::ReadSystemMemory();
    Check(host.valid, "host sample unavailable");
    auto action =
        bound->Tick(1, Text(input, "capacity"), true,
                    Sample{host.total_bytes, host.available_bytes, sampled});
    Check(action == Action::kHold, "unexpected model switch");
    if (const auto* value = bound->Snapshot()) applied = *value;
  } else if (op == "observe") {
    if (!monitor) {
      std::optional<Domain> domain;
      if (!input.GetBool("host_only"))
        domain = Domain{std::string(64, 'a'), 1000000000, 2000000000, 16};
      monitor = std::make_unique<Monitor>(runtime, domain);
    }
    std::optional<Sample> host;
    if (const auto* value = input.Find("host"); value && !value->IsNull())
      host = Sample{Integer(*value, "total"), Integer(*value, "available"),
                    Integer(*value, "ns")};
    const auto action = monitor->Tick(
        now, {Integer(input, "generation"), Text(input, "capacity"),
              input.GetBool("ready"), host, input.Find("group")});
    switch (action) {
      case Action::kHold:
        applied = String("hold");
        break;
      case Action::kPreparing:
        applied = String("prepare");
        break;
      case Action::kDrain:
        applied = String("drain");
        break;
      case Action::kConfirming:
        applied = String("confirm");
        break;
    }
  } else if (op == "preflight") {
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
    applied = Boolean((!bound || bound->Close()) && runtime.Close());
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
    std::unique_ptr<Monitor> monitor;
    std::unique_ptr<resources::BoundMonitor> bound;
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
        std::cout << Canonical(Tick(*runtime, monitor, bound, input))
                  << std::endl;
      }
    }
    for (int i = 0; runtime && i < 500; ++i) {
      if ((!bound || bound->Close()) && runtime->Close()) return 0;
      usleep(1000);
    }
  } catch (const std::exception& e) {
    std::cerr << e.what() << std::endl;
  }
  return 1;
}
