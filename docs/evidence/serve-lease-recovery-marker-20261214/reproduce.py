"""Exercise the ordinary service start with a private lease and stop at cold admission."""
import fcntl
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import child, cold_admission, service, test_native_bundle


class ReachedAdmission(Exception):
    pass


def exercise():
    rows = {}
    fixture = test_native_bundle.BundleTests()
    fixture.setUp()
    try:
        result = fixture.prepare()
        bundle = Path(result["package"])
        state = fixture.directory / "state"
        digest = result["manifest_sha256"]
        service.initialize(bundle, digest, state)
        manifest = service.bundle.verify(bundle, digest)
        lock = state / "cpu.lock"
        lock.touch(mode=0o600)
        marker = lock.with_name(lock.name + ".recovery-required")
        manifest["lock_path"] = str(lock)
        ledger = (state / "ledger.json").read_bytes()
        for kind in ("absent", "file", "dangling", "directory"):
            if kind == "file":
                marker.write_text("private test recovery pending")
            elif kind == "dangling":
                marker.symlink_to("never-created")
            elif kind == "directory":
                marker.mkdir()
            for inherited in (False, True):
                name = kind + ("-borrowed" if inherited else "-owned")
                with lock.open("r+") as owner, patch.dict(os.environ):
                    os.environ.pop("Q4T_MANAGED_LEASE_FD", None)
                    if inherited:
                        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        os.environ["Q4T_MANAGED_LEASE_FD"] = str(owner.fileno())
                    original = lock.read_bytes()
                    def admission(_sid, _digest, fd):
                        child.verify_lease(fd, lock)
                        raise ReachedAdmission()
                    with patch.object(cold_admission, "configuration", side_effect=admission):
                        try:
                            service.launch_owned(bundle, digest, state, manifest=manifest)
                        except ReachedAdmission:
                            rows[name] = "admission"
                        except BlockingIOError as exc:
                            rows[name] = str(exc)
                        else:
                            raise AssertionError(name)
                    if inherited:
                        child.verify_lease(owner.fileno(), lock)
                    assert lock.read_bytes() == original
                with lock.open("r+") as other:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                assert (state / "ledger.json").read_bytes() == ledger
                assert not list((state / "runs").iterdir())
                assert os.path.lexists(marker) == (kind != "absent")
            if kind == "directory":
                marker.rmdir()
            elif kind != "absent":
                marker.unlink()
    finally:
        fixture.doCleanups()
    return rows


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2))
