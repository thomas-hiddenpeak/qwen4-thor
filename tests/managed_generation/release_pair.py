"""Two actual assembled program sets. Mutate only disposable copies."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from control_kit import NAMES, run, sha


def pin(doc):
    data = json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n"
    return hashlib.sha256(data.encode()).hexdigest()


def observe(tool, left, right):
    return json.loads(run(tool, "verify-pair", *left, *right))


def inspect(role):
    digest, root = role
    assert digest == sha(root / "images.json")
    image = json.loads((root / "images.json").read_bytes())
    assert pin(image) == digest
    control = image["control"]
    assert set(control["files"]) == {"bin/" + name for name in NAMES}
    assert image["control_manifest_sha256"] == pin(control)
    live = image["live_workers"]
    assert set(live["files"]) == {"q4t-live-sip", "q4t-sip-media", "q4t-live-webrtc"}
    assert image["engine_images_sha256"] == pin(live)
    assert live["engine_sha256"] == sha(root / "engine/q4t")
    for name, value in control["files"].items():
        assert sha(root / name) == value
    for name, value in live["files"].items():
        assert sha(root / "engine" / name) == value
    return image


def exercise(tool, left, right, directory):
    first, second = inspect(left), inspect(right)
    report = observe(tool, left, right)
    assert first["control"] == second["control"]
    assert first["live_workers"]["files"] == second["live_workers"]["files"]

    def identity(item):
        return dict(
            images_sha256=pin(item), engine_sha256=item["live_workers"]["engine_sha256"]
        )

    primary, fallback = map(identity, (first, second))
    assert primary["engine_sha256"] != fallback["engine_sha256"]
    assert report == dict(
        format="q4t-managed-image-pair-v1",
        primary=primary,
        fallback=fallback,
        control_manifest_sha256=pin(first["control"]),
        live_worker_files=first["live_workers"]["files"],
        model_actions=False,
        deployment_authorized=False,
    )
    assert observe(tool, right, left) == dict(
        report, primary=fallback, fallback=primary
    )
    rejected = []

    def reject(label, a=left, b=right, *, reason=None):
        result = subprocess.run(
            [tool, "verify-pair", *a, *b],
            capture_output=True,
            env={"PATH": "/nonexistent"},
            timeout=20,
        )
        assert result.returncode == 1 and not result.stdout, label
        assert result.stderr.startswith(b"q4t-control-pack rejected package. "), label
        if reason:
            assert result.stderr.endswith(reason + b"\n"), label
        rejected.append(label)

    reject("same path", left, left)
    reject("swapped pins", (right[0], left[1]), (left[0], right[1]))
    reject("wrong fallback pin", left, ("0" * 64, right[1]))
    link = directory / "link"
    link.symlink_to(right[1], target_is_directory=True)
    reject("alias", left, (right[0], link))
    target = directory / "copy"
    shutil.copytree(right[1], target)
    copy = (right[0], target)
    assert observe(tool, left, copy) == report
    reject(
        "same engine in a copy",
        right,
        copy,
        reason=b"expected distinct engine programs",
    )
    for folder in (target, target / "bin", target / "engine", directory):
        folder.chmod(0o720 if folder == directory else 0o750)
        try:
            reject("directory mode " + str(folder.relative_to(directory)), left, copy)
        finally:
            folder.chmod(0o700)
    manifest = target / "images.json"
    os.link(manifest, directory / "another")
    reject("hard-linked manifest", left, copy)
    (directory / "another").unlink()
    with manifest.open("ab") as f:
        f.write(b"\n")
    reject("noncanonical manifest with new pin", left, (sha(manifest), target))
    shutil.copyfile(right[1] / "images.json", manifest)
    assert observe(tool, left, copy) == report
    for name in (
        sorted(second["control"]["files"])
        + ["engine/q4t"]
        + ["engine/" + name for name in sorted(second["live_workers"]["files"])]
    ):
        p = target / name
        with p.open("ab") as f:
            f.write(b"changed")
        reject("changed " + name, left, copy)
        shutil.copyfile(right[1] / name, p)
        p.chmod(0o755)
        reject("mode " + name, copy, left)
        p.chmod(0o700)
        os.link(p, directory / "extra")
        reject("hard link " + name, left, copy)
        (directory / "extra").unlink()
    (target / "unexpected").touch()
    reject("extra", left, copy)
    (target / "unexpected").unlink()
    assert observe(tool, left, copy) == report

    def changed_record():
        data = json.dumps(second, sort_keys=True, separators=(",", ":")) + "\n"
        (target / "images.json").write_text(data)
        return pin(second), target

    # Recompute every local digest after changing a worker. The other role
    # still binds the unchanged worker. Do not invoke either changed program.
    media = "q4t-live-sip"
    path = target / "engine" / media
    with path.open("ab") as f:
        f.write(b"changed")
    live = second["live_workers"]
    live["files"][media] = sha(path)
    second["engine_images_sha256"] = pin(live)
    changed = changed_record()
    inspect(changed)
    reject("different Live set", left, changed, reason=b"different Live workers")
    shutil.copyfile(right[1] / "engine" / media, path)
    live["files"][media] = sha(path)
    second["engine_images_sha256"] = pin(live)
    control = "bin/q4t-ingress"
    with (target / control).open("ab") as f:
        f.write(b"changed")
    second["control"]["files"][control] = sha(target / control)
    second["control_manifest_sha256"] = pin(second["control"])
    changed = changed_record()
    inspect(changed)
    reject("self-issued control", left, changed)
    assert inspect(left) == first
    inspect(right)
    assert observe(tool, left, right) == report
    return dict(
        report=report,
        rejected=rejected,
        reverse_checked=True,
        tool=sha(tool),
        inputs_unchanged=True,
    )


if __name__ == "__main__":
    if not __debug__ or not os.geteuid():
        raise SystemExit("unprivileged user and assertions required")
    os.umask(0o077)
    exe, a, x, b, y, out = sys.argv[1:]
    dest = Path(out).absolute()
    assert not dest.exists() and dest.parent.resolve().is_relative_to(
        Path(".q4t-work").resolve()
    )
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        result = exercise(
            Path(exe).absolute(),
            (a, Path(x).absolute()),
            (b, Path(y).absolute()),
            Path(tmp),
        )
    with dest.open("x") as receipt:
        receipt.write(json.dumps(result, indent=2) + "\n")
    print(
        "PASS two verified roles and reverse order,",
        len(result["rejected"]),
        "rejections",
    )
