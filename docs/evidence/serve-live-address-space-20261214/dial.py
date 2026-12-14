"""Observe the actual outbound entry without supplying a destination or credentials."""
from hashlib import sha256
import json
from pathlib import Path
import resource
import socket
import subprocess
import sys

binary = Path(sys.argv[1]).resolve(strict=True)
mib = 1 << 20


def limits(pid):
    return {key: list(resource.prlimit(pid, which)) for key, which in
            [('as', resource.RLIMIT_AS), ('core', resource.RLIMIT_CORE)]}


def probe(inherited):
    def narrow():
        if inherited is not None:
            resource.setrlimit(resource.RLIMIT_AS, inherited)

    owner, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with owner, child:
        with subprocess.Popen([binary, '--dial', str(child.fileno())],
                              env=dict(LC_ALL='C', MALLOC_ARENA_MAX='2', CUDA_VISIBLE_DEVICES=''),
                              preexec_fn=narrow, pass_fds=(child.fileno(),)) as proc:
            try:
                child.close()
                owner.settimeout(3)
                hello = owner.recv(256)
                assert hello == b'DIAL/2'
                observed = limits(proc.pid)
                owner.close()
                assert proc.wait(timeout=3) == 1  # Owner gone, no settings supplied.
                return dict(pid=proc.pid, hello=hello.decode(), observed=observed,
                            inherited=inherited, exit=proc.returncode)
            finally:
                if proc.poll() is None:
                    proc.kill()


before = limits(0)
rows = [probe(ceiling) for ceiling in (None, (64*mib, 96*mib), (64*mib, 512*mib))]
assert limits(0) == before
print(json.dumps(dict(sha256=sha256(binary.read_bytes()).hexdigest(),
                      parent=before, observations=rows), indent=2))
