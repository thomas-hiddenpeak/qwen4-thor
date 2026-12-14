"""Replay verified native captures with the existing six SDK mock transports."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
reader = here.parent / 'serve-responses-structured-reader-20261215'
patch = 'serve-client-patch-20261126'
shell = 'serve-local-shell-20261126'


def cases(root, lang):
    rows = {}
    for label, run, record in [
            ('patch', 'client-patch-business-01', patch + '/business'),
            ('local', 'local-shell-business-02', shell + '/business'),
            ('program', 'client-patch-program-01', patch + '/program')]:
        receipt = json.loads(subprocess.check_output(
            ['git', 'show', 'HEAD:docs/evidence/' + record + '.json']))['client']

        def load(name):
            data = (root / run / 'create/wire' / name).read_bytes()
            assert hashlib.sha256(data).hexdigest() == receipt['captures'][name]
            return json.loads(data)

        program = label == 'program'
        stored = load('pending.json' if program else 'call.json')
        assert stored['id'] == receipt['response']
        events = [] if program else load('events.json')
        if events:
            assert events[-1]['response']['output'] == stored['output']
            assert [e['sequence_number'] for e in events] == list(range(len(events)))
        # Preserve the actual selectors and limits. Only the reader sees the request.
        request = {k: stored[k] for k in ('model', 'tools', 'tool_choice', 'parallel_tool_calls',
                                           'max_tool_calls') if stored.get(k) is not None}
        request['input'] = 'local SDK replay'

        def add(name, valid=False, mode='direct', *, frames=None, value=None, start=None, opts=None):
            data = stored if value is None else value
            feed = events if frames is None else frames
            if mode == 'lookup' and frames is None:
                feed = feed[:2]
            if mode == 'direct':
                feed = []
            stream = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                             for e in feed if start is None or e['sequence_number'] > start)
            posted = dict(request if opts is None else opts)
            if mode != 'direct':
                posted['stream'] = True
            text = data['output'][0 if lang == 'node' else 1]['content'][0]['text']
            rows[label + '-' + name] = dict(id=stored['id'], request=posted, mode=mode, start=start,
                raw=json.dumps(data), stream=stream, valid=valid, text=text)

        add('stored', True)
        if events:
            add('stream', True, 'stream')
            add('lookup', True, 'lookup')
            start, done = [e['sequence_number'] for e in events if e.get('item', {}).get('id')
                           == stored['output'][-1]['id']]
            for checkpoint in (start - 1, start, done - 1, done):
                add('resume-' + str(checkpoint), True, 'stream', start=checkpoint)
            for name, index in [('start', start), ('done', done), ('terminal', len(events) - 1)]:
                bad = deepcopy(events)
                item = bad[index]['item'] if name != 'terminal' else bad[index]['response']['output'][-1]
                if label == 'local':
                    item['action']['command'].append('other')
                else:
                    item['operation']['path'] = 'different.txt'
                add(name + '-mismatch', mode='stream', frames=bad)
            bad = deepcopy(events)
            bad[done]['item']['call_id'] += '_other'
            add('wrong-done-id', mode='stream', frames=bad, start=done - 1)
            add('lookup-mismatch', mode='lookup', frames=bad[:done + 1])
            add('none', opts=dict(request, tool_choice='none'))
            other = {'type': 'apply_patch' if label == 'local' else 'local_shell'}
            add('swapped-selector', opts=dict(request, tools=[*request['tools'], other], tool_choice=other))
            add('unlisted', opts=dict(request, tools=[], tool_choice='auto'))
            add('missing-required', value=dict(stored, output=stored['output'][:-1]))
        else:
            child = stored['output'][-1]
            add('orphan', value=dict(stored, output=[*stored['output'][:-2], child]))
            add('direct-only', opts=dict(request, tools=[request['tools'][0], {'type': 'apply_patch'}]))
        for mutation in ('bad-payload', 'unfinished', 'duplicate', 'caller'):
            bad = deepcopy(stored)
            item = bad['output'][-1]
            if mutation == 'bad-payload':
                if label == 'local':
                    item['action']['env']['COUNT'] = 4
                elif program:
                    item['operation']['diff'] = '+unexpected'
                else:
                    del item['operation']['diff']
            elif mutation == 'unfinished':
                item['status'] = 'in_progress'
            elif mutation == 'duplicate':
                bad['output'].append(dict(item, id=item['id'] + '_other'))
            else:
                item['caller'] = {'type': 'program', 'caller_id': 'missing'}
            add(mutation, value=bad)
            if events:
                add(mutation + '-get', mode='lookup', value=bad)
                changed = deepcopy(events)
                changed[-1]['response'] = bad
                add(mutation + '-suffix', mode='stream', frames=changed, start=done)
    return rows


def run():
    root, plan, sdk6, sdk7, src, out = map(Path, sys.argv[1:])
    paths = json.loads(plan.read_bytes())['sdks']
    paths.update({'node-6.34.0': str(sdk6), 'node-7.47.0': str(sdk7)})
    matrix = {lang: cases(root, lang) for lang in ['python', 'node']}

    def check(label):
        lang, version = label.split('-')
        location = paths[label]
        cmd = ([location, '-IB', reader / 'read.py', src] if lang == 'python' else
               ['node', reader / 'read.mjs', src, location, version])
        result = json.loads(subprocess.check_output(cmd, input=json.dumps(matrix[lang]).encode(), timeout=60))
        assert result['sdk'] == label
        return label, result['result']

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(pool.map(check, paths))
    valid = [name for name, row in matrix['python'].items() if row['valid']]
    hashes = {name: hashlib.sha256((src / name).read_bytes()).hexdigest()
              for name in ('stream_client.py', 'stream_client.mjs', 'stream_client.d.mts')}
    out.write_text(json.dumps(dict(readers=hashes, valid=valid, results=results), separators=(',', ':')) + '\n')
    for label, rows in results.items():
        print(label, len(rows), 'rejected positives', [k for k in valid if not rows[k][0]],
              'misses', sum(v[0] for k, v in rows.items() if k not in valid))


if __name__ == '__main__':
    run()
