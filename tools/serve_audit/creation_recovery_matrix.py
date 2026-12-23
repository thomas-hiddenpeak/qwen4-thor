"""Expand the frozen SDK method index with separate, source-labelled recovery observations."""
import argparse
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[2] / 'docs/evidence'
DIRECTORY = 'serve-creation-recovery-matrix-20261217'
METHODS = 'serve-eval-client-contract-20261207/matrix.csv'
READERS = 'serve-responses-receipt-client-20261217'
STAGES = {
    'chat': 'serve-chat-creation-replay-20261217',
    'response': 'serve-response-creation-replay-20261217',
    'keyed': 'serve-responses-creation-receipt-20261217',
}
ROUTE = '/v1/responses'
CHAT = '/v1/chat/completions'
COLUMNS = ('method', 'path', 'sdk', 'sdk_access', 'operation', 'format', 'case',
           'source', 'http_attempts', 'retry_counts', 'outcome', 'evidence')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fingerprint(value):
    body = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    return sha256(body.encode()).hexdigest()


def bound_record(evidence, stage, name):
    directory = evidence/stage
    receipt = json.loads((directory/'change-validation.json').read_bytes())
    body = (directory/name).read_bytes()
    require(sha256(body).hexdigest() == receipt['artifacts'][f'docs/evidence/{stage}/{name}'],
            'Evidence identity changed')
    return json.loads(gzip.decompress(body) if name.endswith('.gz') else body)


def sdk_index(evidence):
    with (evidence/METHODS).open(newline='') as source:
        rows = list(csv.DictReader(source))
    index = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access'] for r in rows}
    require(len(index) == len(rows) == 231*6, 'Changed or duplicate SDK method')
    versions = sorted({r['sdk'] for r in rows})
    require(len(versions) == 6 and all(index.get(('POST', path, sdk)) == 'resource'
                                      for path in (CHAT, ROUTE) for sdk in versions),
            'Missing SDK creation method')
    return versions


def check_original(run, first, style, chat):
    raw = run['wire'][first['name']]
    identity = run['ids'][style]
    require(identity and run['answers'][style] == '42', 'Missing original answer')
    if style != 'sse':
        require(json.loads(raw)['id'] == identity, 'Wrong first ID')
        return
    frames = [line[6:] for line in raw.splitlines() if line.startswith('data: ')]
    if chat:
        require(len(frames) > 1 and frames[-1] == '[DONE]' and
                all(json.loads(frame)['id'] == identity for frame in frames[:-1]),
                'Missing Chat stream or wrong ID')
        return
    events = [json.loads(frame) for frame in frames]
    require([e['sequence_number'] for e in events] == list(range(10)) and
            events[0]['type'] == 'response.created' and
            events[-1]['type'] == 'response.completed' and
            events[-1]['response']['status'] == 'completed' and
            events[0]['response']['id'] == events[-1]['response']['id'] == identity,
            'Wrong Responses stream or ID')
    return events[-1]['response']


def automatic(versions, observations, replays):
    require(replays.keys() == observations.keys() == STAGES.keys(), 'Unexpected replay source')
    for campaign, stage in STAGES.items():
        chat = campaign == 'chat'
        keyed = campaign == 'keyed'
        path = CHAT if chat else ROUTE
        formats = ('json' if chat else 'background', 'sse')
        run = observations[campaign]
        require(run['status'] == 'PASS' and set(run['sdk']) == set(replays[campaign]) == set(formats),
                'Missing format or failed device run')
        requests = {r['name']: r for r in run['requests']}
        require(len(requests) == len(run['requests']), 'Ambiguous device request')
        samples = {r['label']: (r['prompt'], r['generated']) for r in run['observations']}
        require(len(samples) == len(run['observations']), 'Ambiguous generation sample')
        previous = samples['baseline']
        for style in formats:
            first, again = (requests[style+'-'+n] for n in ('0', '1'))
            actual = run['sdk'][style]
            counters = samples[first['name']]
            require(counters == samples[again['name']] and
                    all(a > b for a, b in zip(counters, previous)), 'Unexpected token counts')
            previous = counters
            require(actual['sdk'] in versions and first['status'] == 200 and
                    first['retry'] == '0' and again['retry'] == '1' and
                    first['method'] == again['method'] == 'POST' and
                    first['path'] == again['path'] == path and first['tenant'] == again['tenant'] and
                    first['body'] == again['body'] and first.get('stored') == again.get('stored') and
                    bool(first.get('stored')) == keyed, 'Device request binding changed')
            body = json.loads(first['body'])
            require(body['stream'] is (style == 'sse') and body.get('store', True) is True and
                    body.get('background', False) is (style == 'background'), 'Wrong creation profile')
            completed_stream = check_original(run, first, style, chat)
            raw = run['wire'][again['name']]
            if keyed:
                if style == 'sse':
                    require(raw == run['wire'][first['name']], 'Replayed stream changed')
                    result = completed_stream
                else:
                    result = json.loads(raw)
                require(again['status'] == 200 and result['status'] == 'completed' and
                        result['id'] == run['ids'][style], 'Different stored Response')
                expected = dict(status='completed', id=result['id'], text='42')
                outcome = '200/completed'
            else:
                code = 'stored_chat_outcome_unknown' if chat else 'response_creation_outcome_unknown'
                require(again['status'] == 409 and json.loads(raw)['error']['code'] == code and
                        again['headers']['x-should-retry'] == 'false', 'Unsafe retry decision')
                expected = dict(status=409, code=code)
                outcome = '409/'+code
            expected['attempts'] = ['0', '1']
            require(actual == dict(expected, sdk=actual['sdk']), 'Unexpected device SDK result')
            offline = replays[campaign][style]
            require(set(offline) == set(versions)-{actual['sdk']}, 'Replay duplicates or omits a version')
            for sdk in versions:
                source = 'thor_tls'
                if sdk in offline:
                    source = 'offline_sdk'
                    require(offline[sdk] == dict(
                        requests=[dict(retry=k, target=path, body=fingerprint(body),
                                       key=fingerprint(first['stored']) if keyed else None)
                                  for k in expected['attempts']],
                        reply=sha256(raw.encode()).hexdigest(), sdk_result=dict(expected, sdk=sdk)),
                        'Replay differs from bound device response')
                yield ('POST', path, sdk, 'resource', 'automatic_retry', style,
                       'stored_key' if keyed else 'unkeyed', source, 2, '0 1', outcome, stage)


def explicit(versions, results):
    # Keep SDK-only counterexamples separate from unchanged recorded wire.
    cases = {
        'completed':'completed', 'sse':'completed', 'queued':'queued', 'working':'in_progress',
        'missing':409, 'removed':404, 'unavailable':503, 'mismatch':'invalid',
        'stream-mismatch':'invalid', 'truncated':'invalid', 'wrong-model':'invalid',
        'no-store':'invalid', 'selector':'completed', 'omitted-stream':404,
    }
    require(set(results) == set(versions), 'Missing standalone SDK')
    for sdk in versions:
        modes = (False, True) if sdk.startswith('python-') else (True,)
        expected = [dict(name=name, asynchronous=mode, requests=[['POST', '0', ROUTE]], outcome=outcome)
                    for mode in modes for name, outcome in cases.items()]
        require(results[sdk] == expected, 'Incorrect lookup, retry or result')
        for row in results[sdk]:
            case = row['name']
            source = ('offline_sdk' if case in ('completed','sse','queued','working','removed')
                      else 'offline_variant')
            operation = 'lookup_async' if row['asynchronous'] else 'lookup_sync'
            style = 'sse' if case in ('sse','stream-mismatch','truncated') else 'json'
            yield ('POST', ROUTE, sdk, 'resource', operation, style, case, source, 1, '0',
                   row['outcome'], READERS)


def build(evidence=EVIDENCE):
    versions = sdk_index(evidence)
    observations = {key:bound_record(evidence, stage, 'observation.json.gz')['after']['business']
                    for key, stage in STAGES.items()}
    replays = json.loads((evidence/DIRECTORY/'replays.json').read_bytes())
    results = bound_record(evidence, READERS, 'results.json')
    rows = list(automatic(versions, observations, replays)) + list(explicit(versions, results))
    output = io.StringIO()
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    return output.getvalue()


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--check', action='store_true')
    table = build()
    if cli.parse_args().check:
        require((EVIDENCE/DIRECTORY/'matrix.csv').read_bytes() == table.encode(), 'Stale recovery matrix')
    else:
        print(table, end='')
