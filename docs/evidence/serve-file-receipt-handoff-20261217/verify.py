"""Check the single-build native TLS observations. No model or network access."""
import base64
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_audit.creation_recovery_matrix import bound_record
from tools.serve_audit.file_receipt_handoff import review


def verify():
    lease = json.loads((here/'lease.json').read_bytes())
    assert lease['command'] == ['python3', '-IB', f'docs/evidence/{here.name}/driver.py', 'cold']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and not lease['external_lease']
    assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
    assert lease['nvml_session']['completed_queries'] > 0
    log = (here/'tests.log').read_text()
    assert log.count(' ... ok\n') == 9 and 'Ran 9 tests in' in log and log.rstrip().endswith('OK')
    observed = json.loads(gzip.decompress((here/'observations.json.gz').read_bytes()))
    assert observed['model_starts'] == observed['distinct_packages'] == 0
    source = observed['source_capabilities']
    assert source == 'serve-file-recovery-20261217'
    build = bound_record(here.parent, source, 'build.json.gz')
    assert observed['binaries'] == {'host': build['links']['host']['binary'],
                                     'q4t-ingress': build['ingress']['binary']}
    thor = bound_record(here.parent, source, 'observation.json.gz')
    capabilities = json.loads(base64.b64decode(thor['base64']['capabilities.wire']))
    stages, stores = observed['stages'], observed['stores']
    states = review(stages)
    assert len(stores) == len({s['backend_pid'] for s in stores}) == len({s['ingress_pid'] for s in stores}) == 3
    assert [len(s['requests']) for s in stages] == [3, 15, 15]
    assert Counter(r['status'] for s in stages for r in s['requests']) == {200: 20, 409: 13}
    files, uploads = set(), set()
    for i, (state, store, stage) in enumerate(zip(states, stores, stages, strict=True)):
        assert store['backend_exit'] == store['ingress_exit'] == 0
        assert stage['receipts'] == {k: capabilities[k]['creation_receipt'] for k in ('files', 'uploads')}
        if 'created' in state:
            files.add(state['created']['file']['id'])
            uploads.add(state['created']['upload']['id'])
        if 'finished' in state:
            files.add(state['finished']['file']['id'])
        assert store['files'] == sorted(files) and store['uploads'] == sorted(uploads)
        assert store['receipts'] == [3, 6, 6][i]
    print('Three CPU fixture starts, 33 TLS requests, six creation receipts, nine tests. Pair not exercised.')


if __name__ == '__main__':
    verify()
