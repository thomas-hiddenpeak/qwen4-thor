"""Run the frozen offline SDK matrix against each sealed distribution."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BASE = HERE.parents[1]
STANDALONE = BASE / "serve-readers-standalone-20261215"
HISTORY = BASE / "serve-responses-usage-reader-20261215"
READERS = Path("tools/serve_responses")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def capture(role, pkg, plan, compiler, expected):
    tool = runpy.run_path(str(STANDALONE / "qualify.py"))
    actor = runpy.run_path(str(tool["ASSISTANTS"] / "cases.py"))
    sdks = actor["SDKS"]
    client = pkg / "engine/clients"
    assert digest(pkg / "manifest.json") == read(HERE / "packages.json")[role]["manifest_sha256"]
    for name, pin in expected["members"].items():
        if name != "LICENSE":
            assert digest(client / name) == pin
    rows = {}
    for label, (script, _, good, bad) in tool["CASES"].items():
        fixtures = runpy.run_path(str(script))["cases"]()
        for key in (good, bad):
            rows[label + "/" + key] = fixtures[key]
    driver = runpy.run_path(str(HISTORY / "replay.py"))
    responses = driver["capture"](plan, client / READERS, rows)
    assert responses == expected["responses"]
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        work = Path(tmp)
        (work / "client").symlink_to(client, target_is_directory=True)
        with ThreadPoolExecutor(max_workers=3) as pool:
            def run(sdk):
                return tool["check_runs"](work, sdk, plan, actor, compiler)
            runs = dict(zip(sdks, pool.map(run, sdks)))
    assert runs == expected["assistants"]
    version = subprocess.check_output([plan["node"], compiler, "--version"], text=True).strip()
    assert version == expected["typescript"]
    return dict(manifest=digest(pkg / "manifest.json"), responses=responses,
                assistants=runs, typescript=version, model_starts=0)


def verify(data, expected):
    packages = read(HERE / "packages.json")
    assert data.keys() == packages.keys() == {"primary", "fallback"}
    for role, captured in data.items():
        assert captured["manifest"] == packages[role]["manifest_sha256"]
        for k in ("assistants", "responses", "typescript"):
            assert captured[k] == expected[k]
        assert captured["model_starts"] == 0
        results = captured["responses"]["results"]
        assert results.keys() == captured["assistants"].keys() and len(results) == 6
        for sdk in results:
            assert len(results[sdk]) == 10 and len(captured["assistants"][sdk]["cases"]) == 6
        for name, pin in expected["members"].items():
            if name != "LICENSE":
                assert packages[role]["client_files"][name] == pin


if __name__ == "__main__":
    file = HERE / "readers.json"
    expected = read(STANDALONE / "qualified.json")
    if sys.argv[1:]:
        action, sdk, compiler = sys.argv[1:]
        assert action == "--capture" and not file.exists()
        plan = read(Path(sdk))
        data = {role: capture(role, Path(pkg["package"]), plan, Path(compiler), expected)
                for role, pkg in read(HERE / "packages.json").items()}
        verify(data, expected)
        with file.open("x") as dest:
            json.dump(data, dest, indent=2)
            dest.write("\n")
    verify(read(file), expected)
    print("Both sealed readers matched all 6 SDKs for 10 Responses and 6 Assistants cases each.")
