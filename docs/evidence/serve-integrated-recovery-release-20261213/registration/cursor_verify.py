"""Compare native Responses cursor reads with the original sealed service traffic."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import tarfile
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROLES = ('primary', 'fallback')
VERSIONS = ('6.34.0', '7.47.0')
READER = 'tools/serve_responses/stream_client.mjs'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def for_client(events, version):
    projected = deepcopy(events)
    for event in projected:
        event.pop('obfuscation', None)  # The SDK explicitly disabled delta padding.
        if 'response' not in event:
            continue
        response = event['response']
        assert response['prompt_cache_retention'] in ('in-memory', 'in_memory')
        response['prompt_cache_retention'] = 'in-memory' if version == VERSIONS[0] else 'in_memory'
        text = ''.join(part['text'] for item in response['output'] if item['type'] == 'message'
                       for part in item['content'] if part['type'] == 'output_text')
        if 'output_text' in response:
            assert response.pop('output_text') == text
        if version == VERSIONS[0] and text:
            response['output_text'] = text
    return projected


def check_case(case, original, visual, version):
    full = case['full']
    assert case['version'] == version and full == for_client(original, version)
    last = len(full) - 1
    middle = next(e['sequence_number'] for e in full if e['type'] == 'response.output_text.delta')
    terminal = full[-1]['response']
    assert [e['sequence_number'] for e in full] == list(range(last + 1))
    assert case['prefix'] == list(range(middle + 1)) and 0 < middle < last - 1
    assert (case['id'], terminal['id'], terminal['previous_response_id']) == (
        visual['result'], visual['result'], visual['parent'])
    assert (full[-1]['type'], terminal['status']) == ('response.completed', 'completed')
    assert case['calls'] == visual['calls'] and len(set(case['calls'])) == 2
    assert case['submitted'] == case['calls'][::-1] == visual['submitted']
    text = ''.join(p['text'] for m in terminal['output'] if m['type'] == 'message'
                   for p in m['content'] if p['type'] == 'output_text')
    assert json.loads(text) == visual['ordinary'] == {'alpha': 'red', 'beta': 'green'}
    assert len(case['suffixes']) == 3
    for row, cursor in zip(case['suffixes'], (middle, last - 1, last), strict=True):
        assert row['after'] == cursor and row['events'] == full[cursor + 1:]
        assert row['lookups'] == ([case['id']] if cursor == last else [])
        assert row['terminal'] == 'completed'
    assert [row['status'] for row in case['requests']] == [200] * 7 + [400, 404]
    path = '/v1/responses/' + case['id']
    queries = [None, None, middle, last - 1, last, 'stored', 'history', last + 1, middle]
    for row, cursor in zip(case['requests'], queries, strict=True):
        url = urlsplit(row['path'])
        assert url.path == (path + '/input_items' if cursor == 'history' else path)
        if cursor == 'stored':
            query = {}
        elif cursor == 'history':
            query = {'order': ['asc'], 'limit': ['100']}
        else:
            query = {'stream': ['true'], 'include_obfuscation': ['false']}
            if cursor is not None:
                query['starting_after'] = [str(cursor)]
        assert parse_qs(url.query, strict_parsing=True) == query
    return len(case['requests'])


def verify():
    packages = json.loads((HERE/'packages.json').read_bytes())
    captured = json.loads(gzip.decompress((HERE/'cursor-http.json.gz').read_bytes()))
    assert set(captured) == set(ROLES)
    requests = 0
    with tarfile.open(HERE/'managed.http.tar.gz') as http, tarfile.open(HERE/'cursor-records.tar.gz') as records:
        assert set(records.getnames()) == {role + '.json' for role in ROLES}
        for role, run in captured.items():
            visual = json.load(http.extractfile(role+'/sdk.json'))['visual']
            capture = json.loads(gzip.decompress(http.extractfile(role+'/http.json.gz').read()))
            events = [json.loads(line[6:]) for line in capture['reversed'].splitlines() if line.startswith('data: {')]
            raw = records.extractfile(role+'.json').read()
            saved = json.loads(raw)
            record = saved['record']
            assert sha(raw) == run['source_record_sha256'] and sha(pack(record)) == saved['sha256']
            assert sha(pack(record['data'])) == run['source_data_sha256']
            assert record['id'] == visual['result'] and record['data']['request']['stream']
            assert record['data']['events_retained'] and len(events) == len(record['data']['events']) == visual['frames']
            history = record['data']['history']
            assert [r['call_id'] for r in history if r['type'] == 'function_call'] == visual['calls']
            assert [r['call_id'] for r in history if r['type'] == 'function_call_output'] == visual['submitted']
            assert run['manifest_sha256'] == packages[role]['manifest_sha256']
            assert run['reader_sha256'] == packages[role]['client_files'][READER]
            assert set(run['cases']) == set(VERSIONS)
            for version, outcome in run['cases'].items():
                requests += check_case(outcome, events, visual, version)
    assert requests == 36
    return requests


if __name__ == '__main__':
    print(f'{verify()} native Responses GETs verified across two package roles and two Node SDK versions.')
