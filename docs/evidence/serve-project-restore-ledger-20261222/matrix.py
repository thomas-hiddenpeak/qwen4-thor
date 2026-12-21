"""Exercise real project reads and process handoffs using retained SDK payloads."""
import asyncio
from copy import deepcopy
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
ORIGIN = ROOT / "docs/evidence/serve-project-terminal-loss-20261221"
spec = importlib.util.spec_from_file_location("terminal", ORIGIN/"matrix.py")
original = importlib.util.module_from_spec(spec)
spec.loader.exec_module(original)
lookup = original.lookup
CASES = ('same', 'time', 'split', 'cached', 'failed', 'incomplete', 'malformed')
PYTHON = ('2.8.1', '2.33.0', '3.42.1', '3.55.1')
NODE = ('6.34.0', '7.47.0')


def fixture(beta, structured, fault):
    f = original.sample(beta, structured, fault if fault in original.FAULTS else 'same')
    terminal = f['events'][-2]['response']
    f['corrected'] = deepcopy(terminal)
    current = f['answer']
    if fault == 'time':
        current['completed_at'] += 1
    elif fault == 'split':
        current['usage']['input_tokens'] -= 1
        current['usage']['output_tokens'] += 1
    elif fault == 'cached':
        current['usage']['input_tokens_details']['cached_tokens'] += 1
    elif fault in ('failed', 'incomplete'):
        f['answer'] = deepcopy(terminal)
        if fault == 'failed':
            f['answer']['error']['message'] = 'other failure'
        else:
            f['answer']['incomplete_details']['reason'] = 'content_filter'
    return f


async def pair(node, asynchronous, beta, structured, fault, node_first):
    f = fixture(beta, structured, fault)
    result = []
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, original.watch(f['settings']['record']) as poll:
        op = Path(tmp)/'operation'
        f['directory'] = str(op)
        for attempt in range(3):
            f['turn'] = 'start' if not attempt else 'resume'
            if attempt:
                if attempt == 2:
                    f['answer'] = f['corrected']
                f['answer']['metadata'] = lookup._load(op/'result')['answer']['body']['metadata']
            if node_first == (not attempt):
                child = subprocess.run(['node', ORIGIN/'peer.mjs', node], input=json.dumps(f),
                                       stdout=subprocess.PIPE, text=True, check=True, timeout=20)
                step = json.loads(child.stdout)
            else:
                step = await original.python_peer(f, asynchronous)
            reads = poll()
            assert reads == ([] if attempt else [32, 16]), (reads, step)
            assert step['methods'] == (['get'] if attempt else ['call', 'answer']), step
            assert lookup._load(op/'answer-id')['id'] == f['answer']['id']
            files = [(op/name).read_bytes() for name in ('intent', 'claim', 'result', 'answer-id', 'answer-events')]
            history = {name: (op/name).read_bytes() for name in ('answer-history', 'answer-tip')
                       if (op/name).exists()}
            assert not (op/'answer-tip.next').exists()
            if not attempt:
                initial, saved = files, history
            else:
                assert files == initial
                if fault != 'malformed':
                    assert history == saved
            final = (op/'final').exists()
            if final:
                proof = lookup._load(op/'final')['answer']
                assert proof['response_id'] == f['answer']['id']
                assert proof['call_id'] == f['call']['output'][0]['call_id']
                assert proof['sha256'] == f['settings']['sha256']
            result.append(dict(step, reads=reads, final=final, history='answer-tip' in history,
                               format=lookup._load(op/'intent')['version']))
            if attempt and (final or fault in ('failed', 'incomplete', 'malformed', 'same')):
                break
    return result


async def exercise(index, node):
    groups = {}
    for beta in (False, True):
        for asynchronous in (False, True):
            node_first = bool(index % 2) != asynchronous
            structured = bool(index // 2) != beta
            mode = ('sync', 'async')[asynchronous]
            direction = 'node-' + mode if node_first else mode + '-node'
            key = '/'.join((direction, 'beta' if beta else 'ordinary', 'json' if structured else 'text'))
            groups[key] = {k: await pair(node, asynchronous, beta, structured, k, node_first) for k in CASES}
    print(json.dumps(groups))


def collect(plan, out):
    sdks = json.loads(plan.read_bytes())
    results = {}
    for i, version in enumerate(PYTHON):
        name = 'python-' + version
        node = 'node-' + NODE[i % 2]
        child = subprocess.run([sdks[name], '-IB', __file__, '--run', str(i), sdks[node]],
                               stdout=subprocess.PIPE, text=True, check=True, timeout=150)
        results[name] = json.loads(child.stdout)
        print(name, node, len(results[name]) * len(CASES), flush=True)
    out.write_bytes(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    if sys.argv[1] == '--run':
        asyncio.run(exercise(int(sys.argv[2]), sys.argv[3]))
    else:
        collect(*map(Path, sys.argv[1:]))
