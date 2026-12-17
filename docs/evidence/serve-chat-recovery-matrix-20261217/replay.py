"""Use pinned client environments and previously verified wire data, without a live server."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_audit.creation_recovery_matrix import bound_record, fingerprint

STAGE = 'serve-chat-creation-receipt-20261217'
CASES = ('json-explicit', 'sse-explicit', 'tool-lookup', 'answer-lookup', 'foreign-query', 'missing', 'deleted')


def main(plan, destination):
    run = bound_record(HERE.parent, STAGE, 'observation.json.gz')['after']['business']
    requests = {x['name']: x for x in run['requests']}
    inputs = {}
    for name in CASES:
        row = requests[name]
        headers = {k: v for k, v in row['headers'].items() if k in ('content-type', 'x-should-retry')}
        inputs[name] = dict(body=json.loads(row['body']), key=row['stored'], wire=run['wire'][name],
                            status=row['status'], headers=headers)
    payload = json.dumps(inputs).encode()
    config = json.loads(Path(plan).read_bytes())

    def run_sdk(sdk):
        env = config['sdks'][sdk]
        cmd = ([env, '-IB', HERE / 'read.py'] if sdk.startswith('python-') else
               [config['node'], HERE / 'read.mjs', env])
        result = json.loads(subprocess.check_output(cmd, input=payload, timeout=60))
        assert result['sdk'] == sdk
        for group in result['results'].values():
            assert set(group) == set(CASES)
            for name, item in group.items():
                assert item['wire'] == sha256(inputs[name]['wire'].encode()).hexdigest()
                call, = item['calls']
                for key in ('body', 'key'):
                    assert fingerprint(call[key]) == fingerprint(inputs[name][key]), (sdk, name, key)
                    call[key] = fingerprint(call[key])
        return sdk, result['results']

    with ThreadPoolExecutor(max_workers=3) as pool:
        observations = dict(pool.map(run_sdk, config['sdks']))
    with Path(destination).open('x') as out:
        json.dump(observations, out, indent=2)
        out.write('\n')
    for sdk, groups in observations.items():
        print(sdk, sum(map(len, groups.values())))


if __name__ == '__main__':
    main(*sys.argv[1:])
