"""Verify retained CPU outcomes and the two independent client identities."""
from pathlib import Path
import gzip
import hashlib
import json
import re
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(here))
from cases import cases, encode


def load(path):
    return json.loads(path.read_bytes())


def check_files():
    prev = load(here.parent/'serve-sdk-chat-receipts-20261218/readback.json')
    client = load(here/'readback.json')
    assert prev['final_archive_sha256'] == client['previous_archive_sha256']
    assert client['previous_archive_sha256'] != client['final_archive_sha256']
    assert len(client['files']) == 8 and prev['files'].keys() == client['files'].keys()
    changed = {p for p, h in client['files'].items() if h != prev['files'][p]}
    assert changed == set(client['changed']) == {
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
    native = load(here/'native.json')
    assert native['build']['passed'] and len(native['sources']) > 30
    for path, digest in (client['files'] | native['sources']).items():
        assert hashlib.sha256((root/path).read_bytes()).hexdigest() == digest


def count(x):
    if isinstance(x, dict):
        return 1 + sum(1 + count(v) for v in x.values())
    if isinstance(x, list):
        return 1 + sum(map(count, x))
    return 1


def check_cases():
    rows = load(here/'observations.json')
    inputs = dict(cases())
    assert rows.keys() == inputs.keys() and len(rows) == 16
    rejected = {'5040', '5041', 'one-over', 'split-over', 'uri', 'end'}
    fixed = {'4097', '4800', '5036', 'parts', 'chat-full', 'preflight-full'}
    for name, row in rows.items():
        raw = encode(inputs[name]).encode()
        assert hashlib.sha256(raw).hexdigest() == row['sha256']
        for kind in ('chat', 'preflight'):
            ok = name not in rejected and not (kind == 'preflight' and name == 'chat-full')
            assert row[kind]['accepted'] is ok
            if not ok:
                err = row[kind]['response']['error']
                if name in ('uri', 'end'):
                    assert 'annotations[4096].url_citation.' in err['param']
                else:
                    assert err['code'] == 'invalid_json' and 'JSON value limit' in err['message']
        for client in ('python', 'node'):
            after = row['after_'+client]
            assert (after == 'ok') == (name not in rejected)
            if name in ('uri', 'end'):
                assert 'citation' in after
            before_ok = (name not in rejected | fixed) or (client == 'node' and name == 'split-over')
            assert (row['before_'+client] == 'ok') == before_ok
    assert [count(inputs[k]) for k in ('preflight-full','chat-full','one-over')] == [65534,65536,65537]


def check_reports():
    logs = json.loads(gzip.decompress((here/'reports.json.gz').read_bytes()))
    assert logs.pop('--check-semantics') == ''
    node = logs.pop('tools/examples/js/test_chat_client.mjs')
    assert '# pass 139\n# fail 0\n# cancelled 0\n# skipped 0' in node
    assert 'Chat charges JSON keys' in node and 'historical citations' in node
    assert len(logs) == 7
    assert 'test_citation_history_and_generated_output' in logs['tools/examples/test_chat_client.py']
    assert all(log.endswith('\nOK\n') for log in logs.values())
    assert 139 + sum(int(re.search(r'Ran (\d+) tests', log)[1]) for log in logs.values()) == 358


if __name__ == '__main__':
    assert __debug__
    check_files()
    check_cases()
    check_reports()
    print('16 Chat inputs, 32 native decisions, 32 paired client comparisons, 358 tests')
