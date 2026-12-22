"""Thor storage and real SDKs. Intercept network calls before they leave the process."""
import asyncio
from contextlib import AsyncExitStack
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
source = runpy.run_path('docs/evidence/serve-project-scope-20261222/matrix.py')
captured = source['captured']
lookup = source['lookup']
PY, NODE = source['VERSIONS'], source['NODES']
STATES = ('final', 'identity', 'damaged', 'tip', 'poll', 'repair', 'key', 'call-id')


async def examine(actor, node, settings, op, wrong, omit):
    if actor == 'node':
        options = dict(settings=settings, directory=str(op), wrong=wrong, omit=omit)
        return json.loads(subprocess.check_output(
            ['node', HERE / 'peer.mjs', node], input=json.dumps(options).encode(), timeout=20))
    import openai
    if openai.__version__.startswith('2.'):
        import httpx as http
    else:
        import httpx2 as http
    sent = []

    def trapped(request):
        sent.append(request.method)
        raise RuntimeError('offline transport')

    sync = actor == 'sync'
    async with AsyncExitStack() as stack:
        transport = dict(transport=http.MockTransport(trapped), trust_env=False)
        client = (stack.enter_context(http.Client(**transport)) if sync else
                  await stack.enter_async_context(http.AsyncClient(**transport)))
        api = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            api_key='other' if wrong else 'sample-credential',
            base_url='https://q4t.invalid/v1', http_client=client)
        app = lookup.ResponsesReleaseLookup(op, api, **settings)
        options = {} if omit else dict(capabilities=None)
        try:
            proof = app.resume(**options) if sync else await app.resume_async(**options)
            result = proof['publication_revision']
        except Exception as exc:
            result = 'attempt' if sent else lookup.release_lookup_error_code(exc)
            if result is None:
                if not omit or not isinstance(exc, TypeError) or 'capabilities' not in str(exc):
                    raise
                result = 'required'
        return dict(sent=sent, result=result, version=openai.__version__)


def snapshot(op):
    def stat(path):
        s = path.stat()
        return s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    return stat(op), {p.name: (stat(p), p.read_bytes()) for p in op.iterdir()}


def setup(op, saved, state, call_id):
    for p in op.iterdir():
        p.unlink()
    for name, data in saved.items():
        if state in ('key', 'call-id') and name != 'intent':
            continue
        if state in ('poll', 'repair') and name == 'final':
            continue
        if state == 'repair' and name == 'answer-id':
            continue
        if state == 'damaged' and name == 'final':
            data = data[:-1]
        if state == 'tip' and name == 'answer-tip':
            name += '.next'
        lookup.store.write_new(op / name, data)
    if state == 'call-id':
        intent = lookup._load(op / 'intent')
        lookup._save(op / 'call-id', dict(operation=lookup.store.digest(intent['call']), id=call_id))


async def run(i, node):
    import openai
    assert openai.__version__ == PY[i]
    group = {}
    for beta in (False, True):
        f = captured['sample'](beta, beta, 'same')
        assert f['events'].pop()['type'] == 'error'
        with tempfile.TemporaryDirectory(dir=ROOT / '.q4t-work') as tmp, \
                captured['watch'](f['settings']['record']) as poll:
            op = Path(tmp) / 'operation'
            f.update(directory=str(op), first={}, fault=None, turn='start')
            initial = await source['python'](f, 'sync')
            assert poll() == [32, 16]
            saved = {p.name: p.read_bytes() for p in op.iterdir()}
            cases = {}
            for actor in (['sync', 'async', 'node'] if i < 2 else ['sync', 'async']):
                for state in STATES:
                    for omit in (False, True):
                        setup(op, saved, state, f['call']['id'])
                        before = snapshot(op)
                        item = await examine(actor, node, f['settings'], op, state == 'identity', omit)
                        assert poll() == []
                        key = '/'.join([actor, state, 'omit' if omit else 'null'])
                        cases[key] = dict(item, changed=before != snapshot(op))
            # Resume the incomplete stream explicitly. Recover the missing pin by GET.
            setup(op, saved, 'repair', f['call']['id'])
            f.update(turn='resume')
            f['answer']['metadata'] = f['first']['answer']['metadata']
            other = await source['python'](f, 'async')
            assert poll() == [] and (op / 'answer-id').is_file() and (op / 'final').is_file()
            assert await examine('sync', node, f['settings'], op, False, False) == dict(
                version=PY[i], sent=[], result=initial['result'])
            assert poll() == []
            group['beta' if beta else 'ordinary'] = dict(initial=initial, cases=cases, restored=other)
    print(json.dumps(group))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    if sys.argv[1] == '--child':
        asyncio.run(run(int(sys.argv[2]), sys.argv[3]))
    else:
        sdk = json.loads(Path(sys.argv[1]).read_bytes())
        results = {}
        for i, ver in enumerate(PY):
            key = 'python-' + ver
            data = subprocess.check_output(
                [sdk[key], '-IB', __file__, '--child', str(i), sdk['node-' + NODE[i % 2]]], timeout=150)
            results[key] = json.loads(data)
            print(key, sum(len(v['cases']) for v in results[key].values()), flush=True)
        with Path(sys.argv[2]).open('xb') as out:
            out.write(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
