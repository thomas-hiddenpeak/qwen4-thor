"""Replay both selectors over real SDK transports with in-memory responders."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]/'tools/serve_responses'
ORIGINAL = HERE.parent/'serve-input-count-wire-20261220'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
BETA = 'responses_multi_agent=v1'


def cases(previous):
    original = runpy.run_path(str(ORIGINAL/'cases.py'))['cases']()
    for row in original:
        if row['control'] or previous and not row['name'].endswith('/original'):
            continue
        if not previous:
            yield dict(row, agent=False)
        # Preserve an agent-attributed history on input. The fixture response
        # exercises readers and transports only, not a new model prediction.
        message = dict(type='message', role='assistant', status='completed', id='msg_history',
                       agent=dict(agent_name='root/worker'),
                       content=[dict(type='output_text', text='794', annotations=[], logprobs=[])])
        body = dict(row['request'], input=[message])
        yield dict(row, request=body, agent=True, name='agent/'+row['name'])


def collect(paths, source=SOURCE, previous=False):
    phase = 'before' if previous else 'current'
    payload = json.dumps(list(cases(previous))).encode()

    def run(tag):
        cmd = ([paths[tag], '-IB', HERE/'probe.py', source, phase] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', source, paths[tag], phase])
        return json.loads(subprocess.check_output(cmd, input=payload, timeout=90))

    with ThreadPoolExecutor(3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def check(data, previous=False):
    assert set(data) == set(TAGS)
    count = 0
    for label in TAGS:
        modes = ('node',) if label.startswith('node-') else ('sync', 'async_')
        auth = ('key',) if label == 'python-2.8.1' else ('key', 'workload')
        record = data[label]
        assert set(record) == {'version', *modes} and record['version'] == label.split('-')[1]
        for mode in modes:
            expected = {}
            for row in cases(previous):
                if previous and mode == 'node' and row['path'] == 'compact':
                    continue
                path = '/gateway/v1/responses/'+row['path']
                query = [['beta', 'true']] if row['beta'] else []
                beta = BETA if row['agent'] and not previous else None
                trace = [['POST', path, query, '0', beta]]
                want = row['want']
                if previous and mode != 'node':
                    trace, want = [], 'missing-option'
                for identity in auth:
                    name = identity+'/'+row['name']
                    expected[name] = dict(trace=trace, outcome=want)
                    assert type(record[mode][name]['outcome']) is type(want)
            assert record[mode] == expected, (label, mode, next(
                (k for k in expected if record[mode].get(k) != expected[k]), 'extra'))
            count += len(expected)
    assert count == (64 if previous else 2520)
    return count


def save(stage, data):
    check(data, previous=stage == 'before')
    (HERE/(stage+'.json.gz')).write_bytes(gzip.compress(json.dumps(
        data, sort_keys=True, separators=(',', ':')).encode(), mtime=0))
