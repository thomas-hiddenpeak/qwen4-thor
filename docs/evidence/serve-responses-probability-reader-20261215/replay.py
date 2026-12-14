"""Replay native score receipts. Derive negatives from copies, keeping text and IDs."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
origin = here.parent / 'serve-responses-business-20261109/business-01'


def cases():
    rows = {}
    def wire(name):
        return (origin / ('probabilities' + name + '.wire')).read_bytes().decode()
    def options(name):
        return json.loads((origin / ('probabilities' + name + '.request.json')).read_bytes())
    request = options('')['request']
    body = json.loads(wire(''))
    text = body['output'][0]['content'][0]
    assert wire('') == wire('-get')
    assert request['top_logprobs'] == body['top_logprobs'] == 2
    assert text['text'] == '42' and len(text['logprobs']) == 2
    assert request['include'] == ['message.output_text.logprobs']
    for source in ('-get', '-replay'):
        row = options(source)
        assert row['id'] == body['id'] and row['query']['include'] == request['include']
    raw = wire('-replay')
    events = [json.loads(s[6:]) for s in raw.splitlines() if s.startswith('data: ')]
    assert [e['sequence_number'] for e in events] == list(range(10))
    assert events[-1]['response'] == body
    assert [d['delta'] for d in events[4:6]] == ['4', '2']

    def add(name, valid=True, *, mode='direct', resource=None, data=None,
            start=None, posted=None, projected=False):
        options = deepcopy(posted if posted is not None else request)
        streaming = mode in ('stream', 'lookup')
        if streaming:
            options['stream'] = True
        stream = ''
        if streaming:
            if data is None and start is None:
                stream = raw
            else:
                point = 0 if start is None else start + 1
                stream = ''.join('event: ' + item['type'] + '\r\ndata: ' +
                                 json.dumps(item) + '\r\n\r\n'
                                 for item in (events if data is None else data)[point:])
        assert name not in rows
        rows[name] = dict(request=options, id=body['id'], mode=mode, valid=valid, start=start,
                          raw=json.dumps(resource) if resource is not None else wire(''),
                          include=[] if projected else request['include'],
                          stream=stream, answer='42', types=['message'])

    add('create', mode='create')
    add('get')
    add('replay', mode='stream')
    add('repeated-include', posted=dict(request, include=request['include'] * 12))
    add('resume-second', mode='stream', start=4)
    add('resume-done', mode='stream', start=5)
    add('resume-item', mode='stream', start=7)
    add('resume-terminal', mode='stream', start=8)
    add('prefix-lookup', mode='lookup', data=events[:5])
    add('middle-lookup', mode='lookup', data=events[:6], start=4)
    add('top-only-create', mode='create', posted={k:v for k,v in request.items() if k != 'include'})
    redacted = deepcopy(body)
    redacted['output'][0]['content'][0]['logprobs'] = []
    add('redacted', resource=redacted, projected=True)
    add('hidden-create', False, mode='create', resource=redacted)
    add('missing-get', False, resource=redacted)
    add('visible-redacted', False, projected=True)
    add('different-count', False, resource=dict(body, top_logprobs=1))
    add('unrequested', False, mode='create', posted=dict(request, include=[], top_logprobs=0),
        resource=dict(body, top_logprobs=0))

    def corrupt(resource):
        return resource['output'][0]['content'][0]['logprobs']

    for name, field, value, alt in [
        ('positive', 'logprob', 0.5, False), ('byte', 'bytes', [256], False),
        ('invalid-candidate', 'logprob', 0.25, True), ('candidate-byte', 'bytes', [-1], True),
        ('extra-candidate', 'top_logprobs', text['logprobs'][0]['top_logprobs'] * 2, False),
    ]:
        value_copy = deepcopy(body)
        token = corrupt(value_copy)[0]
        if alt:
            token = token['top_logprobs'][0]
        token[field] = value
        add(name, False, resource=value_copy)

    for name, index, field, value, alt in [
        ('delta-score', 4, 'logprob', -1, False),
        ('positive-delta', 4, 'logprob', 1, False),
        ('suffix-token', 5, 'token', '3', False),
        ('suffix-candidate', 5, 'token', '5', True),
        ('done-score', 6, 'logprob', -0.21, True),
        ('part-bytes', 7, 'bytes', [32], False),
        ('item-bytes', 8, 'bytes', [33], True),
        ('terminal-bytes', 9, 'bytes', [34], False),
        ('terminal-score', 9, 'logprob', -2, True),
    ]:
        broken = deepcopy(events)
        event = broken[index]
        if index < 7:
            token = event['logprobs'][0]
        elif index == 7:
            token = event['part']['logprobs'][0]
        elif index == 8:
            token = event['item']['content'][0]['logprobs'][0]
        else:
            token = corrupt(event['response'])[0]
        if alt:
            token = token['top_logprobs'][0]
        token[field] = value
        start = 4 if index == 5 else 7 if index == 8 else None
        add(name, False, mode='stream', data=broken, start=start)
    for index in (4, 6):
        broken = deepcopy(events)
        broken[index]['logprobs'] = []
        add('empty-' + str(index), False, mode='stream', data=broken)
    broken = deepcopy(body)
    corrupt(broken)[0]['logprob'] = -8
    add('prefix-drift', False, mode='lookup', data=events[:5], resource=broken)
    add('lookup-hidden', False, mode='lookup', data=events[:5], resource=redacted)
    return rows



def run():
    plan, sdk6, sdk7, src, out = map(Path, sys.argv[1:])
    paths = json.loads(plan.read_bytes())['sdks']
    paths.update({'node-6.34.0': str(sdk6), 'node-7.47.0': str(sdk7)})
    matrix = cases()

    def check(label):
        lang, version = label.split('-')
        location = paths[label]
        cmd = ([location, '-IB', here / 'read.py', src] if lang == 'python' else
               ['node', here / 'read.mjs', src, location, version])
        result = json.loads(subprocess.check_output(cmd, input=json.dumps(matrix).encode(), timeout=60))
        assert result['sdk'] == label
        return label, result['result']

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(pool.map(check, paths))
    valid = [name for name, row in matrix.items() if row['valid']]
    hashes = {name: hashlib.sha256((src / name).read_bytes()).hexdigest()
              for name in ('stream_client.py', 'stream_client.mjs', 'stream_client.d.mts')}
    out.write_text(json.dumps(dict(readers=hashes, valid=valid, results=results), separators=(',', ':')) + '\n')
    for label, rows in results.items():
        print(label, len(rows), 'rejected positives', [k for k in valid if not rows[k][0]],
              'misses', sum(v[0] for k, v in rows.items() if k not in valid))


if __name__ == '__main__':
    run()
