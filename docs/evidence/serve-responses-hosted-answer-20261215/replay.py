"""Native approvals and final answers, then identical hosted work without its answer."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here.parents[2]), str(here.parent / 'serve-hosted-call-budget-20261214')]
from mixed import originals


def cases():
    rows = {}
    saved = originals()
    for label in ('file-hidden', 'mcp-approval', 'mcp-approved', 'mcp-native-tunnel'):
        row = saved[label]
        request, events, terminal = row['request'], row['events'], row['resource']
        assert request['text']['format']['type'] == terminal['text']['format']['type'] == 'json_schema'
        approval = label == 'mcp-approval'
        last = terminal['output'][-1]
        assert last['type'] == ('mcp_approval_request' if approval else 'message')
        answer = None if approval else last['content'][0]['text']

        def add(name, valid, value, mode='direct', seq=None, data=None):
            raw = json.dumps(value)
            if not events and valid:
                raw = row['wire']
            stream = ''
            if mode != 'direct':
                start = 0 if seq is None else seq + 1
                if valid and mode == 'stream' and seq is None:
                    stream = row['wire']
                else:
                    stream = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                                     for e in data[start:])
            rows[label + '-' + name] = dict(
                request=request, id=terminal['id'], raw=raw, stream=stream, start=seq,
                mode=mode, valid=valid, answer=answer, types=[x['type'] for x in terminal['output']])

        add('json', True, terminal)
        if approval:
            continue
        broken = deepcopy(terminal)
        broken['output'].pop()
        broken.pop('output_text', None)
        add('no-answer-json', False, broken)
        if events:
            begin = next(i for i, event in enumerate(events)
                         if event['type'] == 'response.output_item.added'
                         and event['item']['type'] == 'message')
            assert events[begin-1]['type'] == 'response.output_item.done'
            assert events[-1]['type'] == 'response.completed'
            assert [e['sequence_number'] for e in events] == list(range(len(events)))
            # Preserve every real tool event. Remove all message events and
            # renumber the terminal so there is no unrelated sequence gap.
            short = events[:begin] + [dict(events[-1], response=broken, sequence_number=begin)]
            for name, valid, value, data in [('ok', True, terminal, events),
                                             ('no-answer', False, broken, short)]:
                add(name+'-stream', valid, value, 'stream', data=data)
                add(name+'-lookup', valid, value, 'lookup', data=data[:2])
                add(name+'-suffix', valid, value, 'stream', begin-1, data)
                add(name+'-inside', valid, value, 'stream', begin-3, data)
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
