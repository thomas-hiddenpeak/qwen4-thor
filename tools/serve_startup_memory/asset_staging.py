"""Exercise standalone and shared asset readers in a disposable service group."""
import argparse
import json
import os
from pathlib import Path
import pwd
import selectors
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import resource_kernel as kernel

HIGH = 5 << 30
LOW = 128 << 20
# A single ASR file set plus 512 MiB fits. With another 225 MiB held it
# cannot fit, even after the reader has already staged its first few chunks.
SHARED_HEADROOM = 2420 << 20
PHASES = ("queued", "metadata", "transfer",
          "shared-queued", "shared-metadata", "shared-transfer")
NAMES = ("model_assets_live_headroom_after_wait",
         "model_assets_live_headroom_after_metadata",
         "model_assets_live_headroom_during_weight_transfer",
         "model_assets_shared_headroom_after_wait",
         "model_assets_shared_headroom_after_metadata",
         "model_assets_shared_headroom_during_weight_transfer")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def exercise(scope, args, uid, gid, selected):
    def enter():
        outer = scope.join_descriptor("outer")
        try:
            scope.join_self("outer", outer)
        finally:
            os.close(outer)
        os.initgroups(pwd.getpwuid(uid).pw_name, gid)
        os.setresgid(gid, gid, gid)
        os.setresuid(uid, uid, uid)
        service = scope.join_descriptor("service")
        try:
            scope.join_self("service", service)
        finally:
            os.close(service)

    env = dict(PATH=os.defpath, LC_ALL="C", Q4T_ASSET_STAGING_GATE="1",
               Q4T_ASR_ASSETS=str(args.asr), Q4T_VAD_ASSETS=str(args.vad))
    fd = scope.fds["service"]
    before = kernel.counters(kernel.read(fd, "memory.events"))
    expected = [point for phase in PHASES for point in ("begin", phase)]
    samples, lines = [], []
    with subprocess.Popen([args.binary, "--required-list", f"/proc/self/fd/{selected}"],
                          env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, bufsize=0, pass_fds=(selected,),
                          preexec_fn=enter) as child:
        try:
            proc = Path("/proc", str(child.pid))
            member = "0::/" + (scope.root / "service").relative_to(kernel.CGROUP).as_posix()
            require(member in (proc / "cgroup").read_text().splitlines(), "wrong leaf")
            owners = next(row.split()[1:] for row in (proc / "status").read_text().splitlines()
                          if row.startswith("Uid:"))
            require(owners == [str(uid)] * 4 and os.path.samefile(proc / "exe", args.binary),
                    "unexpected test process identity")
            deadline = time.monotonic() + 65
            with selectors.DefaultSelector() as ready:
                ready.register(child.stdout, selectors.EVENT_READ)
                while True:
                    require(ready.select(max(0, deadline - time.monotonic())), "fixture timeout")
                    line = child.stdout.readline(8192).decode("utf-8", errors="strict").strip()
                    if not line:
                        break
                    if not line.startswith("asset-staging "):
                        lines.append(line)
                        continue
                    _, point, rss = line.split()
                    require(len(samples) < len(expected) and point == expected[len(samples)],
                            "out-of-order staging checkpoint")
                    current = int(kernel.read(fd, "memory.current"))
                    limit = HIGH if point == "begin" else LOW
                    if point.startswith("shared-"):
                        limit = current + SHARED_HEADROOM
                    require(current + (16 << 20) < limit, "insufficient fixture safety margin")
                    kernel.write(fd, "memory.max", limit)
                    require(int(kernel.read(fd, "memory.max")) == limit, "limit change failed")
                    samples.append(dict(point=point, current_bytes=current,
                                        peak_rss_kib=int(rss), limit_bytes=limit))
                    child.stdin.write(b"G")
            require(child.wait(timeout=2) == 0 and len(samples) == len(expected)
                    and lines == [*(f"[PASS] {name}" for name in NAMES),
                                  f"{len(NAMES)} tests, {len(NAMES)} passed, 0 failed, 0 skipped"],
                    "native fixture failed: " + repr(lines))
        finally:
            if child.poll() is None:
                child.kill()
            kernel.write(fd, "memory.max", HIGH)
            child.wait(timeout=3)
            if not scope.empty("service"):
                kernel.write(fd, "cgroup.kill", 1)
                end = time.monotonic() + 3
                while not scope.empty("service") and time.monotonic() < end:
                    time.sleep(.02)
    after = kernel.counters(kernel.read(fd, "memory.events"))
    require(before == after and scope.empty("service") and scope.empty("outer"),
            "unexpected resource event or retained worker")
    return dict(pid=child.pid, uid=uid, samples=samples, tests=list(NAMES),
                events_before=before, events_after=after, workers_reaped=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "asr", "vad"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(strict=True), required=True)
    args = parser.parse_args()
    uid, gid = int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
    require(os.geteuid() == 0 and uid > 0 and gid > 0, "run under sudo from the test account")
    selected = os.memfd_create("q4t-asset-staging-tests")
    try:
        os.write(selected, ("\n".join(NAMES) + "\n").encode("ascii"))
        os.fchmod(selected, 0o444)
        os.lseek(selected, 0, os.SEEK_SET)
        record = kernel.create(str(uuid.uuid4()), str(uuid.uuid4()), uid,
                               kernel.policy(HIGH >> 20, HIGH >> 20, 32))
        root = Path(record["root"])
        try:
            with kernel.Scope(record) as scope:
                result = exercise(scope, args, uid, gid, selected)
        finally:
            with kernel.Scope(record) as scope:
                require(all(scope.empty(role) for role in kernel.NAMES), "fixture still active")
            for role in kernel.NAMES:
                (root / role).rmdir()
            root.rmdir()
    finally:
        os.close(selected)
    result.update(resource_root=root.name, root_removed=not root.exists())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
