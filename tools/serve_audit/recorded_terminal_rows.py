"""Join retained Thor terminal projections to the exact GET and SDK that read them."""
import csv
from hashlib import sha256
import json

from tools.serve_audit.creation_recovery_matrix import (
    EVIDENCE, METHODS, bound_record, fingerprint, require, sdk_index)

TABLE = 'serve-beta-recorded-terminals-20261222'
TARGET = '/v1/responses/{response_id}'
BETA = TARGET + '?beta=true'
STATES = ('failed', 'incomplete')
STEPS = ('lookup', 'resume', 'replay')


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def captures(evidence):
    proof = evidence/'serve-responses-search-stream-sdk-20261128/terminal-clients.json'
    source = json.loads(proof.read_bytes())['sources']
    failed = json.loads((evidence/TABLE/'failed.json').read_bytes())
    final = failed['events'][-1]['response']
    require(sha256(pack(final).encode()).hexdigest() == source['failed']['http_get'],
            'Changed original failed response')
    path = evidence/'serve-responses-summary-business-20261109/business-02/incomplete.wire'
    raw = path.read_bytes()
    require(source['incomplete']['path'] == 'docs/evidence/' + path.relative_to(evidence).as_posix()
            and sha256(raw).hexdigest() == source['incomplete']['blob'], 'Changed incomplete stream')
    events = [json.loads(line[5:]) for line in raw.splitlines() if line.startswith(b'data:')]
    request = json.loads(path.with_name('incomplete.request.json').read_bytes())['request']
    return dict(failed=failed, incomplete=dict(events=events, request=request))


def cases(sdk, evidence=EVIDENCE):
    """Apply the spelling and output_text views from the retained SDK profiles."""
    result = {}
    for state, row in captures(evidence).items():
        events = row['events']
        last = events[-1]
        require([e['sequence_number'] for e in events] == list(range(len(events)))
                and last['type'] == 'response.' + state, 'Changed recorded event sequence')
        for event in events:
            reply = event.get('response', {})
            if sdk in ('python-2.8.1', 'node-6.34.0') and reply.get('prompt_cache_retention') == 'in_memory':
                reply['prompt_cache_retention'] = 'in-memory'
        terminal = last['response']
        require(terminal['status'] == state, 'Wrong recorded status')
        saved = pack(terminal)
        if sdk == 'node-6.34.0':
            terminal['output_text'] = ''.join(
                p['text'] for item in terminal['output'] if item['type'] == 'message'
                for p in item['content'] if p['type'] == 'output_text')
        chunks = ['event: ' + e['type'] + '\r\ndata: ' + pack(e) + '\r\n\r\n' for e in events]
        for beta in (False, True):
            key = ('beta/' if beta else 'standard/') + state
            result[key] = dict(rid=terminal['id'], request=row['request'], beta=beta,
                               last=last['sequence_number'], lookup=saved,
                               resume=chunks[-1], replay=''.join(chunks))
    result['beta/foreign'] = denial(evidence)
    return result


def denial(evidence):
    # Only parsed JSON survives for this beta GET. Preserve the distinction
    # from the older ordinary GET for which the raw HTTP body is available.
    from tools.serve_audit import beta_delete_rows
    business = bound_record(evidence, beta_delete_rows.TABLE, 'observation.json.gz')['business']
    create, foreign, before = business['events'][:3]
    rid = create['body']['id']
    target = BETA.format(response_id=rid)
    require(create['name'] == 'plain-create' and create['tenant'] == before['tenant'] == 'alpha'
            and before['body']['id'] == rid and before['status'] == 200
            and before['path'] == foreign['path'] == target and foreign['name'] == 'foreign'
            and foreign['tenant'] == 'beta' and foreign['method'] == 'GET' and foreign['beta'] is None
            and foreign['status'] == 404 and foreign['body']['error']['code'] == 'object_not_found',
            'Changed beta denial source or tenant')
    return dict(beta=True, request=create['input'], rid=rid, lookup=pack(foreign['body']), status=404)


def load(evidence):
    """Verify the archived reader runs and both sides of the transport."""
    directory = evidence/TABLE
    receipt = json.loads((directory/'change-validation.json').read_bytes())
    for name in ('extract.py', 'failed.json', 'run.py', 'read.py', 'read.mjs'):
        require(sha256((directory/name).read_bytes()).hexdigest() ==
                receipt['artifacts'][f'docs/evidence/{TABLE}/{name}'], 'Changed recorded terminal capture')
    data = bound_record(evidence, TABLE, 'source.json.gz')
    require(data == bound_record(evidence, TABLE, 'standalone.json.gz'), 'Different standalone results')
    return data


def terminal(row):
    resource = json.loads(row['lookup'])
    error, limit, usage = (resource[k] for k in ('error', 'incomplete_details', 'usage'))
    return dict(id=resource['id'], state=resource['status'],
                error=None if error is None else [error['code'], error['type'], error['message']],
                limit=limit['reason'] if limit else None,
                tokens=[usage[k] for k in ('input_tokens', 'output_tokens', 'total_tokens')])


def coverage(details, versions, index):
    """Promote only complete, selector-specific pairs in the SDK index."""
    covered = set()
    for key, events in details.items():
        retained = [e for e in events if e['evidence'] == TABLE
                    or e['source'] in ('recorded_thor_memory', 'recorded_thor_json')]
        if not retained:
            continue
        method, path, sdk = key
        require(method == 'GET' and path in (TARGET, BETA), 'Unexpected recorded terminal route')
        prefix = 'beta/' if path == BETA else 'standard/'
        adapter = 'resource' if index[key]['sdk_access'] == 'resource' else 'resource_query'
        modes = ('async',) if sdk.startswith('node-') else ('sync', 'async')
        expected = {(prefix + state, 'terminal_' + step + '_' + mode,
                     'json' if step == 'lookup' else 'sse', '200/' + state, 'recorded_thor_memory')
                    for state in STATES for step in STEPS for mode in modes}
        if path == BETA:
            expected.update(('beta/foreign', 'terminal_lookup_' + mode, 'json',
                             '404/object_not_found', 'recorded_thor_json') for mode in modes)
        actual = {(e['case'], e['operation'], e['format'], e['outcome'], e['source']) for e in retained}
        require(len(retained) == len(expected) and actual == expected and all(
            e['evidence'] == TABLE and
            e['http_attempts'] == '1' and e['retry_counts'] == '0' and
            e['sdk_access'] == adapter for e in retained),
            'Incomplete or mismatched recorded terminal observations')
        covered.add(key)
    require(not covered or len(covered) == 2 * len(versions), 'Missing SDK or selector for terminal replay')
    return covered


def rows(evidence, data):
    versions = sdk_index(evidence)
    require(set(data) == set(versions), 'Missing terminal SDK')
    with (evidence/METHODS).open(newline='') as source:
        access = {(r['sdk'], '/v1'+r['path']):r['sdk_access']
                  for r in csv.DictReader(source) if r['method'] == 'GET'}
    for sdk in versions:
        samples = cases(sdk, evidence)
        modes = ('node',) if sdk.startswith('node-') else ('sync', 'asynchronous')
        require(data[sdk].keys() == set(modes), 'Missing terminal reader')
        for mode in modes:
            report = data[sdk][mode]
            require(report.keys() == samples.keys(), 'Changed terminal scenarios')
            for label, row in samples.items():
                path = BETA if row['beta'] else TARGET
                adapter = 'resource' if access[sdk, path] == 'resource' else 'resource_query'
                suffix = '_sync' if mode == 'sync' else '_async'
                if label == 'beta/foreign':
                    call = dict(method='GET', path=TARGET.format(response_id=row['rid']),
                                query=[['beta', 'true']], retry='0', sha256=sha256(row['lookup'].encode()).hexdigest())
                    result = dict(json.loads(row['lookup'])['error'], status=404, exception='NotFoundError')
                    expected = dict(step='lookup', call=call, result=result, access=adapter, cursor=None)
                    require(fingerprint(report[label]) == fingerprint([expected]), 'Changed beta 404 observation')
                    yield ('GET', path, sdk, adapter, 'terminal_lookup' + suffix, 'json', label,
                           'recorded_thor_json', 1, '0', '404/object_not_found', TABLE)
                    continue
                result = terminal(row)
                for step, observed in zip(STEPS, report[label], strict=True):
                    query = {'beta': 'true'} if row['beta'] else {}
                    if step != 'lookup':
                        query['stream'] = 'true'
                    if step == 'resume':
                        query['starting_after'] = str(row['last'] - 1)
                    call = dict(method='GET', path=TARGET.format(response_id=row['rid']),
                                query=sorted(query.items()), retry='0',
                                sha256=sha256(row[step].encode()).hexdigest())
                    cursor = [row['last'] - 1, False] if step == 'lookup' else [row['last'], True]
                    expected = dict(step=step, call=call, result=result, access=adapter, cursor=cursor)
                    require(fingerprint(observed) == fingerprint(expected),
                            'Changed recorded terminal, selector, position or request')
                    operation = 'terminal_' + step + suffix
                    yield ('GET', path, sdk, adapter, operation, 'json' if step == 'lookup' else 'sse',
                           label, 'recorded_thor_memory', 1, '0', '200/' + result['state'], TABLE)
