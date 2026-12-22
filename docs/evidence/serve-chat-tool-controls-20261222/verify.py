"""Offline verification of Chat policy decisions and the recorded SDK reads."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TAGS = {'python', 'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def packages():
    old = read(HERE.parent/'serve-chat-token-probabilities-20261222/readback.json')
    new = read(HERE/'readback.json')
    assert new['previous_archive_sha256'] == old['final_archive_sha256']
    changed = sorted(k for k, h in old['files'].items() if new['files'][k] != h)
    assert new['changed'] == changed == ['tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs']
    assert set(new['files']) == set(old['files']) and len(new['files']) == 8
    assert all(digest(ROOT/p) == h for p, h in new['files'].items())
    return {'old':old, 'new':new}


def contracts(rows):
    original, media = read(HERE/'contracts.json'), read(HERE/'enabled.json')
    assert original['binary'] == 'f142c0eb084a680d540cf751a13fb2298baa928c1fa30cf642865b6c08e68352'
    assert media['binary'] == '42e360f0f1a5f45180274cdbbed981d4e2d698181c5d0dbea67140d168052da9'
    with_frames = {'legacy-null', 'empty-list', 'none', 'timing', 'swap-frames', 'replace-source'}
    assert set(original['rows']) == set(rows)
    assert set(media['rows']) == with_frames | {'omitted', 'legacy-empty', 'null-no-tools'}
    for key, row in rows.items():
        valid = row['verdict'] != 'invalid'
        prior = original['rows'][key]
        assert prior['schemas'] == [valid, valid]
        plan = prior['native']
        if key in with_frames:
            assert not plan['accepted'] and 'media disabled' in plan['response']['error']['message']
            plan = media['rows'][key]
        elif key in media['rows']:
            assert media['rows'][key] == plan
        assert plan['accepted'] is valid, key
        if valid:
            assert plan['plan'] == dict(legacy_output=key == 'legacy-null',
                                        parallel_tool_calls=key != 'legacy-null'), key
        else:
            err = plan['response']['error']
            assert err['code'] == 'invalid_request' and err['param'].startswith(
                ('functions', 'function_call', 'tools', 'tool_choice', 'parallel_tool_calls')), key
            if key.startswith('null'):
                assert err['param'] == 'tool_choice'


def readers(rows):
    recorded = read(HERE/'readers.json.gz')
    blocked_late = {'duplicate', 'legacy-mixed', 'parallel-null', 'properties-null',
                    'required-empty', 'undeclared', 'wrong-kind'}
    for side, info in packages().items():
        group = recorded[side]
        assert group['archive'] == info['final_archive_sha256']
        assert group['sdk'] == digest(ROOT/'tools/serve_chat_storage/python_client.py')
        assert set(group['readers']) == TAGS
        results = Counter()
        for tag, modes in group['readers'].items():
            assert set(modes) == ({'standalone'} if tag == 'python' else
                                  {'async'} if tag.startswith('node') else {'sync', 'async'})
            for replies in modes.values():
                assert set(replies) == set(rows)
                for key, (count, receipt) in replies.items():
                    row = rows[key]
                    if row['verdict'] == 'invalid' and (side == 'new' or key in blocked_late):
                        assert count == (0 if side == 'new' else 1), key
                        assert receipt and receipt not in ('stop', 'tool_calls'), key
                        results['rejected'] += 1
                    elif row['verdict'] == 'changed':
                        assert [count, receipt] == [len(row['wire']), 'stored Chat input mismatch']
                        results['mismatch'] += 1
                    else:
                        assert [count, receipt] == [len(row['wire']), row['finish']], key
                        results['ok' if row['verdict'] == 'ok' else 'false_accept'] += 1
        assert results == dict(ok=143, mismatch=66, rejected=352) if side == 'new' else (
            results == dict(ok=143, mismatch=66, rejected=77, false_accept=275))
        print(side, dict(results))


if __name__ == '__main__':
    rows = runpy.run_path(str(HERE/'cases.py'))['rows']()
    assert Counter(r['verdict'] for r in rows.values()) == dict(ok=13, changed=6, invalid=32)
    contracts(rows)
    readers(rows)
