"""Compare two source checkouts and the corresponding verified archives."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import sysconfig

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import examples, ROOT

work, prior, sdk = (Path(p).resolve() for p in sys.argv[1:])
sdks = json.loads(sdk.read_bytes())
paths = dict(old=prior, new=ROOT)
raw = json.loads((work/'device.json').read_bytes())
rows = examples()
for name, row in rows.items():
    if name in raw['old']['read']:
        row['page'] = raw['old']['read'][name]
data = json.dumps(rows).encode()
purelib = sysconfig.get_path('purelib')


def run(key):
    rev, tag = key
    source = paths[rev]
    package = work/rev
    if tag == 'contracts':
        command = [sys.executable, '-IB', HERE/'contracts.py', source, package]
    elif tag.startswith('python-'):
        command = [sdks[tag], '-IB', HERE/'sdk.py', source, purelib]
    else:
        command = ['node', HERE/'sdk.mjs', package, sdks[tag], tag.split('-')[1]]
    result = subprocess.check_output(command, input=data, timeout=120)
    return key, json.loads(result)


if __name__ == '__main__':
    result = {}
    for rev, source in paths.items():
        expected = HERE if rev == 'new' else HERE.parent/'serve-reference-message-lookup-20261220'
        proof = json.loads((expected/'readback.json').read_bytes())
        for path, digest in proof['files'].items():
            assert sha256((source/path).read_bytes()).hexdigest() == digest
            assert sha256((work/rev/path).read_bytes()).hexdigest() == digest
        assert sha256((work/(rev+'.tar.gz')).read_bytes()).hexdigest() == proof['final_archive_sha256']
        result[rev] = dict(validator=sha256((source/'tools/serve_protocol/check_contract.py').read_bytes()).hexdigest())
    with ThreadPoolExecutor(5) as pool:
        for (rev, name), values in pool.map(run, [(r, k) for r in paths for k in ('contracts', *sdks)]):
            result[rev][name] = values
            for label, bits in (values.items() if name == 'contracts' else [(name, values['accepted'])]):
                print(rev, label, len(bits), sum(bits.values()),
                      [k for k, value in bits.items() if value != rows[k]['valid']])
    (work/'results.json').write_text(json.dumps(result, indent=2)+'\n')
