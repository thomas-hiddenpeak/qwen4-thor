"""Bind the counted SDK suites to their named original cases and common helpers."""
import ast
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BASE = "f35af28587c1da60c86aca85c71f34afcf2cda32"
PRODUCT = "428ac1e789204815f1dc53e9739fbd70ae2e88fd"
TESTS = ("tools/serve_responses/test_compact_client.py", "tools/serve_responses/test_program_client.py")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def cases(module):
    return {f"{cls.name}.{test.name}": test for cls in module.body if isinstance(cls, ast.ClassDef)
            for test in cls.body if isinstance(test, (ast.FunctionDef, ast.AsyncFunctionDef))
            and test.name.startswith("test_")}


def digest(node):
    return sha(ast.dump(node, include_attributes=False).encode())


def originals(archive):
    if archive:
        with tarfile.open(HERE / "client-case-sources.tar.gz", "x:gz") as out:
            for rev in (BASE, PRODUCT):
                for name in TESTS:
                    raw = subprocess.check_output(["git", "show", rev + ":" + name], cwd=ROOT)
                    entry = tarfile.TarInfo(rev + "/" + name)
                    entry.size = len(raw)
                    out.addfile(entry, io.BytesIO(raw))
    with tarfile.open(HERE / "client-case-sources.tar.gz") as source:
        return {(rev, name): source.extractfile(rev + "/" + name).read()
                for rev in (BASE, PRODUCT) for name in TESTS}


def capture(*, archive=False):
    blobs = originals(archive)
    docs = HERE.parent.parent
    old = json.loads((docs / "serve-async-tool-flags-20261213/change-validation.json").read_bytes())["inputs"]
    new = json.loads((docs / "serve-tool-history-20261213/change-validation.json").read_bytes())["inputs"]
    result = {}
    for name in TESTS:
        previous, current = (blobs[rev, name] for rev in (BASE, PRODUCT))
        assert sha(previous) == old[name] and sha(current) == new[name]
        before, after = ast.parse(previous), ast.parse(current)
        earlier, later = cases(before), cases(after)
        assert earlier.keys() <= later.keys()
        for key in earlier:
            assert digest(earlier[key]) == digest(later[key])
        extra = sorted(later.keys() - earlier.keys())
        for node in after.body:
            if isinstance(node, ast.ClassDef):
                node.body = [item for item in node.body if node.name + "." + getattr(item, "name", "") not in extra]
        assert ast.dump(before) == ast.dump(after)
        result[name] = dict(previous=sha(previous), current=sha(current), original_cases=sorted(earlier),
                            added_cases=extra, original_module_ast=digest(before))
    assert sum(len(x["original_cases"]) for x in result.values()) == 18
    new_cases = [v for row in result.values() for v in row["added_cases"]]
    assert new_cases == ["ProgramEvents.test_history_preserves_response_and_conversation_custom_item_shapes",
                         "ProgramEvents.test_history_rejects_invalid_flags_and_discovered_children"]
    return dict(previous_commit=BASE, product_commit=PRODUCT, modules=result)


def main():
    result = capture(archive=sys.argv[1:] == ["--capture"])
    record = HERE / "client-case-identities.json"
    if sys.argv[1:] == ["--capture"]:
        if record.exists():
            assert json.loads(record.read_bytes()) == result
            return
        with record.open("x") as output:
            json.dump(result, output, indent=2)
            output.write("\n")
    else:
        assert not sys.argv[1:] and result == json.loads(record.read_bytes())
    print("All 18 original methods and their module helpers are identical, with two specific history cases added.")


if __name__ == "__main__":
    main()
