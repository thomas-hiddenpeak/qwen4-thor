"""Exercise the native stage and the existing engine selection reader on Thor."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

if not __debug__:
    raise SystemExit("Assertions required")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_service import package

NAMES = {"q4t", *package.LIVE_WORKERS}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def needed(path):
    return re.findall(r"Shared library: \[([^]]+)\]",
                      subprocess.check_output(["readelf", "-dW", path], text=True))


def exercise(build, inputs, root):
    verifier = build / "tools/q4t-engine-pack"
    rejected = []

    def invoke(*command, reject=None):
        proc = subprocess.run([verifier, *command], env={"PATH": "/nonexistent"},
                              capture_output=True, timeout=30)
        if reject is not None:
            assert proc.returncode in (1, 2) and proc.stderr and not proc.stdout, reject
            rejected.append(reject)
            return
        assert not proc.returncode and not proc.stderr, proc.stderr[:128]
        return json.loads(proc.stdout)

    assert {p.name for p in inputs.iterdir()} == NAMES
    for name in NAMES:
        assert sha(inputs / name) == sha(build / name)
    stage = root / "stage"
    result = invoke("pack", inputs, stage)
    digest = sha(stage / "manifest.json")
    assert result == dict(manifest_sha256=digest, model_actions=False, deployment_authorized=False)
    verify = ("verify", digest, stage)
    assert invoke(*verify) == result
    assert stat.S_IMODE(stage.stat().st_mode) == 0o700
    assert stat.S_IMODE((stage / "manifest.json").stat().st_mode) == 0o600
    assert {p.name for p in stage.iterdir()} == {"engine", "manifest.json"}
    engine = stage / "engine"
    assert stat.S_IMODE(engine.stat().st_mode) == 0o700
    assert {p.name for p in engine.iterdir()} == NAMES
    pins = json.loads((stage / "manifest.json").read_bytes())
    selection = package.accepted_live_workers({"live_workers": pins}, sha(build / "q4t"))
    for name, expected in selection["files"].items():
        assert expected == sha(inputs / name)
        package.read_live_worker(engine / name, expected)

    invoke("verify", "0"*64, stage, reject="digest")
    invoke("pack", inputs, stage, reject="replace")
    for p in (stage, engine, inputs):
        before = p.stat().st_ctime_ns
        invoke("pack", inputs, p / "new", reject="inside "+p.name)
        assert p.stat().st_ctime_ns == before
    (root / "busy.partial").mkdir()
    invoke("pack", inputs, root / "busy", reject="interrupted")
    assert not (root / "busy").exists()
    hostile = root / "current"
    hostile.mkdir()
    (hostile / "service-deployment.json").touch()
    invoke("pack", inputs, hostile / "new", reject="existing registration")
    assert not (hostile / "new.partial").exists()

    source = root / "source"
    shutil.copytree(inputs, source)
    copy = ("pack", source, root / "new")
    for name in sorted(NAMES):
        path = engine / name
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
        assert not path.samefile(inputs / name)
        assert sha(path) == sha(inputs / name)
        with path.open("r+b") as stream:
            stream.seek(-1, 2)
            original = stream.read(1)
            stream.seek(-1, 2)
            stream.write(bytes([original[0] ^ 1]))
        invoke(*verify, reject="altered "+name)
        manifest = stage / "manifest.json"
        saved = manifest.read_bytes()
        manifest.write_bytes(saved.replace(sha(inputs / name).encode(), sha(path).encode()))
        assert saved != manifest.read_bytes()
        invoke("verify", sha(manifest), stage, reject="self-repin "+name)
        manifest.write_bytes(saved)
        with path.open("r+b") as stream:
            stream.seek(-1, 2)
            stream.write(original)
        old = source / name
        moved = root / "save"
        old.rename(moved)
        invoke(*copy, reject="missing "+name)
        old.symlink_to(moved)
        invoke(*copy, reject="alias "+name)
        old.unlink()
        other = "q4t-live-sip" if name != "q4t-live-sip" else "q4t-sip-media"
        shutil.copy2(inputs / other, old)
        invoke(*copy, reject="mixed "+name)
        old.unlink()
        moved.rename(old)
        assert not (root / "new.partial").exists() and not (root / "new").exists()
    extra = source / "unexpected"
    extra.touch()
    invoke(*copy, reject="extra source")
    extra.unlink()
    extra = engine / "unexpected"
    extra.touch()
    invoke(*verify, reject="extra stage")
    extra.unlink()
    (stage / "extra").touch()
    invoke(*verify, reject="extra root")
    (stage / "extra").unlink()
    os.link(engine / "q4t", root / "other")
    invoke(*verify, reject="linked engine")
    (root / "other").unlink()
    (engine / "q4t").chmod(0o755)
    invoke(*verify, reject="public engine")
    (engine / "q4t").chmod(0o700)
    assert invoke(*verify) == result
    assert invoke(*copy) == result
    return dict(manifest=digest, selection=selection, rejected=rejected,
                needed={name: needed(engine / name) for name in sorted(NAMES)},
                packager=sha(verifier), packager_needed=needed(verifier))


if __name__ == "__main__":
    assert os.geteuid()
    os.umask(0o077)
    out = Path(sys.argv[3]).resolve()
    assert out.is_relative_to(Path.cwd()/".q4t-work")
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        data = exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(tmp))
    out.write_text(json.dumps(data, indent=2)+"\n")
    print("PASS", data["manifest"], len(data["rejected"]))
