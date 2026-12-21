"""Rebuild the two public tables and verify offline conversation GETs."""
import csv
import gzip
import io
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_audit import sdk_recovery_matrix as sdk, stored_write_matrix as recovery


def main():
    probe = runpy.run_path(str(HERE / 'observe.py'))
    assert probe['FIRST'] == 18 and len(probe['CASES']) == 314
    for file, cases in [('observed', probe['CASES'][:18]), ('controls', probe['CASES'][18:])]:
        with gzip.open(HERE / (file + '.json.gz')) as source:
            probe['check'](json.load(source), cases)
    helpers = json.loads((HERE / 'helpers.json').read_bytes())
    old = HERE.parent / 'serve-history-selectors-20261221'
    assert helpers['before'] == json.loads((old / 'helpers.json').read_bytes())['after']
    manifest = json.loads((HERE / 'change-validation.json').read_bytes())
    assert helpers['after'].keys() == helpers['before'].keys()
    assert all(manifest['inputs'][name] == digest for name, digest in helpers['after'].items())

    previous = HERE.parent / 'serve-response-recovery-join-20261221'
    detail = recovery.with_conversation_items().encode()
    assert detail == (HERE / 'matrix.csv').read_bytes()
    assert detail.startswith((previous / 'matrix.csv').read_bytes())
    catalogue = sdk.build(table=recovery.ITEM_READS)
    assert catalogue.encode() == (HERE / 'sdk.csv').read_bytes()
    before = csv.DictReader(io.StringIO((previous / 'sdk.csv').read_text()))
    after = csv.DictReader(io.StringIO(catalogue))
    changed = [b for a, b in zip(before, after, strict=True) if a != b]
    assert {b['sdk'] for b in changed} == set(probe['TAGS']) and len(changed) == 6
    assert all(b['method'] == 'GET' and b['target'] ==
               '/v1/conversations/{conversation_id}/items/{item_id}' for b in changed)
    assert sum(int(b['observations']) for b in changed) == 324
    report = sdk.summary(catalogue)
    for field, expected in dict(sdk_rows=1434, observations=7588, with_observations=852,
                                beta_observations=1882, single_attempt_only=120).items():
        assert report[field] == expected, (field, report[field])
    print('7588 observations, 1882 beta, 6 affected SDK rows')


if __name__ == '__main__':
    main()
