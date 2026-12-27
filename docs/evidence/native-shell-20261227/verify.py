"""Offline checks for the bounded native hosted shell experiment."""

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
assert set(host["selected"]) == {
    "src/server/shell_" + part
    for part in [
        "action.cpp",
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
passed = []
for kind in ("legacy", "native"):
    text = (here / f"host-{kind}.txt").read_text()
    assert text.endswith("49 tests, 49 passed, 0 failed, 0 skipped\n")
    cases = re.findall(r"^\[PASS\] (\w+)$", text, re.M)
    assert len(cases) == len(set(cases)) == host["tests"] == 49
    passed.append(set(cases))
assert (
    passed[0] == passed[1]
    and {
        "shell_worker_reads_only_through_the_bound_resource_callback",
        "responses_program_hosted_shell_cancel_fences_files_and_receipt",
        "responses_hosted_shell_streams_real_commands_and_resumes",
    }
    <= passed[1]
)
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
assert set(host["first_pass_differences"]) <= set(case["same"] + case["changed"])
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
interrupted = read("interrupted.json")
initial = check_lease(interrupted, "ENV_ABORT")
assert interrupted["conflict"] == "q4t_host_tests" and not interrupted["gpu_context"]
assert "workflow" not in initial
prior = check_lease(read("first-business.json"), "COMPLETED")
second = check_lease(read("second-business.json"), "COMPLETED")
third = check_lease(read("third-business.json"), "COMPLETED")
assert prior["engine"] == initial["engine"]
result = check_lease(read("business.json"), "COMPLETED")
assert result["engine"] == case["candidate"]
assert len({r["engine"] for r in (prior, second, third, result)}) == 4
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
print(
    "PASS native shell candidate, two host configurations, isolated execution and Responses"
)
