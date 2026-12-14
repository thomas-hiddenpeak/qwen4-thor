"""Compare the same interleaving on two headers, without a CUDA context."""
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import uuid

stage = Path(__file__).resolve().parent
sys.path.insert(0, str(stage.parents[1]))
from tools.serve_recovery import resource_kernel as kernel

uid, gid = int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
assert os.geteuid() == 0 and uid > 0 and gid > 0
record = kernel.create(str(uuid.uuid4()), str(uuid.uuid4()), uid, kernel.policy(768, 768, 32))
root = Path(record["root"])
rows = []


def enter():
    for role in ("outer", "service"):
        if role == "service":
            os.initgroups(pwd.getpwuid(uid).pw_name, gid)
            os.setresgid(gid, gid, gid)
            os.setresuid(uid, uid, uid)
        join = scope.join_descriptor(role)
        scope.join_self(role, join)
        os.close(join)


try:
    with kernel.Scope(record) as scope:
        fd = scope.fds["service"]
        limit = int(kernel.read(fd, "memory.max"))
        assert limit == 768 << 20
        counters = kernel.counters(kernel.read(fd, "memory.events"))
        for mode in ("resident", "metadata", "transient"):
            for version in ("before", "after"):
                values = subprocess.check_output(
                    [stage / (version + "-pressure"), mode, root/"service/memory.current"],
                    env=dict(PATH=os.defpath, LC_ALL="C"), preexec_fn=enter,
                    cwd=stage, timeout=12)
                fields = ("pid uid pending initial peak current required fresh admitted calls recovered")
                row = dict(zip(fields.split(), map(int, values.split()), strict=True))
                assert row["uid"] == uid and row["peak"] - row["initial"] >= (60 << 20)
                assert row["admitted"] == (version == "before" or row["fresh"])
                assert row["calls"] == (1 if version == "before" else 2)
                assert row["initial"] + row["required"] < limit
                assert (row["current"] + row["required"] < limit) == bool(row["fresh"])
                assert scope.empty("service") and scope.empty("outer")
                assert kernel.counters(kernel.read(fd, "memory.events")) == counters
                rows.append(dict(version=version, mode=mode, **row))
finally:
    with kernel.Scope(record) as scope:
        assert all(scope.empty(role) for role in kernel.NAMES)
    for role in kernel.NAMES:
        (root / role).rmdir()
    root.rmdir()
print(json.dumps(dict(limit=limit, events=counters, samples=rows,
                      domain=record["domain_id"], removed=not root.exists()), indent=2))
