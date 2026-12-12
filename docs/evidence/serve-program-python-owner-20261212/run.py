"""Time a real Thor workspace claim across the loss of its writer and its Python worker."""
import argparse
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import select
import shlex
import signal
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def compile_probe(build, out):
    target = 'q4t_session_target_contract'
    line = subprocess.check_output(['ninja', '-t', 'commands', target], cwd=build, text=True).splitlines()[-1]
    cmd = shlex.split(line.removeprefix(': && ').removesuffix(' && :'))
    sources = [arg for arg in cmd if arg.endswith('.o')]
    assert {Path(name).name for name in sources} == {'test_main.cpp.o', 'server_session_target_test.cpp.o'}
    cmd = [arg for arg in cmd if arg not in sources and not arg.startswith('-Wl,--dependency-file=')]
    binary = out / 'workspace-owner'
    cmd[cmd.index('-o') + 1] = str(binary)
    cmd[1:1] = ['-std=c++23', '-Wall', '-Wextra', '-Werror', '-I' + str(ROOT / 'include'), str(HERE / 'probe.cpp')]
    subprocess.run(cmd, cwd=build, check=True)
    return binary


def find_worker(pid, binary):
    until = time.monotonic() + 4
    while time.monotonic() < until:
        for path in Path('/proc').glob('[0-9]*'):
            try:
                fields = (path / 'stat').read_bytes().rsplit(b') ', 1)[1].split()
                if int(fields[1]) != pid or int(fields[11]) < 2:
                    continue
                argv = (path / 'cmdline').read_bytes().split(b'\0')
                if b'--hosted-python-worker' in argv and (path / 'exe').resolve(strict=True) == binary:
                    return int(path.name)
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                continue
        time.sleep(.003)
    raise RuntimeError('Did not observe the owned executable running a Python worker')


def check(build, out):
    out.mkdir(parents=True, exist_ok=False)
    binary = compile_probe(build, out)
    # Reap only this diagnostic's orphaned children after the writer dies.
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), 'PR_SET_CHILD_SUBREAPER')
    expires = str(int(time.time()) + 300)
    def cmd(mode):
        return [binary, mode, out / 'objects', HERE / 'intent.json', expires]

    started = time.monotonic()
    writer = subprocess.Popen(cmd('writer'), stdout=subprocess.PIPE, text=True)
    with writer:
        try:
            assert select.select([writer.stdout], [], [], 12)[0], 'Writer did not publish its claim'
            claimed = json.loads(writer.stdout.readline())
            worker = find_worker(writer.pid, binary)
            worker_fd = os.pidfd_open(worker)
            try:
                writer.kill()
                assert writer.wait(timeout=5) == -signal.SIGKILL
                ready = select.poll()
                ready.register(worker_fd, select.POLLIN)
                assert ready.poll(5000), 'Python worker survived the writer'
                reaped, status = os.waitpid(worker, 0)
                assert reaped == worker and os.waitstatus_to_exitcode(status) == -signal.SIGKILL
            finally:
                os.close(worker_fd)
        finally:
            if writer.poll() is None:
                writer.kill()
    lost = time.monotonic()
    busy = json.loads(subprocess.check_output(cmd('busy'), timeout=20))
    until = claimed['claim_until']
    remaining = until - time.time()
    assert 0 < remaining <= 60 and busy['claim_until'] == until
    time.sleep(remaining + .08)
    retried_at = time.time()
    retried = json.loads(subprocess.check_output(cmd('retry'), timeout=20))
    # The disposable object-store worker also inherited the parent-death signal.
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        assert pid > 0, 'An owned worker is still running after both clients exited'
    result = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                  source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                  binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), writer_pid=writer.pid,
                  python_worker_pid=worker, writer_exit=writer.returncode, python_worker_exit=os.waitstatus_to_exitcode(status),
                  original=claimed, busy=busy, remaining_at_conflict_s=round(remaining, 3),
                  retry_at_unix_s=retried_at, retry=retried, retry_after_exit_s=round(time.monotonic() - lost, 3),
                  elapsed_s=round(time.monotonic() - started, 3), all_children_reaped=True,
                  model_starts=0, gpu_leases=0, recorded_at=datetime.now(timezone.utc).isoformat())
    (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    dest = args.output.resolve()
    assert any(dest.is_relative_to(ROOT / parent) for parent in ('build', '.q4t-work'))
    check(args.native_build.resolve(strict=True), dest)
