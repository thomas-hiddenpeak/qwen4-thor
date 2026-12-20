"""Collect raw host results. Keep the two stores private and separate."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import examples

work = Path(sys.argv[1]).resolve()
items = examples()
if len(sys.argv) > 2:
    items = {k: items[k] for k in sys.argv[2:]}
all_keys = list(items)
videos = [k for k in items if not k.startswith('still-')]


def run(args, keys, records):
    process = subprocess.run(args, input=''.join(s + '\n' for s in records),
                             text=True, check=True, timeout=90, capture_output=True)
    return dict(zip(keys, process.stdout.splitlines(), strict=True))


out = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_text().strip('\0'))
for rev, engine, history in [('old', 'before', 'original'), ('new', 'after', 'host')]:
    checks = run([work/engine], videos, (items[k]['request'] for k in videos))
    with tempfile.TemporaryDirectory(dir=work) as folder:
        db = Path(folder)/'objects'
        rows = run([work/history, 'store', db], all_keys,
                   ('{"id":"' + v['id'] + '","request":' + v['request'] + '}' for v in items.values()))
        saved = [k for k in rows if 'error' not in json.loads(rows[k])]
        reopened = run([work/'host', 'read', db], saved,
                       (json.dumps(dict(id=items[k]['id'])) for k in saved))
        assert reopened == {k: rows[k] for k in saved}
    print(rev, 'planned', len(checks), 'stored and reopened', len(saved))
    out[rev] = dict(planning=checks, store=rows, read=reopened)
path = work/'device.json'
if path.exists():
    prior = json.loads(path.read_bytes())
    assert (prior['arch'], prior['model']) == (out['arch'], out['model'])
    for rev in ('old', 'new'):
        for key, values in out[rev].items():
            assert not set(values).intersection(prior[rev][key])
            prior[rev][key].update(values)
    out = prior
path.write_text(json.dumps(out, indent=2) + '\n')
