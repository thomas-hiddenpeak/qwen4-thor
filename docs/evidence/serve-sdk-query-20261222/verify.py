"""Audit the two complete SDK captures and the package rollback chain, offline."""
from collections import Counter
import gzip
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


HERE = Path(__file__).resolve().parent
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')
PATHS = {
    'delete': ('DELETE', 'responses/resp_a'),
    'get': ('GET', 'responses/resp_a'),
    'resume': ('GET', 'responses/resp_a'),
    'recover': ('POST', 'responses'),
    'cancel': ('POST', 'responses/resp_a/cancel'),
    'eval': ('POST', 'evals'),
    'files': ('GET', 'files'),
    'stored': ('POST', 'conversations'),
}
BLOCKED = ['blocked', []]


def query(record, action, multi):
    status, (request,) = record
    assert status == '404'
    method, target, header, key, retries, lookup = request
    url = urlsplit(target)
    assert not (url.scheme or url.netloc or url.fragment)
    verb, path = PATHS[action]
    assert (method, url.path) == (verb, '/gateway/v1/' + path)
    assert header == (['responses_multi_agent=v1'] if multi else [])
    replay = action in ('eval', 'stored', 'recover')
    assert key == (['chosen'] if replay else []) and retries == ['0']
    assert lookup is (True if replay else None)
    return parse_qs(url.query, keep_blank_values=True, strict_parsing=True)


def check_view(old, new, python, stats):
    assert len(old) == 92 and old.keys() == new.keys()
    for action in PATHS:
        variants = (False,) if action in ('eval', 'files', 'stored') else (False, True)
        for beta in variants:
            for multi in variants:
                key = action + ('/beta' if beta else '/ordinary') + ('/multi/' if multi else '/plain/')
                clean = old[key+'clean']
                want = {'beta': ['true']} if beta else {}
                if action == 'get':
                    want['include[]'] = ['file_search_call.results', 'web_search_call.action.sources']
                elif action == 'resume':
                    want.update(stream=['true'], starting_after=['0'])
                elif action == 'files':
                    want.update(after=['file_a'], order=['desc'], limit=['4'])
                assert query(clean, action, multi) == want
                assert new[key+'clean'] == clean
                assert old[key+'lost'] == new[key+'lost'] == ['lost', clean[1]]
                assert old[key+'pre'] == new[key+'pre'] == BLOCKED
                stats['controls'] += 3

                before, after = old[key+'late'], new[key+'late']
                if not python and action == 'stored':
                    assert before == BLOCKED
                    stats['already_blocked'] += 1
                else:
                    actual = query(before, action, multi)
                    if python and beta and action == 'get':
                        assert actual == want
                        stats['exact' if before == clean else 'order'] += 1
                    else:
                        assert actual != want
                        if beta:
                            assert actual['include[]'] == [
                                'reasoning.encrypted_content', *want.get('include[]', [])]
                        else:
                            assert actual == dict(want, beta=['true'])
                        stats[action] += 1
                if python or action == 'stored':
                    assert after == BLOCKED
                    stats['blocked'] += 1
                else:
                    assert after == clean
                    stats['preserved'] += 1


def check_package(name, client, count, previous, current):
    proof = json.loads((HERE/name).read_bytes())
    assert proof['previous_archive_sha256'] == previous
    assert proof['final_archive_sha256'] == current
    assert len(proof['files']) == count
    assert proof['changed'] == ['tools/serve_responses/' + client + ext for ext in ('.mjs', '.py')]
    assert set(proof['changed']) <= proof['files'].keys()


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    old, new = [json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
                for name in ('before', 'after')]
    assert set(old) == set(new) == set(TAGS)
    stats = Counter()
    for tag in TAGS:
        python = tag.startswith('python-')
        views = ('sync', 'async_') if python else ('node',)
        assert old[tag].keys() == new[tag].keys() == {'version', *views}
        assert old[tag]['version'] == new[tag]['version'] == tag.split('-')[1]
        for view in views:
            check_view(old[tag][view], new[tag][view], python, stats)
    assert stats == Counter(controls=690, already_blocked=2, exact=8, order=8,
                            cancel=40, delete=40, recover=40, resume=40, get=24,
                            eval=10, files=10, stored=8, blocked=186, preserved=44), stats
    check_package('readback.json', 'stream_client', 8,
                  'c05b89daa35822e7f611d2581216b4c2849f4d908806fdb6b92860ac0612a67a',
                  '68bd9a4830ccc31fe9342647b848634649f095108f7f03f9fcfcb531e2938eb5')
    check_package('eval-readback.json', 'eval_client', 5,
                  '5aed83ddcea091e3f4d3c31091499c74918314524473a332df6baa07a25cc896',
                  '9b37a5553182cca824ae0ee4dc91436668e25055d2959e9bceadb52e8e58f972')
    print('920 pairs, 690 controls, 212 prior query changes, 186 blocked and 44 unchanged late sends')
