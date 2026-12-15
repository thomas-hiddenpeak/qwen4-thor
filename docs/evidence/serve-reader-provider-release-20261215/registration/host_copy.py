"""Exercise the host's protected copy using both sealed source inventories."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PROVIDER = HERE.parents[1] / "serve-manual-host-admission-20261215"
OBSERVED = HERE / "host-copy.json"


def read(path):
    return json.loads(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def protected_test(plans):
    assert os.getuid() == 0 and sys.flags.isolated
    os.umask(0o077)
    result = {}
    with tempfile.TemporaryDirectory(prefix="q4t-host-source-", dir="/run") as name:
        directory = Path(name)
        assert directory.stat().st_uid == 0
        private = directory / "manager"
        # Load the installer only after all its files are pinned and root-owned.
        bootstrap = plans["primary"]
        for key, pin in bootstrap["sources"].items():
            assert key.startswith("tools/") and ".." not in Path(key).parts
            source = Path(bootstrap["package"]) / "source" / key
            assert source.resolve(strict=True) == source and source.is_file()
            with source.open("rb") as stream:
                body = stream.read(4194305)
            assert len(body) <= 4194304 and digest(body) == pin
            target = private / key
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                out.write(body)
        sys.path.insert(0, str(private))
        from tools.serve_recovery import host_artifact as artifact
        assert Path(artifact.__file__).is_relative_to(private)
        for role, plan in plans.items():
            chosen = artifact.selection(plan["package"], plan["manifest"])
            assert chosen["sources"] == plan["sources"] == bootstrap["sources"]
            location = directory / role
            location.mkdir(mode=0o700)
            artifact.prepare(location, chosen)
            source = artifact.verify(location, chosen)
            entry = source / "tools/serve_recovery/host_entry.py"
            original = entry.read_bytes()
            # A copy of the script with a different body and unchanged mode
            # must be rejected even if the manifest itself remains untouched.
            entry.write_bytes(original + b"\n")
            try:
                artifact.verify(location, chosen)
            except ValueError as error:
                assert "host artifact digest differs" in str(error)
            else:
                raise AssertionError("modified entry accepted")
            entry.write_bytes(original)
            artifact.verify(location, chosen)
            result[role] = dict(manifest=plan["manifest"], sources=len(chosen["sources"]),
                                entry=digest(original), tamper_refused=True, restored=True)
    assert not directory.exists()
    return dict(roles=result, temporary_copy_removed=True, service_actions=0,
                gpu_filters_installed=0, host_reboot=False, unit_changes=0)


def plans():
    packages = read(HERE / "packages.json")
    release = read(HERE / "distribution-plan.json")
    result = {}
    for role, pkg in packages.items():
        assert pkg["manager"] == release["source_commit"]
        files = release["roles"][role]["files"]
        sources = {key[7:]: pin for key, pin in files.items() if key.startswith("source/")}
        assert len(sources) == 170
        result[role] = dict(package=pkg["package"], manifest=pkg["manifest_sha256"], sources=sources)
    return result


def verify(result):
    receipt = read(PROVIDER / "change-validation.json")
    for name, pin in receipt["inputs"].items():
        if name.startswith("tools/serve_recovery/"):
            assert digest((ROOT / name).read_bytes()) == pin
    assert result["temporary_copy_removed"] and not result["host_reboot"]
    assert result["service_actions"] == result["unit_changes"] == result["gpu_filters_installed"] == 0
    for role, plan in plans().items():
        row = result["roles"][role]
        assert row["sources"] == 170 and row["manifest"] == plan["manifest"]
        assert row["entry"] == plan["sources"]["tools/serve_recovery/host_entry.py"]
        assert row["tamper_refused"] and row["restored"]
        for module in ("device_domain", "host_entry", "host_install"):
            name = "tools/serve_recovery/" + module + ".py"
            assert plan["sources"][name] == receipt["inputs"][name]


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture"]:
        assert os.getuid() != 0 and not OBSERVED.exists()
        inputs = plans()
        for plan in inputs.values():
            for key, pin in plan["sources"].items():
                assert key.startswith("tools/") and ".." not in Path(key).parts
                raw = subprocess.check_output(["git", "show", read(HERE / "distribution-plan.json")["source_commit"] + ":" + key], cwd=ROOT)
                assert digest(raw) == pin
        code = Path(__file__).read_text().split('if __name__ == "__main__":')[0]
        code = code.replace("Path(__file__).resolve().parent", "Path('/run')")
        code = code[:code.index("HERE =")] + code[code.index("def read("):code.index("def plans(")]
        code += "print(json.dumps(protected_test(json.load(sys.stdin))))"
        out = subprocess.check_output(["sudo", "-n", "/usr/bin/python3", "-IB", "-c", code],
                                      input=json.dumps(inputs).encode(), timeout=90)
        observed = json.loads(out)
        verify(observed)
        with OBSERVED.open("x") as stream:
            json.dump(observed, stream, indent=2)
            stream.write("\n")
    else:
        assert len(sys.argv) == 1
        verify(read(OBSERVED))
    print("Verified protected copies and modified entry rejection in both roles.")
