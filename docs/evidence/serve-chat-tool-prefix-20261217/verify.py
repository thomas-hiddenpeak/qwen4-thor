"""Check exact processes, captured-event binding, old tasks, and tool effects."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RECORD = 'docs/evidence/serve-storage-guard-release-20261216/issued.json'
APPLICATION = 'tools/examples/response_project_receipt.py'


def read(name):
    return json.loads((HERE/name).read_bytes())


def check(rows, proof):
    starts = dict(role=1, arguments=2, terminal=4, whole=6, torn=2, lookup=None, legacy=None)
    assert rows.keys() == starts.keys()
    assert sum(map(len, rows.values())) == 30
    assert sum(step['exit'] == 74 for steps in rows.values() for step in steps) == 8
    for key, boundary in starts.items():
        first = (['committed-'+str(boundary)] if boundary else
                 ['legacy-cut'] if key == 'legacy' else [])
        action = 'start-'+str(boundary) if boundary else 'legacy' if key == 'legacy' else 'start-no-data'
        expected = [(action, 74, ['tool-first', *first])]
        if key == 'lookup':
            expected.append(('recover-2', 74, ['tool-lookup', 'committed-2']))
        if key not in ('role', 'torn', 'legacy'):
            for name in ('reject-id', 'reject-args'):
                expected.append((name, 0, ['tool-lookup', 'conflict']))
        if key == 'torn':
            expected.extend([('resume', 0, ['unresolved'])] * 2)
        else:
            expected.extend([('resume', 0, ['tool-lookup', 'read', 'answer-first', proof]),
                             ('resume', 0, [proof])])
        steps = rows[key]
        assert [(row['action'], row['exit'], row['events']) for row in steps] == expected
        if key == 'legacy':
            assert all(row['capture'] is None for row in steps)
            continue
        hashes = [row['capture'] for row in steps]
        assert all(isinstance(h, str) and len(h) == 64 for h in hashes)
        assert len(set(hashes[1:])) == 1
        assert (hashes[0] != hashes[-1]) == (key in ('torn', 'lookup'))


def main():
    prior, new = read('before.json'), read('after.json')
    writer = gzip.decompress((HERE/'writer.py.gz').read_bytes())
    original = read('../serve-chat-project-recovery-20261217/change-validation.json')
    assert sha256(writer).hexdigest() == prior['source_sha256'] == original['inputs'][APPLICATION]
    assert sha256((ROOT/APPLICATION).read_bytes()).hexdigest() == new['source_sha256']
    assert prior['exception'] == 'AssertionError' and prior['reads'] == 1 and prior['claim']
    assert new['exception'] == 'ProtocolError' and not new['reads'] and not new['claim']
    assert prior['returned'] == new['returned'] == 'different_call'
    archive = read('../serve-chat-prefix-recovery-20261217/readback.json')
    for name, digest in archive['files'].items():
        assert sha256((ROOT/name).read_bytes()).hexdigest() == digest
    thor = read('thor.json')
    assert thor['arch'] == 'aarch64' and 'Thor' in thor['model']
    assert thor['model_starts'] == thor['live_requests'] == 0
    with gzip.open(HERE.parent/'serve-chat-creation-receipt-20261217/observation.json.gz') as f:
        business = json.load(f)['after']['business']
    record = (ROOT/RECORD).read_bytes()
    source = business['reads'][0]['source']
    assert sha256(record).hexdigest() == source['sha256']
    assert source['citation'] == f'[{RECORD}:L4-L6]'
    assert source['publication_revision'] == json.loads(record)['publication']['publication_revision'] == 792
    call_id = business['reads'][0]['call_id']
    assert call_id == prior['previous'] == new['previous'] != new['returned']
    proof = dict(call_id=call_id, completion_id=business['ids']['answer'], **source)
    logs = (HERE/'contracts.log').read_text()
    assert 'Ran 19 tests' in logs and logs.count(' ... ok') == 19 and logs.strip().endswith('OK')
    rows = thor['scenarios']
    check(rows, proof)
    for key, step, field, value in [('arguments',1,'events',['tool-lookup','read']),
                                    ('terminal',2,'events',['tool-lookup','claim']),
                                    ('whole',3,'events',['tool-first','read','answer-first',proof]),
                                    ('lookup',2,'capture',None), ('legacy',0,'exit',0),
                                    ('role',2,'events',[dict(proof, publication_revision=793)]),
                                    ('torn',1,'events',['tool-lookup'])]:
        bad = deepcopy(rows)
        bad[key][step][field] = value
        try:
            check(bad, proof)
        except AssertionError:
            continue
        raise AssertionError('Accepted changed process evidence')
    print('PASS 19 contracts, 7 scenarios, 30 processes, 8 exits, 8 denied conflicts and 7 mutations')


if __name__ == '__main__':
    main()
