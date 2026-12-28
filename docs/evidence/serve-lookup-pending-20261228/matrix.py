"""Real SDKs on the Thor host, no network. Reopen one private directory in both runtimes."""
import asyncio
from contextlib import AsyncExitStack
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-project-terminal-loss-20261221/matrix.py'
helpers = runpy.run_path(str(BASE))
RecordedResponses, lookup, watch = (helpers[k] for k in ('RecordedResponses', 'lookup', 'watch'))
RECORD = Path('docs/evidence/native-device-20261228/issued.json')


def inputs(beta, structured):
    record = RecordedResponses()
    if structured:
        record.structured('{"publication_revision":798}')
    else:
        record.answer['output'][0]['content'][0]['text'] = '798'
    record.options.update(record=str(RECORD), sha256=sha256(RECORD.read_bytes()).hexdigest(),
                          beta=beta, structured=structured)
    return record


async def exercise(node, beta, structured, sync, directory):
    import openai
    if openai.__version__.startswith('2.'):
        import httpx as http
    else:
        import httpx2 as http
    rec = inputs(beta, structured)
    sends = []
    sent = {}

    def handle(request):
        assert request.url.host == 'q4t.invalid' and request.headers['x-stainless-retry-count'] == '0'
        assert request.url.query == (b'beta=true' if beta else b'')
        if request.method == 'POST':
            assert request.url.path == '/v1/responses'
            body = json.loads(request.content)
            meta = body['metadata']
            assert request.headers['Idempotency-Key'] == meta['job'] + '-call'
            rec.call['metadata'] = meta
            rec.answer['metadata'] = dict(meta, turn='answer')
            if not sent:
                assert 'q4t_replay_only' not in body
                sent.update(body)
                sends.append('lost-create')
                raise http.ReadError('lost', request=request)
            assert body == dict(sent, q4t_replay_only=True)
            sends.append('key-lookup')
            return http.Response(200, json=rec.progress(rec.call, 'queued'))
        assert request.method == 'GET'
        if request.url.path == '/v1/responses/' + rec.call['id']:
            sends.append('call-get')
            return http.Response(200, json=rec.progress(rec.call, 'in_progress'))
        assert request.url.path == '/v1/responses/' + rec.answer['id']
        sends.append('answer-get')
        return http.Response(200, json=rec.answer)

    async with AsyncExitStack() as stack:
        opts = dict(transport=http.MockTransport(handle), trust_env=False)
        transport = (stack.enter_context(http.Client(**opts)) if sync else
                     await stack.enter_async_context(http.AsyncClient(**opts)))
        api = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            api_key='sample-credential', base_url='https://q4t.invalid/v1', http_client=transport)

        async def invoke(start=False, offline=False):
            app = lookup.ResponsesReleaseLookup(directory, api, **rec.options)
            method = ('start' if start else 'resume') + ('' if sync else '_async')
            result = getattr(app, method)(capabilities=None if offline else rec.caps)
            return result if sync else await result

        with watch(RECORD) as reads:
            try:
                await invoke(start=True)
            except openai.APIConnectionError:
                pass
            else:
                raise AssertionError('creation should be ambiguous')
            for expected in ['queued', 'in_progress']:
                try:
                    await invoke()
                except lookup.responses.ResponsePending as error:
                    assert error.status == expected and error.response_id == rec.call['id']
                else:
                    raise AssertionError('progress expected')
            assert reads() == []
            # Omit the timestamp in the two retained progress frames. A GET
            # will be the first observation of this field on the answer.
            frames = [deepcopy(e) for e in rec.events()[:2]]
            for event in frames:
                del event['response']['created_at']
            payload = dict(frames=frames, call=rec.call, answer=rec.answer, settings=rec.options,
                           caps=rec.caps, directory=str(directory))
            peer = json.loads(subprocess.check_output(
                ['node', HERE/'peer.mjs', node], input=json.dumps(payload).encode(), timeout=30))
            opened = reads()
            assert opened == [32, 16], opened
            rec.answer['created_at'] += 1
            try:
                await invoke()
            except lookup.responses.ResponseStreamProtocolError as error:
                assert 'identity' in str(error)
            else:
                raise AssertionError('changed answer delivered')
            assert not (directory/'final').exists()
            rec.answer['created_at'] -= 1
            proof = await invoke()
            assert await invoke(offline=True) == proof
            assert reads() == []
        assert all(b'sample-credential' not in f.read_bytes() for f in directory.iterdir())
        return dict(version=openai.__version__, sync=sync, beta=beta, structured=structured,
                    sends=sends, peer=peer, opened=opened, proof=proof['publication_revision'],
                    source=proof['sha256'], answer_conflict_stopped=True, offline=True)


async def run(node, short):
    rows = []
    for sync in (True, False):
        for beta in (False, True):
            for structured in (True, False):
                with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
                    rows.append(await exercise(node, beta, structured, sync, Path(tmp)/'task'))
                if short:
                    return rows
    return rows


if __name__ == '__main__':
    assert __debug__
    print(json.dumps(asyncio.run(run(sys.argv[1], '--short' in sys.argv))))
