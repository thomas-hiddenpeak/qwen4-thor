"""Consume real Assistants Run events through the three named Python helpers."""
import importlib
import json
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit

import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_responses.stream_client import read_assistant_messages


def consume(manager, **expected):
    with manager as stream:
        events = []

        def observed():
            for event in stream:
                events.append(event.event)
                yield event

        messages = [m.model_dump(mode='json', exclude_unset=True)
                    for m in read_assistant_messages(observed(), **expected)]
        run = stream.get_final_run()
        steps = ([s.id for s in stream.get_final_run_steps()]
                 if any(kind.startswith('thread.run.step.') for kind in events) else [])
    return dict(events=events, run=run.model_dump(mode='json', exclude_unset=True),
                steps=steps, messages=messages)


def main(config):
    assert config['sdk'] == 'python-' + openai.__version__
    assert urlsplit(config['base']).hostname == '127.0.0.1'
    directory = Path(config['output'])
    directory.mkdir(mode=0o700)
    requests = []

    def observe(response):
        request = response.request
        slot = len(requests) + 1
        assert slot <= 5 and request.url.host == '127.0.0.1'
        (directory / f'{slot}.request').write_bytes(request.read())
        requests.append(dict(method=request.method, path=request.url.path,
                             query=request.url.query.decode(), status=response.status_code,
                             trace=response.headers.get('x-request-id'),
                             media=response.headers.get('content-type', '').split(';')[0],
                             lang=request.headers.get('x-stainless-lang'),
                             version=request.headers.get('x-stainless-package-version')))
        original = response.stream
        http = importlib.import_module(type(response).__module__.split('.')[0])

        class Recording(http.SyncByteStream):
            def __iter__(self):
                with (directory / f'{slot}.wire').open('xb') as out:
                    for chunk in original:
                        if out.tell() + len(chunk) > 1024 * 1024:
                            raise ValueError('Assistants response exceeds the capture budget')
                        out.write(chunk)
                        yield chunk

            def close(self):
                original.close()

        response.stream = Recording()

    def client(key):
        transport = openai.DefaultHttpxClient(
            verify=ssl.create_default_context(cafile=config['certificate']),
            trust_env=False, event_hooks={'response': [observe]})
        return openai.OpenAI(api_key=key, base_url=config['base'], http_client=transport,
                             max_retries=0, timeout=65, _strict_response_validation=True)

    with client(config['owner']) as owner, client(config['other']) as other:
        bot = owner.beta.assistants.create(**config['assistant'])
        threads = owner.beta.threads
        created = consume(threads.create_and_run_stream(
            assistant_id=bot.id, thread={'messages': [config['question']]}, **config['named']),
            assistant_id=bot.id)
        run = created['run']
        assert run['status'] == 'requires_action'
        call, = run['required_action']['submit_tool_outputs']['tool_calls']
        assert call['function']['name'] == 'get_release' and json.loads(call['function']['arguments']) == {}
        tid, rid = run['thread_id'], run['id']
        try:
            other.beta.threads.runs.retrieve(rid, thread_id=tid)
        except openai.NotFoundError as exc:
            assert exc.status_code == 404
            error = {'class': type(exc).__name__, 'code': exc.code}
        else:
            raise AssertionError('Peer read the original run')
        revision = json.loads(Path(config['publication']).read_bytes())['publication_revision']
        submission = dict(run_id=rid, thread_id=tid,
                          tool_outputs=[{'tool_call_id': call['id'], 'output': str(revision)}])
        submitted = consume(threads.runs.submit_tool_outputs_stream(**submission),
                            assistant_id=bot.id, **submission)
        continued = consume(threads.runs.stream(thread_id=tid, assistant_id=bot.id, **config['ordinary']),
                            thread_id=tid, assistant_id=bot.id)
    return dict(sdk=config['sdk'], strict=True, assistant=bot.id, revision=revision,
                streams=[created, submitted, continued], error=error, requests=requests)


if __name__ == '__main__':
    print(json.dumps(main(json.load(sys.stdin)), ensure_ascii=False))
