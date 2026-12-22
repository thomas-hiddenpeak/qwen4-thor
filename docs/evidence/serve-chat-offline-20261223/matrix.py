"""Use actual private Chat task directories. No GPU model or external endpoint."""
import asyncio
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
offline = runpy.run_path('docs/evidence/serve-project-offline-20261222/matrix.py')
from tools.examples.test_response_project_receipt import RecordedChat, lookup

PY, NODE = offline['PY'], offline['NODE']
STATES = ('final', 'identity', 'damaged', 'tip', 'unfinished', 'tool', 'initial')


async def examine(actor, node, options, op, wrong, omit):
    if actor == 'node':
        arg = dict(settings=options, directory=str(op), wrong=wrong, omit=omit)
        return json.loads(subprocess.check_output(
            ['node', HERE / 'peer.mjs', node], input=json.dumps(arg).encode(), timeout=20))
    import openai
    if openai.__version__.startswith('2.'):
        import httpx as http
    else:
        import httpx2 as http
    sent = []

    def trapped(request):
        sent.append(request.method)
        raise RuntimeError('offline transport')

    class NoNetwork:
        def open(self, req, timeout):
            sent.append(req.get_method())
            raise RuntimeError('offline transport')

    key = 'other' if wrong else 'fixture'
    async with http.AsyncClient(transport=http.MockTransport(trapped), trust_env=False) as client:
        if actor == 'async':
            api = openai.AsyncOpenAI(api_key=key, base_url='https://q4t.invalid/v1', http_client=client)
        else:
            api = lookup.chat_client.ChatClient('https://q4t.invalid/v1', api_key=key)
            api.opener = NoNetwork()
        job = lookup.ChatReleaseLookup(op, api, **options)
        opts = {} if omit else {'capabilities': None}
        try:
            proof = await job.resume_async(**opts) if actor == 'async' else job.resume(**opts)
            result = proof['publication_revision']
        except Exception as exc:
            result = 'attempt' if sent else lookup.release_lookup_error_code(exc)
            if result is None:
                if isinstance(exc, TypeError) and omit and 'capabilities' in str(exc):
                    result = 'required'
                elif isinstance(exc, ValueError):
                    result = 'configuration'
                else:
                    raise
        return dict(result=result, sent=sent, version=openai.__version__ if actor == 'async' else 'stdlib')


def install(op, saved, state):
    for path in op.iterdir():
        path.unlink()
    for name, data in saved.items():
        if state == 'initial' and name not in ('intent', 'received'):
            continue
        if state == 'legacy' and name not in ('intent', 'claim', 'result'):
            continue
        if state == 'unfinished' and name == 'final':
            continue
        if state in ('tip', 'unfinished') and name == 'answer-tip':
            name += '.next'
        if state == 'damaged' and name == 'final':
            data = data[:-1]
        if state == 'tool' and name == 'received':
            data = data[:32]
        lookup.store.write_new(op / name, data)


async def check(actor, node, structured, legacy):
    rec = RecordedChat()
    if structured:
        rec.structured()
    options = dict(rec.options, structured=structured)
    rows = {}
    with tempfile.TemporaryDirectory(dir=ROOT / '.q4t-work') as tmp, \
            offline['captured']['watch'](rec.options['record']) as poll:
        op = Path(tmp) / 'operation'
        app = lookup.ChatReleaseLookup(op, rec.api, **options)
        if legacy:
            version = 'chat-release-v1'
            op.mkdir(mode=0o700)
            lookup._save(op / 'intent', dict(version=version, scope=app._scope(version=version),
                         **app.source, call=dict(body=app._first(), key='c' * 32 + '-call'),
                         answer_key='c' * 32 + '-answer'))
            proof = app.resume(capabilities=rec.caps)
        else:
            proof = app.start(capabilities=rec.caps)
        assert proof['publication_revision'] == 792 and poll() == [32, 16]
        assert [r[0] for r in rec.calls] == ['tool-lookup' if legacy else 'tool-first', 'answer-first']
        saved = {p.name: p.read_bytes() for p in op.iterdir()}
        for state in (('legacy',) if legacy else STATES):
            for omit in (False, True):
                install(op, saved, state)
                before = offline['snapshot'](op)
                row = await examine(actor, node, options, op, state == 'identity', omit)
                assert poll() == []
                rows[state + ('/omit' if omit else '/null')] = dict(row, changed=before != offline['snapshot'](op))
        install(op, saved, 'legacy' if legacy else 'unfinished')
        assert app.resume(capabilities=rec.caps) == proof and poll() == []
        assert rec.calls[2:] == [('answer-lookup', rec.calls[1][1])]
        result = await examine(actor, node, options, op, False, False)
        assert result['result'] == 792 and result['sent'] == [] and poll() == []
        return dict(cases=rows, reads=1, recovered=result, requests=[r[0] for r in rec.calls])


async def run(i, node):
    import openai
    assert openai.__version__ == PY[i]
    actors = (['sync'] if not i else []) + ['async'] + (['node'] if i < 2 else [])
    data = {}
    for actor in actors:
        for form in ('plain', 'json', 'legacy'):
            data[actor + '/' + form] = await check(actor, node, form == 'json', form == 'legacy')
    print(json.dumps(data))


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
