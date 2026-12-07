"""Replay the retained Chat responses through an installed official Python SDK.

Run with --emit to send the same inputs to replay.mjs via standard input.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROOF = json.loads((HERE / 'result.json').read_bytes())


def read_cases():
    for item in PROOF['sdk']['inputs']:
        path = HERE.parent / item['source']
        if item['member']:
            with tarfile.open(path, 'r:gz') as archive:
                raw = archive.extractfile(item['member']).read()
        else:
            raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == item['sha256']
        wire = raw.decode()
        streaming = wire.startswith('data: ')
        if streaming:
            lines = [line[6:] for line in wire.splitlines() if line.startswith('data: ')]
            assert lines[-1] == '[DONE]'
            frames = [json.loads(line) for line in lines[:-1]]
        else:
            frames = [json.loads(wire)]
        assert len(frames) == item['frames']
        retrieve = item['case'].startswith('stored-')
        route = '/v1/chat/completions' + ('/' + frames[0]['id'] if retrieve else '')
        yield dict(name=item['case'], wire=wire, frames=frames, stream=streaming,
                   retrieve=retrieve, method='GET' if retrieve else 'POST', path=route)


def read_sdk(case, *, strict, byte_stream=False, wire=None):
    import openai
    if openai.__version__.startswith('3.'):
        import httpx2 as transport
    else:
        import httpx as transport
    calls = []
    def respond(request):
        assert request.url.host == 'q4t.invalid' and request.url.path == case['path']
        calls.append(request.method)
        raw = case['wire'].encode() if wire is None else wire
        return transport.Response(200, content=raw, headers={'content-type':
            'text/event-stream' if case['stream'] else 'application/json'})

    with openai.OpenAI(api_key='replay', base_url='http://q4t.invalid/v1',
            max_retries=0, _strict_response_validation=strict,
            http_client=transport.Client(transport=transport.MockTransport(respond))) as client:
        api = client.chat.completions
        body = dict(model='q4t', messages=[dict(role='user', content='read')], stream=case['stream'])
        try:
            if byte_stream:
                from tools.examples.chat_client import read_sse_chunks
                with api.with_streaming_response.create(**body, stream_options={'include_usage':True}) as response:
                    return read_sse_chunks(response.iter_bytes(chunk_size=7))
            if case['retrieve']:
                values = [api.retrieve(case['frames'][0]['id'])]
            elif case['stream']:
                with api.create(**body) as events:
                    values = list(events)
            else:
                values = [api.create(**body)]
            assert [v.model_dump(exclude_unset=True, by_alias=True) for v in values] == case['frames']
            return len(values)
        finally:
            assert calls == [case['method']]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--emit', action='store_true')
    parser.add_argument('--installed-engine', type=Path,
                        help='import both Chat client modules from this verified engine package')
    args = parser.parse_args()
    cases = list(read_cases())
    if args.emit:
        print(json.dumps(cases))
        return
    import openai
    engine = args.installed_engine.resolve() if args.installed_engine else None
    clients = engine / 'clients' if engine else ROOT
    sys.path.insert(0, str(clients))
    from tools.examples import chat_client
    if engine:
        pins = json.loads((engine / 'manifest.json').read_bytes())['chat_sdk_readers']
        for module in (chat_client, chat_client.deadline_http):
            relative = module.__name__.replace('.', '/') + '.py'
            path = clients / relative
            assert Path(module.__file__).resolve() == path
            assert hashlib.sha256(path.read_bytes()).hexdigest() == pins[relative]
    ProtocolError = chat_client.ProtocolError
    sdk = 'python-' + openai.__version__
    for case in cases:
        assert read_sdk(case, strict=False) == len(case['frames'])
        try:
            validated = read_sdk(case, strict=True)
        except openai.APIResponseValidationError as exc:
            validated = type(exc).__name__
        assert validated == PROOF['strict_python_models'][sdk][case['name']]
        if case['name'] not in ('mixed-tool-sse', 'parallel-function-sse'):
            continue
        original = case['wire'].encode()
        wires = {'valid':original}
        if case['name'] == 'mixed-tool-sse':
            wires.update({'missing-terminal':original[:original.index(b'data: [DONE]')],
                          'wrong-call-kind':original.replace(b'"type":"custom"', b'"type":"function"', 1)})
        for kind, wire in wires.items():
            expected = PROOF['strict_python_byte_reader'][sdk][case['name']+'/'+kind]
            try:
                response = read_sdk(case, strict=True, byte_stream=True, wire=wire)
            except ProtocolError as exc:
                assert expected == {'outcome':'rejected','reason':str(exc)}
            else:
                calls = response.message['tool_calls']
                digest = hashlib.sha256(json.dumps(calls,sort_keys=True).encode()).hexdigest()
                assert response.finish_reason == 'tool_calls' and response.usage == case['frames'][-1]['usage']
                assert expected == {'outcome':'accepted','calls':len(calls),'assembled_calls_sha256':digest}
    print(sdk, sum(len(c['frames']) for c in cases), 'objects matched; strict reader checks passed')


if __name__ == '__main__':
    main()
