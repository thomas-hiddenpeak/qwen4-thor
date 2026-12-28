// Test-only adapter. The journal fixture runs in a new private directory
// with one fixed synthetic service identity. No managed installation paths.
#include <filesystem>
#include <iostream>

#include "native_managed_version.h"
#include "native_outer.h"
#include "native_recovery.h"
#include "native_resource.h"
#include "native_selection.h"

namespace {
using namespace q4t::service::native;
using namespace q4t::service::native::profiles;
using w::Boolean;
using w::Object;
using w::String;
using w::Unsigned;
Json Result(const Decision& d) {
  return Object({{"ready", Boolean(d.ready)},
                 {"target", d.target.empty() ? Json{} : String(d.target)},
                 {"reason", String(d.reason)}});
}
Json Evaluate(const Json& request) {
  const auto op = Text(request, "op");
  if (op == "version")
    return versions::Advance(Member(request, "value"),
                             Member(request, "request"), Text(request, "boot"));
  if (op == "version-replay") {
    const auto path = (std::filesystem::current_path() / "fixture").string();
    auto root = recovery::StateRoot(path);
    versions::Journal journal({path, Text(request, "service"), {}, root.Get()},
                              true);
    journal.Replay();
    return journal.Current();
  }
  if (op.starts_with("outer-")) {
    constexpr auto id = "00000000-0000-0000-0000-000000000001";
    const auto path = (std::filesystem::current_path() / "fixture").string();
    if (op == "outer-inspect") return outer::Inspect(path, id);
    if (op == "outer-transition") {
      outer::CheckTransition(Member(request, "previous"),
                             Member(request, "candidate"));
      return Boolean(true);
    }
    const Stamp now{Text(request, "boot"), Integer(request, "ns")};
    if (op == "outer-initial") return outer::Initial(id, now);
    const auto& args = Member(request, "args");
    const auto action = Text(request, "operation");
    if (op == "outer-change")
      return outer::Change(Member(request, "value"), action, args, now);
    Check(op == "outer-commit", "unknown outer fixture operation");
    auto root = recovery::StateRoot(path);
    return outer::Commit(path, id, root.Get(), Integer(request, "revision"),
                         Text(request, "id"), action, args, now);
  }
  static std::unique_ptr<SelectionLease> lease;
  if (op == "release") {
    lease.reset();
    return Boolean(true);
  }
  if (op == "capacity") {
    Check(lease != nullptr, "missing test lease");
    const auto& policy = Member(request, "policy");
    Decision d{true, LaunchProfile(policy), "qualified_capacity"};
    if (request.Has("decision")) {
      const auto& value = Member(request, "decision");
      d = {Flag(value, "ready"), Text(value, "target"), Text(value, "reason")};
    }
    return String(lease->Capacity(policy, Integer(request, "generation"), d));
  }
  if (op == "read" || op == "write" || op == "hold") {
    Binding b{(std::filesystem::current_path() / "fixture").string(),
              "00000000-0000-0000-0000-000000000001",
              Member(request, "bindings")};
    if (op == "read") return Inspect(b);
    if (op == "hold") {
      lease = std::make_unique<SelectionLease>(b);
      return lease->Current();
    }
    return Execute(b, Member(request, "request"));
  }
  const auto& v = Member(request, "value");
  if (op == "resource-successor") {
    resources::Successor(v, Member(request, "next"), Text(request, "boot"));
    return Boolean(true);
  }
  if (op == "resource") {
    const auto domain = resources::Validate(v);
    return Object({{"digest", String(domain.binding_sha256)},
                   {"high", Unsigned(domain.high_bytes)},
                   {"maximum", Unsigned(domain.max_bytes)},
                   {"tasks", Unsigned(domain.max_tasks)}});
  }
  if (op == "counters") return resources::Counters(Text(request, "value"));
  if (op == "validate") {
    ValidatePolicy(v);
    return String(LaunchProfile(v));
  }
  if (op == "transition") {
    CheckTransition(v, Member(request, "next"));
    return Boolean(true);
  }
  if (op == "cold") {
    const auto& f = Member(request, "floors");
    return Result(
        Cold(v, Member(request, "bindings"),
             {Integer(request, "total"), Integer(request, "available")},
             {Integer(f, "total"), Integer(f, "primary"), Integer(f, "light"),
              f.Has("bootstrap") ? Integer(f, "bootstrap") : 0},
             request.GetBool("fault")));
  }
  if (op == "assess") {
    Detector detector(v, Member(request, "bindings"));
    Json results;
    results.type = Json::Type::kArray;
    for (const auto& row : Member(request, "samples").array) {
      std::optional<Sample> sample;
      if (row.GetBool("valid"))
        sample = Sample{Integer(row, "total"), Integer(row, "free"),
                        Integer(row, "at")};
      auto d =
          detector.Assess(Text(row, "selected"), sample, Integer(row, "now"));
      if (d) {
        results.array.push_back(Object(
            {{"reason", String(d->reason)}, {"target", String(d->target)}}));
      } else {
        results.array.emplace_back();
      }
    }
    return results;
  }
  const Stamp stamp{Text(request, "boot"), Integer(request, "ns")};
  if (op == "resume") return Resume(v, stamp);
  if (op == "prepare")
    return Prepare(v, stamp, Text(request, "target"), Text(request, "reason"),
                   Text(request, "id"), Integer(request, "generation"));
  Check(op == "finish", "unknown test operation");
  return Finish(v, stamp, Integer(request, "generation"),
                Text(request, "capacity"));
}
}  // namespace

int main() {
  for (std::string line; std::getline(std::cin, line);) {
    try {
      Json request;
      Check(w::Parse(line, &request).ok(), "invalid test request");
      std::cout << Canonical(Evaluate(request)) << std::endl;
    } catch (const std::exception& e) {
      std::cout << Canonical(Object({{"error", String(e.what())}}))
                << std::endl;
    }
  }
}
