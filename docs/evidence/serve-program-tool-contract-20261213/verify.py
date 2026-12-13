"""Verify the saved matrix, or repeat it with the locally installed SDKs and tsc."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import check_originals, patch_items, records

SDK_PYTHON = ("2.8.1", "2.33.0", "3.42.1", "3.55.1")
SDK_NODE = ("6.34.0", "7.47.0")
CLIENT = Path("tools/serve_responses")
CHANGED = tuple(CLIENT / name for name in ("program_client.py", "compact_client.py", "stream_client.d.mts"))
REGISTRY = HERE.parent / "serve-integrated-recovery-release-20261213/registration/packages.json"
COMPILER = HERE.parent / "serve-node-compaction-type-20261212/node.json"
RESULT = HERE / "matrix.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def execute(args, **options):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=60, **options)


def python_row(exe, shipped):
    actor = HERE / "python_reader.py"
    command = [exe, "-IBWignore"]
    transport = json.loads(execute([*command, actor]))
    contrast = json.loads(execute([*command, actor, shipped / CHANGED[0]]))
    unit = ('import sys,unittest; sys.path.insert(0,"."); unittest.main(module=None,argv='
            '["test","tools.serve_responses.test_compact_client","tools.serve_responses.test_program_client"])')
    output = execute([*command, "-c", unit], stderr=subprocess.STDOUT)
    assert output.strip().endswith("OK") and "skipped" not in output
    return dict(transport=transport, contrast=contrast, units=int(re.search(r"Ran (\d+) tests", output)[1]))


def node_row(version, pkg, node, compiler, shipped, payload):
    assert read(pkg / "package.json")["version"] == version
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        stage = Path(tmp)
        (stage / "node_modules").mkdir()
        (stage / "node_modules/openai").symlink_to(pkg, target_is_directory=True)
        for file in ("consumer.mts", "controls.mts"):
            shutil.copyfile(HERE / file, stage / file)
        flags = [node, compiler, "--pretty", "false", "--strict", "--target", "es2022", "--module",
                 "nodenext", "--moduleResolution", "nodenext", "--skipLibCheck", "--outDir", stage / "dist"]
        shutil.copyfile(shipped / CHANGED[2], stage / "stream_client.d.mts")
        before = subprocess.run([*flags, "--noEmit", stage / "consumer.mts"], cwd=stage, text=True,
                                capture_output=True, timeout=60)
        assert before.returncode in (0, 2) and not before.stderr
        diagnostics = re.findall(r"^.*error (TS\d+): (.*)$", before.stdout, re.M)
        shutil.copyfile(ROOT / CHANGED[2], stage / "stream_client.d.mts")
        sources = [stage / "consumer.mts", stage / "controls.mts"]
        if version == SDK_NODE[-1]:
            native = stage / "native.mts"
            native.write_text("import type {Response,ResponseStreamEvent} from 'openai/resources/responses/responses.mjs';\n"
                              "import type {Resource,Event} from './consumer.mjs';\n"
                              "declare const r: Resource,e: Event,n: Response,s: ResponseStreamEvent;\n"
                              "const modern: Response=r, ordinary: Resource=n, event: ResponseStreamEvent=e, compat: Event=s;\n")
            sources.append(native)
        execute([*flags, *sources])
        transport = json.loads(execute([node, HERE / "node_reader.mjs", pkg, stage / "dist/consumer.mjs"],
                                       input=json.dumps(payload)))
    return dict(transport=transport, before_errors=diagnostics, controls=4,
                sdk_types=sha(pkg / "resources/responses/responses.d.mts"))


def capture(plan, compiler, shipped):
    registry = read(REGISTRY)
    # Require exact rev776 reader bytes, including in a separately mounted bundle.
    for path in CHANGED:
        assert sha(shipped / path) == registry["primary"]["client_files"][str(path)]
    compiler = compiler.resolve()
    rows = records()
    return dict(originals=check_originals(rows), source={str(path): sha(ROOT / path) for path in CHANGED},
                registered={str(path): sha(shipped / path) for path in CHANGED},
                compiler=execute([plan["node"], compiler, "--version"]).strip(),
                compiler_sha256=sha(compiler.parents[1] / "lib/_tsc.js"),
                python={v: python_row(plan["sdks"]["python-" + v], shipped) for v in SDK_PYTHON},
                node={v: node_row(v, Path(plan["sdks"]["node-" + v]).resolve(), plan["node"], compiler,
                                  shipped, dict(rows=rows, patch=patch_items())) for v in SDK_NODE})


def verify(matrix):
    original = check_originals(records())
    assert matrix["originals"] == original and len(original) == 6
    assert [v["events"] for v in original.values()] == [0, 8, 0, 49, 0, 0]
    assert len(patch_items()) == 2
    pins, registry = read(COMPILER), read(REGISTRY)
    assert all(matrix[key] == pins[key] for key in ("compiler", "compiler_sha256"))
    assert matrix["source"] == {str(path): sha(ROOT / path) for path in CHANGED}
    for path, digest in matrix["registered"].items():
        assert all(role["client_files"][path] == digest for role in registry.values())
        assert digest != matrix["source"][path]
    assert matrix["registered"].keys() == matrix["source"].keys()
    assert set(matrix["python"]) == set(SDK_PYTHON) and set(matrix["node"]) == set(SDK_NODE)
    expected = dict(function="read", custom="read", invalid_nested_mode="literal_error", typed_patch_caller=True)
    for version, stats in matrix["python"].items():
        assert stats["units"] == 15
        assert stats["transport"] == dict(version=version, native_types=version in SDK_PYTHON[2:],
                                          sync=6, asynchronous=6, events_per_transport=57, patch_items=2)
        contrast = stats["contrast"]
        assert contrast["version"] == version and contrast["after"] == expected
        old = expected.copy()
        if version == "2.8.1":
            old = dict(function=["union_tag_invalid", ["tools", 1]], custom=["union_tag_invalid", ["tools", 1]],
                       invalid_nested_mode="union_tag_invalid", typed_patch_caller=False)
        if version == "2.33.0":
            old.update(invalid_nested_mode="accepted", typed_patch_caller=False)
        assert contrast["before"] == old
    for version, stats in matrix["node"].items():
        assert stats["transport"] == dict(version=version, requests=6, events=57, patch_items=2)
        assert stats["controls"] == 4 and stats["sdk_types"] == pins["sdks"]["node-" + version]["sdk_types_sha256"]
        errors = stats["before_errors"]
        if version == SDK_NODE[0]:
            assert {code for code, _ in errors} == {"TS2339", "TS2367"}
            assert all(any(field in message for _, message in errors)
                       for field in ("'allowed_callers'", "'caller'", "'output_schema'"))
        else:
            assert not errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-plan", type=Path, help="six installed SDK paths and a Node interpreter")
    parser.add_argument("--compiler", type=Path, default=ROOT / "build/stored-tool-wire/compiler/node_modules/typescript/bin/tsc")
    parser.add_argument("--registered-clients", type=Path, help="rev776 engine/clients directory")
    parser.add_argument("--write", type=Path, help="write the newly observed matrix to this path")
    args = parser.parse_args()
    if args.write and not args.sdk_plan:
        parser.error("--write requires an actual SDK run with --sdk-plan")
    if args.sdk_plan:
        (ROOT / "build").mkdir(exist_ok=True)
        shipped = args.registered_clients or Path(read(REGISTRY)["primary"]["package"]) / "engine/clients"
        matrix = capture(read(args.sdk_plan), args.compiler, shipped)
    else:
        matrix = read(RESULT)
    verify(matrix)
    if args.write:
        args.write.write_text(json.dumps(matrix, ensure_ascii=False, indent=2) + "\n")
    print("Four Python and two Node releases; 60 SDK requests on original wire; 60 focused unit runs.")
