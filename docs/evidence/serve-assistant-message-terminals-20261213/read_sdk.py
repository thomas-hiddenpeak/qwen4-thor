"""Replay the original Assistant HTTP bodies through an installed Python SDK."""
import gzip
import importlib
import json
from pathlib import Path
import sys

import openai

httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])


def check(row):
    expected, run = row['message'], row['run']
    callbacks = []
    requests = []

    def transport(request):
        path = request.url.path
        requests.append((request.method, path))
        if request.method == 'POST':
            assert path == '/v1/threads/runs' and json.loads(request.content)['stream']
            return httpx.Response(200, content=row['sse'].encode(),
                                  headers={'content-type': 'text/event-stream'})
        assert expected and path == f"/v1/threads/{run['thread_id']}/messages/{expected['id']}"
        return httpx.Response(200, json=expected)

    class Events(openai.AssistantEventHandler):
        def on_message_done(self, message):
            callbacks.append(message.model_dump(exclude_unset=True))

    with httpx.Client(transport=httpx.MockTransport(transport), trust_env=False) as http:
        client = openai.OpenAI(api_key='fixture', base_url='https://fixture.invalid/v1',
                               http_client=http, max_retries=0)
        with client.beta.threads.create_and_run_stream(
                assistant_id=run['assistant_id'], event_handler=Events()) as stream:
            names = []
            failed_steps = []
            for event in stream:
                names.append(event.event)
                if event.event == 'thread.run.step.failed':
                    failed_steps.append(event.data.model_dump(exclude_unset=True))
                if event.event in ('thread.run.step.created', 'thread.run.step.in_progress'):
                    assert event.data.last_error is None
            if 'step' in row:
                assert failed_steps == [row['step']]
            if expected:
                messages = stream.get_final_messages()
            else:
                try:
                    stream.get_final_messages()
                except RuntimeError as error:
                    assert str(error) == 'No messages found'
                    messages = []
                else:
                    raise AssertionError('Expected the SDK empty-message result')
            typed_run = stream.get_final_run().model_dump(exclude_unset=True)
        assert names[-1] == 'thread.run.' + run['status'] and typed_run == run
        assert callbacks == ([expected] if expected else [])
        assert [m.model_dump(exclude_unset=True) for m in messages] == callbacks
        if expected:
            stored = client.beta.threads.messages.retrieve(expected['id'], thread_id=run['thread_id'])
            assert stored.model_dump(exclude_unset=True) == expected
        assert len(requests) == (2 if expected else 1)
    result = dict(frames=len(names), done=len(callbacks),
                  snapshot=messages[0].status if messages else None)
    if 'step' in row:
        result['step_code'] = failed_steps[0]['last_error']['code']
    return result


if __name__ == '__main__':
    cases = json.loads(gzip.decompress(Path(sys.argv[1]).read_bytes()))
    print(json.dumps(dict(version=openai.__version__, cases={k: check(v) for k, v in cases.items()})))
