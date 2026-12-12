"""Replay the four captured HTTPS exchanges through the pinned official client."""
import gzip
import importlib
import json
from pathlib import Path
import sys
import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_responses.stream_client import ResponseStreamCursor, read_response_terminal

transport = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
wire = json.loads(gzip.decompress(Path(sys.argv[1]).read_bytes()))
expected = json.loads(wire['original'])
rid = expected['id']
live = [json.loads(line[6:]) for line in wire['live'].splitlines() if line.startswith('data: ')]
cursor = next(ev['sequence_number'] - 1 for ev in live if ev['type'].endswith('.interpreting'))


def send(request):
    path = '/v1/responses/' + rid
    if request.method == 'POST' and request.url.path == path + '/cancel':
        name = 'cancel'
    elif request.method == 'GET' and request.url.path == path:
        if request.url.params.get('stream') == 'true':
            assert request.url.params.get('starting_after') == str(cursor)
            name = 'replay'
        else:
            name = 'running' if request.url.params.get('include[]') else 'original'
    else:
        raise AssertionError((request.method, request.url.path))
    mime = 'text/event-stream' if name == 'replay' else 'application/json'
    return transport.Response(200, headers={'Content-Type': mime}, content=wire[name].encode())


def child(response, status):
    item, = (i for i in response.output if i.type == 'code_interpreter_call')
    assert item.status == status and item.outputs is None
    return item.id


with openai.OpenAI(api_key='fixture', base_url='https://fixture.invalid/v1', max_retries=0,
        http_client=transport.Client(transport=transport.MockTransport(send), trust_env=False)) as sdk:
    running = sdk.responses.retrieve(rid, include=['code_interpreter_call.outputs'])
    assert running.status == 'in_progress'
    item = child(running, 'interpreting')
    cancelled = sdk.responses.cancel(rid)
    assert cancelled.status == 'cancelled' and child(cancelled, 'incomplete') == item
    tail = list(sdk.responses.retrieve(rid, stream=True, starting_after=cursor))
    assert [(e.sequence_number, e.type) for e in tail] == [(e['sequence_number'], e['type']) for e in live[cursor + 1:]]
    position = ResponseStreamCursor(rid, cursor)
    terminal = read_response_terminal(tail, cursor=position, retrieve_stored=sdk.responses.retrieve)
    assert terminal.status == 'cancelled' and terminal.id == rid and child(terminal, 'incomplete') == item
    assert position.sequence_number == live[-1]['sequence_number']
print(json.dumps(dict(version=openai.__version__, response=rid, child=item, cursor=cursor, replay_frames=len(tail))))
