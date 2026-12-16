"""Replay a clipped generation and recover from the last verified position. No network."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def samples(wire):
    body = json.loads(wire['create.json'])
    key = json.loads(wire['get.wire'])['id']
    sequence = wire['stream.wire'].split('\r\n\r\n')
    assert not sequence[-1] and len(sequence) == 11
    partial = '\r\n\r\n'.join(sequence[:-2]) + '\r\n\r\n'
    assert partial + wire['resume.wire'] == wire['create.wire']
    tail = '\r\n\r\n'.join(sequence[2:])
    err = wire['snapshot-denied.wire']
    return {name: dict(request=body, id=key, steps=[[200, partial], lookup,
                        [503, wire['stream-denied.wire']], [200, tail]])
            for name, lookup in [('rejected', [503, err]), ('error_as_success', [200, err]),
                                 ('wrong_id', [200, wire['online.wire']])]}


def run(config, wire, root):
    payload = json.dumps(samples(wire)).encode()
    source = root / 'tools/serve_responses'

    def execute(name):
        sdk = config['sdks'][name]
        cmd = ([config['node'], HERE / 'sdk.mjs', sdk, source] if name.startswith('node-')
               else [sdk, '-IBWignore', HERE / 'sdk.py', source])
        result = subprocess.run(cmd, input=payload, timeout=60, capture_output=True)
        if result.returncode:
            print(name, result.stderr.decode()[-1500:], file=sys.stderr)
            raise RuntimeError(name)
        return json.loads(result.stdout)

    names = sorted(config['sdks'])
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = dict(zip(names, pool.map(execute, names)))
    return dict(network=False, payload=hashlib.sha256(payload).hexdigest(), results=rows)


if __name__ == '__main__':
    base = HERE.parents[2]
    http = json.loads(gzip.decompress((HERE / 'http.json.gz').read_bytes()))
    print(json.dumps(run(json.loads(Path(sys.argv[1]).read_bytes()), http['wire'], base), indent=2))
