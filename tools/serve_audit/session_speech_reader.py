"""Use the installed SDK to consume an Agent turn and transcribe its companion Speech stream."""
import hashlib
import importlib
import json
from pathlib import Path
import ssl
import sys
from typing import Any
from urllib.parse import urlsplit

import openai


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_audio.client import read_audio
from tools.serve_responses.write_client import single_write_client


def main(cfg):
    assert cfg['sdk'] == 'python-' + openai.__version__
    base = urlsplit(cfg['base'])
    assert (base.scheme, base.hostname, base.path) == ('https', '127.0.0.1', '/v1')
    directory = Path(cfg['output'])
    directory.mkdir(mode=0o700)
    requests = []
    only_agent = cfg.get('agent_only', False)
    limit = 1 if only_agent else 4 + cfg['control']
    beta = {'OpenAI-Beta': 'agents=v1'}

    def client(key, role):
        def prepare(request):
            assert request.url.host == base.hostname and request.url.port == base.port
            assert request.headers['authorization'] == 'Bearer ' + key
            slot = len(requests) + 1
            assert slot <= limit
            body = request.read()
            assert len(body) < 2 << 20
            (directory / f'{slot}.request').write_bytes(body)
            requests.append(dict(method=request.method, path=request.url.path, query=request.url.query.decode(),
                                 request_media=request.headers.get('content-type'), role=role,
                                 beta=request.headers.get('openai-beta'), accept=request.headers.get('accept'),
                                 lang=request.headers.get('x-stainless-lang'),
                                 version=request.headers.get('x-stainless-package-version')))

        def observe(response):
            slot = len(requests)
            requests[-1].update(status=response.status_code, trace=response.headers.get('x-request-id'),
                                media=response.headers.get('content-type', '').split(';')[0])
            original = response.stream
            http = importlib.import_module(type(response).__module__.split('.')[0])

            class Capture(http.SyncByteStream):
                def __iter__(self):
                    with (directory / f'{slot}.wire').open('xb') as file:
                        for chunk in original:
                            if file.tell() + len(chunk) > 2 << 20:
                                raise ValueError('response exceeds the SDK capture budget')
                            file.write(chunk)
                            yield chunk

                def close(self):
                    original.close()

            response.stream = Capture()

        http = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=cfg['certificate']),
                                         trust_env=False, follow_redirects=False,
                                         event_hooks={'request': [prepare], 'response': [observe]})
        return openai.OpenAI(api_key=key, base_url=cfg['base'], http_client=http, max_retries=0,
                             timeout=100, _strict_response_validation=True)

    with client(cfg['owner'], 'owner') as owner, client(cfg['peer'], 'peer') as peer:
        named = hasattr(owner.beta, 'agents')
        if named:
            stream = owner.beta.agents.sessions.create(**cfg['session']).with_result_collection()
        else:
            stream = owner.post('/agents/sessions', body=cfg['session'], cast_to=dict[str, Any],
                                options={'headers': beta}, stream=True, stream_cls=openai.Stream[dict[str, Any]])
        with stream:
            events = [e if isinstance(e, dict) else e.model_dump(mode='json', by_alias=True, exclude_unset=True)
                      for e in stream]
            assert len(events) <= 256 and events[-1]['type'] == 'agent.session.idle'
            final = None
            if named:
                result = stream.get_final_result()
                final = dict(session=result.session_id, turn=result.turn.id, text=result.output_text)
        if only_agent:
            return dict(sdk=cfg['sdk'], named=named, strict=True, events=events, final=final, requests=requests)
        session = events[-1]['session']['id']
        try:
            if named:
                peer.beta.agents.sessions.retrieve(session)
            else:
                peer.get('/agents/sessions/' + session, cast_to=dict[str, Any], options={'headers': beta})
        except openai.NotFoundError as exc:
            assert exc.status_code == 404
            error = dict(kind=type(exc).__name__, code=exc.code)
        else:
            raise AssertionError('Peer read the original Agent session')
        speech = single_write_client(owner).audio.speech
        with speech.with_streaming_response.create(**cfg['speech']) as response:
            wire = response.read()
            wav = read_audio(response, 'speech', cfg['speech'])['audio']
        request = dict(cfg['asr'], file=('speech.wav', wav, 'audio/wav'))
        raw = single_write_client(owner).audio.transcriptions.with_raw_response.create(**request)
        checked = read_audio(raw, 'transcriptions', request)
        transcript = raw.parse()
        assert transcript.text == checked['text']
        answer = None
        if cfg['control']:
            answer = owner.chat.completions.create(**cfg['chat']).choices[0].message.content
    return dict(sdk=cfg['sdk'], named=named, strict=True, events=events, final=final, error=error,
                speech_sha256=hashlib.sha256(wire).hexdigest(), wav_sha256=hashlib.sha256(wav).hexdigest(),
                transcript=transcript.text, control=answer, requests=requests)


if __name__ == '__main__':
    print(json.dumps(main(json.load(sys.stdin)), ensure_ascii=False))
