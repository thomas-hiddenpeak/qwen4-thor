"""Raw wire probes for computer action coordinates before and after the first review."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DRIVERS = HERE.parent/'serve-tool-wire-decimal-20261221'
TAGS = ['python-' + x for x in ('2.8.1','2.33.0','3.42.1','3.55.1')] + ['node-6.34.0','node-7.47.0']
MODES = TAGS + ['legacy-' + tag for tag in TAGS[-2:]]
PATH = '/v1/conversations/c/items'


def cases():
    for way in ('direct','saved'):
        for field in ('action','actions'):
            def entry(value):
                row = dict(type='computer_call', call_id='c', id='a', status='completed', pending_safety_checks=[])
                if field == 'action':
                    row[field] = dict(type='move', x=value, y=1)
                else:
                    row[field] = [dict(type='wait'), dict(type='drag', path=[dict(x=0, y=value)])]
                return row
            for name, original, token in [
                    ('decimal', 1, '1.0'), ('exponent', 1, '1e0'), ('rounded', 1, '1.00000000000000001'),
                    ('big', 9007199254740992, '9007199254740993'), ('zero', -0.0, '0'),
                    ('boolean', 1, 'true'), ('changed', 1, '2')]:
                raw = dict(object='list', first_id='a', last_id='a', has_more=False, data=[entry('replace')])
                bound = way == 'saved'
                yield dict(name='/'.join([way,field,name]), action='append', id='a', target=PATH,
                           raw=json.dumps(raw).replace('"replace"',token), request=dict(items=[
                               dict(id='a') if bound else entry(original)]), saved=[entry(original)] if bound else None)


def collect(folder, sdk, pin):
    for k,h in pin['files'].items():
        assert sha256((folder/k).read_bytes()).hexdigest() == h
    caps = dict(application_state=dict(stored_write_receipts=dict(header='Idempotency-Key',
        lookup_field='q4t_replay_only',lookup_value=True,missing_receipt='stored_write_outcome_unknown',
        post_paths=['/v1/conversations/{conversation_id}/items'],match='same_client_key_target_and_body')))
    payload = json.dumps(dict(rows=list(cases()), capabilities=caps)).encode()
    def run(tag):
        raw = tag.removeprefix('legacy-')
        cmd = ([sdk[raw], '-IBWignore', DRIVERS/'read.py', folder] if raw.startswith('python-') else
               ['node', DRIVERS/'read.mjs', folder, sdk[raw]] + (['legacy'] if raw != tag else []))
        return json.loads(subprocess.check_output(cmd, input=payload, timeout=45))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(MODES, pool.map(run, MODES), strict=True))


def verify(data, before):
    assert set(data) == set(MODES)
    count = sent = accepted = 0
    rows = list(cases())
    for tag, obs in data.items():
        node = 'node-' in tag
        keys = ['node'] if node else ['sync','async_']
        assert set(obs) == {'version', *keys} and tag.endswith('-' + obs['version'])
        for key in keys:
            assert len(obs[key]) == len(rows)
            for row in rows:
                name = row['name']
                kind = name.split('/')[-1]
                stage, trace, position, terminal = obs[key][name]
                assert trace == ['POST', PATH, 'original', dict(row['request'], q4t_replay_only=True)]
                assert position is None and terminal is None
                expected = kind in ('decimal','exponent','zero')
                if before and (kind == 'rounded' or (node and kind in ('big','zero'))):
                    expected = not expected
                assert stage == ('ok' if expected else 'read'), (tag,key,name,stage)
                count += 1
                sent += int(stage == 'ok')
                accepted += int(expected)
    assert count == 336 and accepted == sent
    print('coordinates', 'before' if before else 'after', accepted, 'accepted of', count)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        which, path, environment = sys.argv[1:]
        assert which in ('first','final')
        pin = json.loads((HERE/('first.json' if which == 'first' else 'readback.json')).read_bytes())
        data = collect(Path(path), json.loads(Path(environment).read_bytes()), pin)
        (HERE/(which + '-coordinates.json.gz')).write_bytes(gzip.compress(json.dumps(data).encode(),mtime=0))
        verify(data, which == 'first')
    else:
        for which in ('first','final'):
            verify(json.loads(gzip.decompress((HERE/(which + '-coordinates.json.gz')).read_bytes())), which == 'first')
