"""Run only the registered native HTTPS reader using the two reviewed network policies."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from device import COMMIT, REJECTED, URL, fetch_options


def native_read(binary, options, bearer):
    frame = struct.Struct('=QQQ')
    request = json.dumps(dict(url=URL, fetch=options, bearer=bearer)).encode()
    parent, child = socket.socketpair()
    with parent, child:
        argv = [str(binary), '--shell-resource-worker', str(os.getpid()), str(2 << 30)]
        pid = os.posix_spawn(str(binary), argv, {'LC_ALL':'C', 'MALLOC_ARENA_MAX':'1'},
                             file_actions=[(os.POSIX_SPAWN_DUP2, child.fileno(), 3)])
        child.close()
        try:
            parent.settimeout(14)
            parent.sendall(frame.pack(1, 1, len(request)) + request)
            with parent.makefile('rb') as returned:
                version, seq, size = frame.unpack(returned.read(frame.size))
                assert (version, seq) == (1, 1) and 0 < size <= 512 << 10
                data = returned.read(size)
                assert len(data) == size and not returned.read(1)
        except BaseException:
            os.kill(pid, signal.SIGKILL)
            raise
        finally:
            _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 0
    return json.loads(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    cases = []
    for name, pinned, bearer, expected in [('public-only', False, '', 502), ('pinned', True, '', 200),
                                           ('pinned-rejection', True, REJECTED, 502)]:
        options = fetch_options(pinned)
        result = native_read(args.binary.resolve(), options, bearer)
        row = dict(case=name, status=result['status'], code=result['code'], fetch=options)
        if row['status'] == 200:
            raw = result['value'].encode()
            record = json.loads(raw)
            row.update(commit=record['sha'], bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
            assert row['commit'] == COMMIT
        cases.append(row)
        args.output.write_text(json.dumps(cases, indent=2) + '\n')
        print(name, row['status'], row['code'], flush=True)
        assert row['status'] == expected and row['code'] == ('' if expected == 200 else 'shell_resource_failed')


if __name__ == '__main__':
    main()
