"""Host contract for the matched, private control kit. No model or device use."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

if not __debug__:
    raise SystemExit("Assertions required")

NAMES = {"q4t", "q4t-guardian", "q4t-resource-enter", "q4t-resource-control",
         "q4t-cuda-probe", "q4t-device-control", "q4t-ingress"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*cmd, ok=True):
    p = subprocess.run(cmd, capture_output=True, timeout=20, env={"PATH": "/nonexistent"})
    if ok:
        assert p.returncode == 0 and not p.stderr, (p.returncode, p.stderr[:160])
    else:
        assert p.returncode in (1, 2) and p.stderr and not p.stdout, p
    return p.stdout


def audit(build, package):
    pins = json.loads((package/"manifest.json").read_bytes())
    assert pins == dict(format="q4t-managed-control-v1", entry="bin/q4t", tls=True,
                        files={"bin/"+k: sha(build/"bin"/k) for k in NAMES})
    commands = json.loads((build/"compile_commands.json").read_bytes())
    files = set()
    for row in commands:
        path = Path(row["file"]).resolve().relative_to(Path.cwd())
        assert path.parts[0] == "src" and path.suffix in (".cpp", ".cu")
        assert path.name not in ("native_python.cpp", "service_cli.cpp",
                                 "program_vm.cpp", "native_shell.cpp", "main.cpp")
        assert not any(key in row["command"].lower() for key in (
            "quickjs", "libreoffice", "sofia-sip", "gstreamer", "libpython"))
        files.add(str(path))
    assert {p for p in files if p.endswith(".cu")} == {"src/service/cuda_probe.cu"}
    assert "src/service/native_control_main.cpp" in files
    needed = {}
    for k in sorted(NAMES):
        exe = package/"bin"/k
        content = exe.read_bytes()
        for keyword in (b"libpython", b"JS_NewRuntime", b"libmergedlo", b"libgstreamer"):
            assert keyword not in content
        elf = subprocess.check_output(["readelf", "-dW", exe], text=True, env={"LC_ALL": "C"})
        libs = re.findall(r"\(NEEDED\).*?\[(.*?)\]", elf)
        assert libs
        for lib in libs:
            assert (re.fullmatch(r"(?:lib(?:c|m|rt|dl|pthread|gcc_s|stdc\+\+)|ld-linux-[\w-]+)\.so\.\d+", lib)
                    or (k == "q4t-cuda-probe" and re.fullmatch(r"libcudart\.so\.\d+", lib)))
        needed[k] = libs
    for launcher, target in [("q4t-resource-enter", "q4t"), ("q4t", "q4t-guardian")]:
        assert pins["files"]["bin/"+target].encode() in (package/"bin"/launcher).read_bytes()
    return dict(sources=len(files), programs=pins["files"], needed=needed)


def exercise(build, root):
    tool = build/"tools/q4t-control-pack"
    package = root/"kit"
    result = json.loads(run(tool, "pack", build/"bin", package))
    digest = sha(package/"manifest.json")
    assert result == dict(manifest_sha256=digest, model_actions=False, deployment_authorized=False)
    verify = (tool, "verify", digest, package)
    assert json.loads(run(*verify)) == result
    evidence = audit(build, package)
    rejected = []

    def deny(name, args=verify):
        run(*args, ok=False)
        rejected.append(name)

    deny("unknown digest", (tool, "verify", "0"*64, package))
    deny("replace", (tool, "pack", build/"bin", package))
    for subdir in (package, package/"bin"):
        original = subdir.stat().st_ctime_ns
        deny("nested "+subdir.name, (tool, "pack", build/"bin", subdir/"new"))
        assert subdir.stat().st_ctime_ns == original and json.loads(run(*verify)) == result
    for marker in (".q4t-publication", "service-deployment.json"):
        protected = root/("fixture"+marker)
        child = protected/"outer"/"inner"
        child.mkdir(parents=True)
        (protected/marker).touch()
        deny(marker, (tool, "pack", build/"bin", child/"new"))
        assert not list(child.iterdir())
    deny("missing digest", (tool, "verify", package))
    alias = root/"alias"
    alias.symlink_to(package)
    deny("alias", (tool, "verify", digest, alias))
    for k in sorted(NAMES):
        p = package/"bin"/k
        data = p.read_bytes()
        p.write_bytes(data[:-1]+bytes([data[-1] ^ 1]))
        deny(k)
        p.write_bytes(data)
    manifest = package/"manifest.json"
    original = manifest.read_bytes()
    manifest.write_bytes(original+b" ")
    deny("manifest")
    deny("self approval", (tool, "verify", sha(manifest), package))
    manifest.write_bytes(original)
    extra = package/"bin/other"
    extra.touch()
    deny("extra executable")
    extra.unlink()
    extra = package/"source"
    extra.mkdir()
    deny("extra directory")
    extra.rmdir()
    engine = package/"bin/q4t"
    engine.chmod(0o755)
    deny("nonprivate")
    engine.chmod(0o700)
    saved = root/"saved"
    os.link(engine, saved)
    deny("hard link")
    engine.unlink()
    engine.symlink_to(saved)
    deny("symlink")
    engine.unlink()
    saved.rename(engine)
    assert json.loads(run(*verify)) == result
    src = root/"changed"
    shutil.copytree(package/"bin", src)
    (src/"q4t-guardian").write_bytes(engine.read_bytes())
    deny("source changed", (tool, "pack", src, root/"new"))
    assert not (root/"new").exists() and not (root/"new.partial").exists()
    (root/"closed.partial").mkdir()
    deny("partial", (tool, "pack", build/"bin", root/"closed"))
    assert not (root/"closed").exists()
    help_text = run(engine, "service", "--help")
    assert b"managed-run" in help_text and b"qualify-release" in help_text
    assert b"service init " not in help_text
    deny("serve", (engine, "serve"))
    deny("local init", (engine, "service", "init", "--state", root/"local"))
    assert not (root/"local").exists()
    assert b"check|start|run" not in run(package/"bin/q4t-resource-enter", "--help")
    return dict(**evidence, digest=digest, rejected=rejected, packager=sha(tool))


if __name__ == "__main__":
    assert os.geteuid()
    os.umask(0o077)
    out = Path(sys.argv[2]).resolve()
    assert out.is_relative_to(Path.cwd()/".q4t-work")
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        value = exercise(Path(sys.argv[1]).resolve(), Path(tmp))
        out.write_text(json.dumps(value, indent=2)+"\n")
        print("PASS", value["sources"], len(value["programs"]), len(value["rejected"]))
