"""Replay real answers, canceled streams and pre-send counterexamples without a socket."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import chat_client as chat


def cases():
    with tarfile.open(HERE.parent / 'serve-mps-client-lifetime-20261214/runs.tar.gz') as tar:
        wires = {f: tar.extractfile('attempt/' + f).read().decode()
                 for f in ['held.wire', 'final.wire', 'python.sse', 'node.sse']}
    for mode, name in [('json', 'held.wire'), ('stream', 'final.wire')]:
        raw = wires[name]
        first = raw if mode == 'json' else next(v[6:] for v in raw.splitlines() if v.startswith('data: '))
        automatic = json.loads(first)['id']
        assert automatic.startswith('chatcmpl-auto-')
        identifier = 'a_B-' + '9'*124
        # Only the absent pair uses the exact auto-ID wire. With credentials
        # use an explicit ID throughout the recorded SSE or JSON fixture.
        explicit = raw.replace(automatic, identifier)
        valid = dict(request_id=identifier, cancel_token='3'*64)
        cases = [('absent', {}), ('pair', valid),
                 ('id_only', dict(request_id=identifier)), ('token_only', dict(cancel_token='3'*64)),
                 ('both_null', dict(request_id=None, cancel_token=None))]
        cases += [('token_'+str(i), dict(valid, cancel_token=v))
                  for i, v in enumerate([None, True, 0, [], {}, 'A'*64, '0'*63, '0'*65, 'z'*64, '3'*64+'\n'])]
        cases += [('id_'+str(i), dict(valid, request_id=v))
                  for i, v in enumerate([None, 0, False, [], {}, '', 'a'*129, 'a b', 'bad/', '非', 'id\n',
                                         'chatcmpl-auto-x', 'cmpl-auto-x'])]
        for label, options in cases:
            yield mode+'_'+label, dict(options, stream=(mode=='stream')), name, raw if label == 'absent' else explicit, (
                '42' if label in ('absent', 'pair') else 'invalid')
    for name in ('python.sse', 'node.sse'):
        raw = wires[name]
        identifier = json.loads(next(v[6:] for v in raw.splitlines() if v.startswith('data: ')))['id']
        yield name, dict(stream=True, request_id=identifier, cancel_token='7'*64), name, raw, 'explicit_cancel'


def fixtures():
    for label, patch, name, raw, expected in cases():
        body = dict(model='qwen3.8-flash-next', messages=[dict(role='user', content='query')])
        body.update(patch)
        mime = 'application/json' if name == 'held.wire' else 'text/event-stream'
        yield dict(label=label, body=body, mime=mime, raw=raw, expected=expected)


def replay(case):
    api = chat.ChatClient('http://127.0.0.1:1/v1')
    requests = []

    def capture(request, **kwargs):
        requests.append(json.loads(request.data))
        response = BytesIO(case['raw'].encode())
        response.headers, response.status = Message(), 200
        response.headers['Content-Type'] = case['mime']
        return response

    api.opener.open = capture
    try:
        answer = api.complete(case['body'])
        assert answer.finish_reason == 'stop'
        outcome = answer.message['content'].strip()
    except chat.RemoteError as exc:
        assert exc.status == 200 and exc.automatic_retry_safe is False
        outcome = exc.code
    except chat.ProtocolError:
        outcome = 'invalid'
    assert not requests or requests == [case['body']]
    return [outcome, len(requests)]


rows = list(fixtures())
if '--fixtures' in sys.argv:
    print(json.dumps(rows))
else:
    print(json.dumps({row['label']: replay(row) for row in rows}, indent=2))
