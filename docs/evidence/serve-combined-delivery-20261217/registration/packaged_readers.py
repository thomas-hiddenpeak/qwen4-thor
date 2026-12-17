"""Exercise the exact signed reader bytes with the focused Chat and Responses contracts."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PYTHON = ["tools/examples/test_chat_client.py", "tools/serve_responses/test_stream_client.py"]
NODE = ["tools/examples/js/test_chat_client.mjs", "tools/serve_responses/test_stream_client.mjs"]
HELPERS = ["tools/examples/js/project_profile.mjs", "tools/serve_protocol/sdk.mjs",
           "tools/examples/agent_tools_demo.py", "tools/examples/tool_recovery.py",
           "tools/examples/test_deadline_http.py", "tools/serve_responses/test_eval_client.py",
           "tools/serve_responses/test_eval_pages.mjs"]


def contract(path):
    import gzip
    snapshots = json.loads(gzip.decompress((HERE / "client-tests.json.gz").read_bytes()))
    assert set(snapshots) == {"tools/examples/test_chat_client.py", "tools/examples/js/test_chat_client.mjs"}
    if path not in snapshots:
        return (ROOT / path).read_bytes()
    row = json.loads((HERE.parent / "freeze.json").read_bytes())["changes"][path]
    raw = snapshots[path].encode()
    assert sha256(raw).hexdigest() == row["after"]["sha256"]
    return raw


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def execute(args, cwd, env):
    result = subprocess.run(args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=60)
    if result.returncode:
        print(result.stdout[-3500:], file=sys.stderr)
        raise RuntimeError("Reader contract failure")
    return result.stdout


def capture(sdk):
    roles = json.loads((HERE / "packages.json").read_bytes())
    clients = roles["primary"]["client_files"]
    assert len(clients) == 13 and clients == roles["fallback"]["client_files"]
    for pkg in roles.values():
        directory = Path(pkg["package"])
        assert sha(directory / "manifest.json") == pkg["manifest_sha256"]
        for file, pin in clients.items():
            assert sha(directory / "engine/clients" / file) == pin
    # Both roles ship identical readers. Use a single isolated copy with its real relative imports.
    source = Path(roles["primary"]["package"]) / "engine/clients"
    report = dict(manifests={key: row["manifest_sha256"] for key, row in roles.items()},
                  clients=clients, contracts={p: sha256(contract(p)).hexdigest() for p in PYTHON + NODE + HELPERS})
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp:
        work = Path(temp)
        for file, pin in {**clients, **report["contracts"]}.items():
            location = work / file
            location.parent.mkdir(parents=True, exist_ok=True)
            if file in clients:
                shutil.copyfile(source / file, location)
            else:
                location.write_bytes(contract(file))
            assert sha(location) == pin
        for name in ("tests", "docs"):
            (work / name).symlink_to(ROOT / name, target_is_directory=True)
        env = dict(os.environ, Q4T_TEST_OUTPUT_DIR=str(work / "build"))
        (work / "build").mkdir()
        code = """import sys, unittest
from pathlib import Path
root = Path.cwd()
sys.path[:0] = [str(root / 'tools/examples'), str(root)]
import test_chat_client, chat_client
from tools.serve_responses import test_stream_client, stream_client
assert Path(chat_client.__file__) == root / 'tools/examples/chat_client.py'
assert Path(stream_client.__file__) == root / 'tools/serve_responses/stream_client.py'
suite = unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(test_chat_client.ClientContracts),
                            unittest.defaultTestLoader.loadTestsFromModule(test_stream_client)])
result = unittest.TextTestRunner(verbosity=2).run(suite)
assert result.wasSuccessful() and not result.skipped
"""
        out = execute([sys.executable, "-IB", "-c", code], work, env)
        tests = re.findall(r"^(test_\w+) \(([^ ]+)\) .*? ok$", out, flags=re.M)
        total = int(re.search(r"Ran (\d+) tests", out)[1])
        assert total == len(tests) and len(set(tests)) == total > 0
        report["python"] = dict(tests=total, names=sorted(name for _, name in tests))
        report["evals"] = {}
        eval_suite = """import sys, unittest, openai
from pathlib import Path
root = Path.cwd()
sys.path.insert(0, str(root))
from tools.serve_responses import test_eval_client, eval_client
assert Path(eval_client.__file__) == root / 'tools/serve_responses/eval_client.py'
suite = unittest.defaultTestLoader.loadTestsFromModule(test_eval_client)
result = unittest.TextTestRunner(verbosity=2).run(suite)
assert result.wasSuccessful() and not result.skipped and result.testsRun == 12
print(openai.__version__)
"""
        for key, location in sorted(sdk["sdks"].items()):
            family, version = key.split("-")
            if family == "python":
                out = execute([location, "-IBWignore", "-c", eval_suite], work, env)
                assert out.strip().splitlines()[-1] == version
                names = re.findall(r"^(test_\w+) .*? ok$", out, flags=re.M)
                assert len(set(names)) == 12
                report["evals"][key] = sorted(names)
            else:
                out = execute([sdk["node"], "tools/serve_responses/test_eval_pages.mjs", location, version], work, env)
                report["evals"][key] = json.loads(out)
        report["node"] = {}
        for version in ("6.34.0", "7.47.0"):
            env.update(Q4T_NODE_SDK_DIR=sdk["sdks"]["node-" + version], Q4T_NODE_SDK_VERSION=version)
            out = execute([sdk["node"], "--test", "--test-reporter=tap", *NODE], work, env)
            names = re.findall(r"^ok \d+ - (.+)$", out, re.M)
            assert len(names) == int(re.search(r"^# pass (\d+)", out, re.M)[1]) > 0
            for key in ("fail", "cancelled", "skipped", "todo"):
                assert re.search(r"^# " + key + " 0$", out, re.M)
            report["node"][version] = dict(tests=len(names), names=sorted(names))
    return report


def verify(report):
    roles = json.loads((HERE / "packages.json").read_bytes())
    assert set(roles) == {"primary", "fallback"}
    assert report["manifests"] == {name: pkg["manifest_sha256"] for name, pkg in roles.items()}
    assert all(pkg["client_files"] == report["clients"] for pkg in roles.values())
    assert set(report["contracts"]) == set(PYTHON + NODE + HELPERS)
    assert all(sha256(contract(path)).hexdigest() == pin for path, pin in report["contracts"].items())
    assert set(report["node"]) == {"6.34.0", "7.47.0"}
    assert report["node"]["6.34.0"] == report["node"]["7.47.0"]
    evals = report["evals"]
    assert set(evals) == {"python-"+v for v in ("2.8.1","2.33.0","3.42.1","3.55.1")} | {
        "node-6.34.0", "node-7.47.0"}
    for key, row in evals.items():
        if key.startswith("python-"):
            assert len(set(row)) == 12 and row == evals["python-3.55.1"]
        else:
            assert key == "node-" + row["version"] and row["write_lookups"] == 7
            assert row["foreign_status"] == 404 and row["malformed_posts"] == 4
            assert row["bound_run_requests"] and row["explicit_scope"] and row["repeated_cursor"]
    for record in (report["python"], *report["node"].values()):
        assert record["tests"] == len(record["names"]) and record["tests"] > 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-plan", type=Path)
    args = parser.parse_args()
    output = HERE / "packaged-readers.json"
    if args.sdk_plan:
        result = capture(json.loads(args.sdk_plan.read_bytes()))
        verify(result)
        with output.open("x") as handle:
            json.dump(result, handle, indent=2)
            handle.write("\n")
    else:
        result = json.loads(output.read_bytes())
        verify(result)
    print(result["python"]["tests"], "Python tests and", result["node"]["7.47.0"]["tests"], "tests per Node SDK.")
