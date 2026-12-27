"""Offline checks for the native hosted shell default."""

from pathlib import Path
import hashlib
import json
import re

if not __debug__:
    raise SystemExit("Assertions required")
here = Path(__file__).resolve().parent
root = here.parents[2]


def read(path):
    return json.loads((here / path).read_bytes())


def check_lease(row, status):
    assert row["status"] == status and row["released"]
    assert (row["child_returncode"] == 0) == (status == "COMPLETED")
    assert row["lease_inherited_by_child"] and row["compute_backend"] == "nvml"
    assert not row["performance_acceptance"]
    nvml = row["nvml_session"]
    assert (
        nvml["status"] == "OK"
        and nvml["worker_reaped"]
        and nvml["worker_returncode"] == 0
    )
    assert nvml["queries"] == nvml["completed_queries"] > 0
    r = row["result"]
    assert r["starts"] == 1
    assert r["postflight"] == dict(
        installed_unchanged=True, ports_free=True, returncode=0
    )
    return r


host = read("host.json")
case = host["contract"]
assert (
    case["previous"]
    == read("../native-workspace-20261227/host.json")["contract"]["candidate"]
)
assert (
    case["asset"]
    == (root / "src/server/contracts/shell_workspace.sha256").read_text().strip()
)
assert host["arch"] == "aarch64" and "Thor" in host["model"]
assert host["inventory"] == 42 and host["installed"] == dict(
    version=796, intent="STOPPED", unchanged=True
)
assert host["default_cpp"]
assert set(host["selected"]) == {"src/server/contracts/shell_help.inc"} | {
    "src/server/shell_" + part
    for part in [
        "action.cpp",
        "memory.h",
        "builtins.cpp",
        "pattern.cpp",
        "pattern.h",
        "commands.cpp",
        "filters.cpp",
        "language.cpp",
        "workspace.cpp",
        "workspace.h",
    ]
}
assert set(host["excluded"]) == {
    "cmake/workspace_shell.h.in",
    "src/server/contracts/shell_workspace.sha256",
    "src/server/native_shell.cpp",
    "src/server/workspace_shell.js",
}
assert (
    not host["assembly"]["deployment_authorized"]
    and not host["assembly"]["model_actions"]
)
for digest in [
    host["assembly"]["images_sha256"],
    host["engine_manifest"],
    host["control_manifest"],
    case["candidate"],
]:
    assert re.fullmatch("[0-9a-f]{64}", digest)
text = (here / "host-native.txt").read_text()
assert text.endswith("79 tests, 79 passed, 0 failed, 0 skipped\n")
cases = re.findall(r"^\[PASS\] (\w+)$", text, re.M)
assert len(cases) == len(set(cases)) == host["tests"] == 79
previous = read("../native-shell-20261227/host.json")
prior_cases = (here.parent / "native-shell-20261227/host-native.txt").read_text()
assert set(re.findall(r"^\[PASS\] (\w+)$", prior_cases, re.M)) <= set(cases)
assert {
    "shell_memory_reclaims_containers_and_unwinds",
    "shell_memory_exact_boundary_and_sticky_failure",
} <= set(cases)
assert {k: v for k, v in case.items() if k != "candidate"} == {
    k: v for k, v in previous["contract"].items() if k != "candidate"
}
parity = host["parity"]
assert (
    parity["engine"] == case["candidate"]
    and parity["previous"] == case["previous"]
    and parity["asset"] == case["asset"]
)
assert parity["groups"] == dict(
    utility=27,
    composition=30,
    language=70,
    scope=44,
    introspection=28,
    filters=69,
    options=53,
)
assert parity["routes"] == dict(
    same=28,
    corrected=[
        mode + "/" + case
        for mode in ("final", "stream")
        for case in ("private_diagnostic", "nested_diagnostic", "source_input")
    ],
    loop_denied=True,
)
assert parity["identity"] == "help -s" and parity["license"] == "Apache-2.0"
assert len(set(parity["help_topics"])) == len(parity["help_topics"]) == 59
assert set(parity["programs"]) == set(
    "basename cat cut dirname echo false grep head ls mkdir mv printf pwd rm sed sleep sort tail tee tr true uniq wc".split()
)
assert parity["pressure"] == ["file", "two_files", "reuse", "over_budget", "new_worker"]
assert case["changed"] == ["help"] + [
    mode + "/private_" + item
    for mode in ("final", "stream")
    for item in ("sub_break", "sub_continue", "pipe_break", "pipe_continue", "redirect")
]
assert len(case["same"]) == len(set(case["same"])) == 153
for mode in ("stream", "final"):
    assert {
        mode + "/" + item
        for item in (
            "redirect_exit sub_exit sub_status printf_exit sed_inline sed_inline_read "
            "sed_ro grep_substring grep_unknown bad_option mixed mixed_utf8 mixed_timeout "
            "break_output continue_output exit_prior exit_branch break_nested break_branch "
            "sed_suffix sed_multi_edit sed_multi sed_multi_print grep_multi "
            "grep_multi_number continue_channels sub_no_loop sub_capture subshell_break "
            "subshell_continue no_loop_break no_loop_continue subshell_tail sub_tail sub_silent"
        ).split()
    } <= set(case["same"])

assert {
    "timed",
    "budget",
    "binary",
    "sleep",
    "resource",
    "invalid_resource",
    "while_read",
    "sort_key",
    "nested",
    "ro-parent",
    "noclobber",
    "group_exit",
    "rm_invalid",
    "heredoc",
    "function",
} <= set(case["same"])
assert len(case["rejected"]) == len(set(case["rejected"])) == 22
assert {
    "condition_limit",
    "cancel_stream",
    "cancel_terminal",
    "noncanonical",
    "ancestor_is_file",
    "too_large",
    "output",
    "commands",
    "expansion",
    "writable_skill",
} <= set(case["rejected"])
prior = check_lease(read("pre-review.json"), "COMPLETED")
assert (
    prior["engine"]
    == "f36c8b1f7edb4341a756290fd06fd147022add447e98a853649043c0ae12a7b1"
)
result = check_lease(read("business.json"), "COMPLETED")
assert result["engine"] == case["candidate"]

flow = result["workflow"]
assert flow["loop_and_edits"] and flow["scoped_substitution"]
assert flow["exact_nonce"] and flow["frames"] > 0 and flow["stored_replayed"]
assert flow["cancelled"] == "cancelled" and flow["cancelled_prefix"] > 0
assert (
    flow["continued_without_repeat"]
    and flow["single_write"] == "X"
    and flow["uncommitted_file_absent"]
)
assert flow["foreign_status"] == 404 and flow["invalid_replay_status"] == 400
assert (flow["automatic"], flow["direct"]) == ("AUTO", "AUTOWORK")
assert set(flow["digests"]) == set(
    (
        "auto cancel cancel-prefix cancel-replay cancelled capabilities container "
        "count-content direct files-after-cancel files-after-resume foreign forged live replay resumed stored suffix uploaded"
    ).split()
)
assert all(re.fullmatch("[a-f0-9]{64}", s) for s in flow["digests"].values())
assert flow["digests"]["count-content"] == hashlib.sha256(b"X").hexdigest()
assert result["chat"] == dict(http=200, answer="42", finish="stop", ready=True)
print("PASS native shell default, 32 MiB budget, isolated workers and Responses")
