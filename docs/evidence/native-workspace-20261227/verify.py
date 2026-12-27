"""Verify the scoped Thor receipts offline, without importing an interpreter VM."""

import hashlib
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("Assertions required")

here = Path(__file__).resolve().parent
root = here.parents[2]


def read(name):
    return json.loads((here / name).read_bytes())


host = read("host.json")
contract = host["contract"]
lease = read("business.json")
assert "Thor" in host["model"] and host["arch"] == "aarch64"
assert host["inventory"] == 42
assert host["installed"] == dict(version=796, intent="STOPPED", before_after_equal=True)
for name, digest in host["sources"].items():
    assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
assert set(host["sources"]) == {
    "src/server/native_python.cpp",
    "src/server/python_guest.h",
    "src/server/program_vm.cpp",
}
assert (
    contract["previous"]
    == read("../native-sip-audio-20261227/host.json")["selection"]["engine_sha256"]
)
assert (
    len(
        {
            contract["previous"],
            host["first_encoding_mismatch"]["engine"],
            contract["candidate"],
        }
    )
    == 3
)
assert host["first_encoding_mismatch"]["case"] == "source_utf8"
assembly = host["assembly"]
assert not assembly["deployment_authorized"] and not assembly["model_actions"]
for key in (
    host["control_manifest"],
    host["engine_manifest"],
    assembly["images_sha256"],
    contract["candidate"],
    host["first_encoding_mismatch"]["engine"],
):
    assert re.fullmatch("[a-f0-9]{64}", key)
names = set(contract["cases"])
assert {
    "double_root",
    "double_parent",
    "triple_root",
    "bytes_path",
    "bad_mode",
    "builtins",
    "grade_builtin",
    "serial_names/0",
    "serial_names/1",
} <= names
assert len(names) == len(contract["cases"]) == 55
assert {v for v in names if v.startswith("reject/")} == {
    "reject/" + k
    for k in (
        "duplicate",
        "not_canonical",
        "bad_root",
        "skill_writable",
        "bad_encoding",
    )
}
assert {
    "serial/2",
    "parallel/2",
    "serial_mutation/1",
    "source_utf8",
    "source_nul",
    "blocked_touch",
    "grade_int",
    "grade_invalid",
    "directories",
    "csv_zip",
    "file_bound",
    "count_bound",
    "total_bound",
} < names
transcript = (here / "host-tests.txt").read_text()
assert transcript.endswith("73 tests, 73 passed, 0 failed, 0 skipped\n")
passed = re.findall(r"^\[PASS\] (\w+)$", transcript, re.M)
assert len(set(passed)) == len(passed) == host["tests"] == 73
assert {
    "hosted_python_workspace_native_handles_and_log_limit",
    "program_worker_serial_replay_freezes_clock_and_preserves_causality",
} <= set(passed)
assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
assert lease["compute_backend"] == "nvml" and not lease["performance_acceptance"]
assert lease["lease_inherited_by_child"] and lease["released"]
nvml = lease["nvml_session"]
assert (
    nvml["status"] == "OK" and nvml["worker_reaped"] and nvml["worker_returncode"] == 0
)
assert nvml["queries"] == nvml["completed_queries"] > 0
prior = read("first-business.json")
assert prior["status"] == "COMPLETED" and prior["released"]
assert prior["result"]["engine"] != contract["candidate"]
result = lease["result"]
assert result["engine"] == contract["candidate"] and result["starts"] == 1
workflow = result["workflow"]
assert workflow["frames"] > 1 and workflow["resume_frames"] > 1
assert workflow["generated_responses"] == 2 and workflow["exact_nonce"]
assert workflow["stored_tools_private"] and workflow["foreign_status"] == 404
assert workflow["committed_counter"] == "X"
requests = workflow["requests"]
assert [r["name"] for r in requests] == [
    "file",
    "initial",
    "stored",
    "replay",
    "foreign",
    "resume",
    "container",
    "files",
    "count",
]
for row in requests:
    assert row["status"] == (404 if row["name"] == "foreign" else 200)
    assert re.fullmatch("[a-f0-9]{64}", row["sha256"])
assert requests[-1]["sha256"] == hashlib.sha256(b"X").hexdigest()
assert result["chat"] == dict(http=200, answer="42", finish="stop", ready=True)
assert result["postflight"] == dict(
    installed_unchanged=True, ports_free=True, returncode=0
)
print("PASS workspace workers, program replay, nine workflow requests and Chat")
