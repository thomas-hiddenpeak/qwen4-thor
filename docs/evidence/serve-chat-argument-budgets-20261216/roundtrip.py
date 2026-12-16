"""Check SDK transport on a deterministic subset of the native comparison vectors. All calls stay in memory."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from comparison import CID, cases, fixture

def batch(accepted):
    items = {}
    for label, raw in cases():
        if label not in ('object', 'utf8', 'empty-64', 'empty-65', 'keys-65537',
                         'values-65536', 'escaped-key', 'unknown-escape', 'truncated'):
            continue
        for shape in ('identified', 'nested', 'flat'):
            case = fixture(label, raw, shape)
            name = case['key']
            if accepted[name]['native'][0]:
                items[name] = dict(key=CID, pages=case['pages'], expected=case['messages'], count=2)
    return items


def pin(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def check(rows, samples):
    assert set(rows) == set(samples)
    compact = {}
    for name, trace in rows.items():
        sent = trace['sent']
        assert sent == {'model': 'qwen3.8-flash-next', 'messages': samples[name]['expected']}
        assert len(trace['gets']) == 2
        compact[name] = dict(messages=pin(sent['messages']), gets=trace['gets'], posts=1)
    return compact


def run(config, location, accepted, client):
    samples = batch(accepted)
    raw = json.dumps(samples).encode()
    def one(item):
        key, sdk = item
        if key.startswith('node-'):
            cmd = [config['node'], location/'sdk.mjs', client, sdk]
        else:
            cmd = [sdk, '-IB', location/'sdk.py', client]
        result = json.loads(subprocess.check_output(cmd, input=raw, timeout=70))
        assert result['version'] == key
        return key, check(result['rows'], samples)
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(one, config['sdks'].items()))


if __name__ == '__main__':
    import argparse
    import gzip
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', required=True, type=Path)
    parser.add_argument('--client', required=True, type=Path)
    args = parser.parse_args()
    reference = json.loads(gzip.decompress((HERE/'comparison.json.gz').read_bytes()))
    checked = run(json.loads(args.sdk_plan.read_bytes()), HERE, reference['after'], args.client.resolve())
    assert checked == reference['sdk']
    print('Rechecked', len(checked), 'SDK versions')
