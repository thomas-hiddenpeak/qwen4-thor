"""Capture keyed native appends and same-key lookups in a fresh private object store."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
SELECT = 'computer_call_output.output.image_url'
SHOW = '?include%5B%5D=' + SELECT
ROOT = '/v1/conversations'
CHECK = dict(id='notice', message=None, code='review')
CALL = dict(type='computer_call', call_id='c', status='completed', id='action',
            pending_safety_checks=[CHECK], action=dict(type='screenshot'))
SCREEN = dict(type='computer_screenshot', image_url='https://example.invalid/image')
SHOT = dict(type='computer_call_output', call_id='c', acknowledged_safety_checks=[CHECK], output=SCREEN)


def vectors():
    yield 'pair', [CALL, SHOT]
    actions = [dict(type='move', x=2, y=3, keys=['ctrl']), dict(type='screenshot')]
    batch = dict(CALL, actions=actions, id='batch')
    del batch['action']
    yield 'batch', [batch, dict(SHOT, output=dict(type='computer_screenshot', file_id='f_a'))]
    yield 'inline', [dict(SHOT, id='inline', status=None, acknowledged_safety_checks=None,
                          output=dict(SCREEN, image_url='data:image/png;base64,AQ=='))]
    yield 'mixed', [dict(type='message', role='user', content='show'),
                    dict(CALL, id='another', status='incomplete'),
                    dict(SHOT, status='incomplete')]
    # Stored fragments may lack a dispatchable action or usable call ID.
    yield 'fragment', [dict(type='computer_call', id='old', status='in_progress',
                            call_id='', pending_safety_checks=[]), dict(SHOT, call_id='')]


def capture(binary, tmp):
    assert sha256(binary.read_bytes()).hexdigest() == json.loads((HERE/'native-link.json').read_bytes())['binary']
    with TemporaryDirectory(dir=tmp) as parent, subprocess.Popen(
            [binary, Path(parent)/'private'], text=True, stdin=-1, stdout=-1) as proc:
        def post(target=ROOT, body=None, key='', scope='client:local'):
            wire = dict(method='POST', scope=scope, target=target, key=key, body=json.dumps(body or {}))
            print(json.dumps(wire), file=proc.stdin, flush=True)
            status, code, raw = proc.stdout.readline().rstrip().split(' ', 2)
            return dict(status=int(status), code=code, value=json.loads(raw))

        rows = {}
        def append(label, items, query):
            target = ROOT + '/' + post()['value']['id'] + '/items' + query
            body, key = dict(items=items), 'test-' + label
            result = post(target, body, key)
            entry = dict(target=target, key=key, body=body, result=result)
            rows[label] = entry
            if result['status'] == 200:
                lookup = dict(body, q4t_replay_only=True)
                entry['lookup'] = post(target, lookup, key)
                entry['changed'] = post(target, dict(lookup, items=[]), key)['status']
                entry['other'] = post(target, lookup, key, 'client:other')['status']
                return result['value']['data']

        for name, items in vectors():
            stored = append(name, items, SHOW)
            assert stored, (name, rows[name])
            refs = [dict(id=r['id'], **[{}, {'type':None}, {'type':'item_reference'}][i % 3])
                    for i, r in enumerate(stored)]
            append(name + '-default', refs, '')
            append(name + '-selected', refs, SHOW)
        append('plain', [SHOT], '')
        append('no-id', [{k:v for k,v in CALL.items() if k != 'id'}], '')
        append('both', [dict(SHOT, output=dict(SCREEN, file_id='f'))], '')
        append('failed', [dict(SHOT, status='failed')], '')
        append('creator', [dict(SHOT, created_by='fixture')], '')
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    return rows


def verify(rows):
    link = json.loads((HERE/'native-link.json').read_bytes())
    earlier = json.loads((HERE.parent/'serve-history-screenshots-20261222/native-link.json').read_bytes())
    assert all(link[k] == earlier[k] for k in ('manifest', 'engine', 'linked'))
    probe = HERE.parent/'serve-conversation-tool-receipts-20261218/probe.cpp'
    assert link['inputs'] == {'probe.cpp':sha256(probe.read_bytes()).hexdigest()}
    errors = {'no-id':'id', 'both':'output', 'failed':'status', 'creator':'created_by'}
    assert len(rows) == 20
    for name, row in rows.items():
        if name in errors:
            assert row['result']['status'] == 400
            assert row['result']['value']['param'] == 'items[0].' + errors[name]
            continue
        assert row['lookup'] == row['result'] and row['result']['status'] == 200
        assert row['changed'] == 409 and row['other'] == 404, (name, row['changed'], row['other'])
        assert row['target'].endswith('/items' + ('' if name.endswith('-default') or name == 'plain' else SHOW))
    for name, items in vectors():
        assert rows[name]['body']['items'] == items
        original = rows[name]['result']['value']
        assert original == rows[name + '-selected']['result']['value']
        projected = json.loads(json.dumps(original))
        projected['data'][-1]['output'].pop('image_url', None)
        assert projected == rows[name + '-default']['result']['value']
    print('16 native keyed write/read pairs, 16 body conflicts, 16 other clients, 4 invalid writes')


if __name__ == '__main__':
    receipt = HERE/'native.json.gz'
    if len(sys.argv) > 1:
        value = capture(*map(Path, sys.argv[1:]))
        receipt.write_bytes(gzip.compress(json.dumps(value).encode(), mtime=0))
    verify(json.loads(gzip.decompress(receipt.read_bytes())))
