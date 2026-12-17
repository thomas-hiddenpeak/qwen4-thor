"""Extend the published recovery matrix with keyed Chat retries and one-shot lookups."""
import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.serve_audit import creation_recovery_matrix as base
from tools.serve_audit.creation_recovery_matrix import CHAT, bound_record, fingerprint, require

STAGE = 'serve-chat-creation-receipt-20261217'
DIRECTORY = 'serve-chat-recovery-matrix-20261217'
DENIAL = 'stored_write_outcome_unknown'
LOOKUPS = {
    'json-explicit': 'json', 'sse-explicit': 'sse', 'tool-lookup': 'tool',
    'answer-lookup': 'answer', 'foreign-query': 'json', 'missing': 'json', 'deleted': 'json',
}
FIRST = {'json': 'json-0', 'sse': 'sse-0', 'tool': 'tool-first', 'answer': 'answer-first'}


def inputs(evidence):
    run = bound_record(evidence, STAGE, 'observation.json.gz')['after']['business']
    retry = bound_record(evidence, STAGE, 'unit.json.gz')['sdk']
    lookups = json.loads((evidence / DIRECTORY / 'lookups.json').read_bytes())
    return base.sdk_index(evidence), run, retry, lookups


def check_counters(run):
    require(run['status'] == 'PASS' and run['mode'] == 'after' and
            [r['label'] for r in run['observations']] == [
                'baseline', 'json-0', 'json-1', 'json-read', 'sse-0', 'sse-1', 'sse-read',
                'restrictions', 'tool-first', 'tool-recovered', 'answer-first', 'complete'],
            'Missing or reordered generation observations')
    previous = (0, 0)
    seen = []
    for sample in run['observations']:
        label = sample['label']
        counts = sample['prompt'], sample['generated']
        if label in FIRST.values():
            require(all(a > b for a, b in zip(counts, previous)), 'Missing generation')
            seen.append(label)
        else:
            require(counts == previous, 'Repeated generation during Chat recovery')
        previous = counts
    require(seen == list(FIRST.values()) and previous == (662, 28), 'Wrong generation totals')


def project(raw, kind, run):
    """Compare message, usage and call identity. Chat chunk boundaries may change."""
    rid = run['ids'][kind]
    tool = None
    if kind in ('sse', 'tool'):
        require(raw.endswith('data: [DONE]\r\n\r\n') and raw.count('[DONE]') == 1,
                'Incomplete Chat stream')
        frames = [s for s in raw.splitlines() if s and s != 'data: [DONE]']
        require(all(s.startswith('data: ') for s in frames), 'Invalid Chat event')
        chunks = [json.loads(s[6:]) for s in frames]
        require(len(chunks) > 1 and all(c['id'] == rid and c['object'] == 'chat.completion.chunk'
                                       for c in chunks), 'Chat chunk belongs to another response')
        require(not chunks[-1]['choices'] and all(len(c['choices']) == 1 and c['usage'] is None
                                                   for c in chunks[:-1]),
                'Malformed Chat choices')
        choices = [c['choices'][0] for c in chunks[:-1]]
        require(all(item['index'] == 0 for item in choices) and
                all(item['finish_reason'] is None for item in choices[:-1]), 'Early finish')
        finish = choices[-1]['finish_reason']
        deltas = [item['delta'] for item in choices]
        text = ''.join(d.get('content') or '' for d in deltas)
        parts = [c for d in deltas for c in d.get('tool_calls', [])]
        if kind == 'tool':
            require(len(run['reads']) == 1 and {c['index'] for c in parts} == {0} and
                    [c['type'] for c in parts if 'type' in c] == ['function'], 'Wrong tool count')
            ids = [c['id'] for c in parts if 'id' in c]
            require(ids == [run['reads'][0]['call_id']], 'Wrong tool identity')
            tool = [ids[0], ''.join(c['function'].get('name', '') for c in parts),
                    ''.join(c['function'].get('arguments', '') for c in parts)]
            require(tool[1:] == ['read_release_record', '{}'], 'Wrong tool arguments')
        else:
            require(not parts, 'Unexpected tool')
        usage = chunks[-1]['usage']
    else:
        reply = json.loads(raw)
        require(reply['id'] == rid and len(reply['choices']) == 1, 'Wrong JSON identity')
        choice = reply['choices'][0]
        require(choice['index'] == 0 and not choice['message'].get('tool_calls'), 'Wrong JSON choice')
        finish, text, usage = choice['finish_reason'], choice['message']['content'], reply['usage']
    require(finish == ('tool_calls' if tool else 'stop') and
            text == {'json': '42', 'sse': '42', 'answer': '792', 'tool': ''}[kind],
            'Changed stored response')
    counts = [usage[k] for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')]
    require(all(type(n) is int and n > 0 for n in counts) and sum(counts[:2]) == counts[2],
            'Invalid Chat usage')
    return dict(id=rid, finish=finish, text=text, tool=tool, usage=counts)


def rows(versions, run, retry, lookups):
    check_counters(run)
    req = {r['name']: r for r in run['requests']}
    require(len(req) == len(run['requests']) and set(req) == set(run['wire']), 'Duplicate or missing request')
    require(set(lookups) == set(versions) and set(run['sdk']) == {'json', 'sse'} and
            len(retry) == 10 and len(set(run['ids'].values())) == 4, 'Missing SDK coverage')
    keys = dict(json='receipt-python', sse='receipt-node', tool='project-call', answer='project-answer')
    stored = {}

    def check(name, kind, attempt=None, *, lookup=False, denied=False):
        request = req[name]
        body = json.loads(request['body'])
        original = json.loads(req[FIRST[kind]]['body'])
        if lookup:
            original['q4t_replay_only'] = True
        media = 'text/event-stream' if kind in ('sse', 'tool') else 'application/json'
        require(request['headers']['content-type'].partition(';')[0] == media and
                request['path'] == CHAT and request['method'] == 'POST' and
                request['tenant'] == ('beta' if name == 'foreign-query' else 'alpha') and
                request['retry'] == attempt and request['status'] == (409 if denied else 200) and
                request['stored'] == ('absent' if name == 'missing' else keys[kind]),
                'Wrong Chat request or tenant')
        require(body['store'] is True and body['stream'] is (kind in ('sse', 'tool')) and
                ('q4t_replay_only' in body) == lookup and
                fingerprint(body) == fingerprint(original), 'Chat body differs from original')
        raw = run['wire'][name]
        if denied:
            require(json.loads(raw)['error']['code'] == DENIAL and
                    request['headers'].get('x-should-retry') == 'false' and
                    'retry-after' not in request['headers'], 'Unsafe lookup error')
            result = dict(status=409, code=DENIAL)
        else:
            result = project(raw, kind, run)
            require(stored.setdefault(kind, result) == result, 'Different Chat receipt')
        return dict(calls=[dict(body=fingerprint(body), key=fingerprint(request['stored']), retry='0')],
                    result=result, wire=sha256(raw.encode()).hexdigest())

    for kind, first in FIRST.items():
        check(first, kind, '0' if kind in ('json', 'sse') else None)
    for style, device in [('json', 'python-3.55.1'), ('sse', 'node-7.47.0')]:
        check(style + '-1', style, '1')
        for sdk in versions:
            live = sdk == device
            result = dict(attempts=['0', '1'], status='completed', sdk=sdk,
                          id=run['ids'][style], text='42')
            if live:
                require(run['sdk'][style] == result, 'Incorrect device Chat retry')
            else:
                require(dict(result, mode=style) in retry, 'Missing SDK Chat retry')
            yield ('POST', CHAT, sdk, 'resource', 'automatic_retry', style, 'stored_key',
                   'thor_tls' if live else 'offline_sdk', 2, '0 1', '200/completed', STAGE)

    for name, kind in LOOKUPS.items():
        denied = name in ('foreign-query', 'missing', 'deleted')
        observed = check(name, kind, lookup=True, denied=denied)
        outcome = '409/' + DENIAL if denied else '200/tool_calls' if kind == 'tool' else '200/completed'
        for sdk in versions:
            modes = ('lookup_sync', 'lookup_async') if sdk.startswith('python-') else ('lookup_async',)
            require(set(lookups[sdk]) == set(modes), 'Missing or extra Chat client mode')
            for mode in modes:
                results = lookups[sdk][mode]
                require(results.keys() == LOOKUPS.keys() and fingerprint(results[name]) == fingerprint(observed),
                        'Wrong lookup body, retry count, wire digest or SDK result')
                yield ('POST', CHAT, sdk, 'resource', mode, 'sse' if kind in ('sse', 'tool') else 'json',
                       name, 'offline_sdk', 1, '0', outcome, DIRECTORY)


def build(evidence=base.EVIDENCE):
    original = base.build(evidence)
    require(original.encode() == (evidence / base.DIRECTORY / 'matrix.csv').read_bytes(),
            'Previous recovery matrix changed')
    output = io.StringIO()
    output.write(original)
    csv.writer(output, lineterminator='\n').writerows(rows(*inputs(evidence)))
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    options = parser.parse_args()
    table = build()
    if options.check:
        require((base.EVIDENCE / DIRECTORY / 'matrix.csv').read_bytes() == table.encode(),
                'Stale Chat recovery matrix')
    else:
        print(table, end='')


if __name__ == '__main__':
    main()
