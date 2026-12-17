"""Recheck the previous pairing corpus, including captured project tool turns."""
from pathlib import Path
import gzip
import json
import sys

here = Path(__file__).resolve().parent
checked = here.parent / 'serve-inline-tool-pairing-20261217'
sys.path.insert(0, str(checked))
import compare
from replay import previous, real

if __name__ == '__main__':
    rows = compare.bodies() | dict(real()) | dict(previous())
    data = compare.validate(lambda: rows, explicit=True)
    prior = json.load(gzip.open(checked/'observations.json.gz'))['decisions']
    assert len(rows) == 321 and len(data) == 1284
    with (compare.work.parent/here.name/'replay.json').open('x') as f:
        json.dump(data, f)
    print('previous decisions', len(data), 'unchanged', sum(v==prior[k] for k,v in data.items()))
    assert data == prior
