"""Replay captured Responses through the isolated package and SDK transports."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import gzip
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent / 'serve-structured-agent-answer-20261215'


def unpack(name):
    return json.loads(gzip.decompress((HERE / (name + '.json.gz')).read_bytes()))


def events(wire):
    return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]


def cases():
    fixtures = unpack('fixtures')
    files = unpack('http')
    tasks = {}

    def add(name, body, batch, saved, after=-1):
        payload = ''.join('event: ' + e['type'] + '\r\ndata: ' +
                          json.dumps(e, ensure_ascii=False) + '\r\n\r\n' for e in batch)
        tasks[name] = dict(id=saved['id'], request=dict(body, model=body.get('model', saved['model']), stream=True),
                           stream=payload, saved=json.dumps(saved), after=after)

    for name, record in fixtures.items():
        add(name, record['request'], record['events'], record['response'])
    for case in ('include', 'top', 'ordinary'):
        request = json.loads(files[case + '-request.json'])
        saved = json.loads(files[case + '-visible.wire'])
        batch = events(files[case + ('-stream.wire' if case == 'top' else '-create.wire')])
        pos = next(i for i, e in enumerate(batch)
                   if e['type'] == 'response.output_text.delta' and e['output_index'] == 3)
        add(case, request, batch, saved)
        add(case + '-resume', request, batch[pos:], saved, pos - 1)
        add(case + '-lookup', request, batch[:pos + 1], saved)
        if case == 'ordinary':
            continue
        for action in ('delta', 'done'):
            broken = deepcopy(batch)
            event = next(e for e in broken if e['type'] == 'response.output_text.' + action
                         and e['output_index'] == 3)
            if action == 'delta':
                event['logprobs'] = []
            else:
                event['logprobs'][0]['logprob'] = saved['output'][-1]['content'][0]['logprobs'][0]['logprob']
            add('bad-' + case + '-' + action, request, broken, saved)
        missing = deepcopy(saved)
        missing['output'][3]['content'][0]['logprobs'] = []
        add('bad-' + case + '-lookup', request, batch[:pos + 1], missing)
    return tasks


def run(work, plan, readers, fixtures_only=False):
    todo = cases()
    if fixtures_only:
        todo = {k: v for k, v in todo.items() if k.startswith(('before-', 'targeted-'))}
    data = json.dumps(todo).encode()

    def one(entry):
        name, sdk = entry
        cmd = ([sdk, '-IBWignore', HARNESS / 'python.py', readers / 'stream_client.py']
               if name.startswith('python-') else
               [plan['node'], HARNESS / 'node.mjs', sdk, readers / 'stream_client.mjs'])
        record = json.loads(subprocess.check_output(cmd, input=data, timeout=60))
        assert name.endswith('-' + record['version'])
        return name, record['cases']

    with ThreadPoolExecutor(3) as pool:
        result = dict(pool.map(one, sorted(plan['sdks'].items())))
    if fixtures_only:
        previous = unpack('initial-sdk')
        for name, rows in result.items():
            assert set(rows) == set(todo)
            previous[name].update(rows)
        result = previous
    (work / 'sdk.json.gz').write_bytes(gzip.compress(json.dumps(result).encode(), mtime=0))
    for name, rows in result.items():
        print(name, sum(r[0] == 'completed' for row in rows.values() for r in row.values()),
              'unexpected', [k for k, v in rows.items()
                             if any((r[0] == 'rejected') != k.startswith(('bad-', 'before-'))
                                    for r in v.values())])


if __name__ == '__main__':
    run(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_bytes()), Path(sys.argv[3]).resolve(),
        fixtures_only=sys.argv[4:] == ['--fixtures-only'])
