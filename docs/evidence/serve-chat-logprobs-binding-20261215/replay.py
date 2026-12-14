"""Bind real Chat JSON and SSE to the original logprob options without transport."""
from copy import deepcopy
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import chat_client as chat


def fixtures():
    folder = HERE.parent / 'serve-sampling-20261108/business-01'
    for label in ('sampled-json', 'sampled-sse', 'strict', 'tool', 'tool-final',
                  'bias', 'default', 'greedy-after-cancel'):
        request = json.loads((folder / (label+'.request.json')).read_bytes())
        raw = (folder / (label+'.wire')).read_bytes().decode()
        stream = request.get('stream')
        mime = 'text/event-stream' if stream else 'application/json'

        def case(suffix, wire=raw, body=request):
            return dict(label=label + suffix, body=body, mime=mime, raw=wire,
                        expected='ok' if not suffix else 'invalid')

        yield case('')
        if not request.get('logprobs'):
            yield case('_missing', body=dict(request, logprobs=True))
            continue
        yield case('_unrequested', body={k:v for k,v in request.items()
                                         if k not in ('logprobs', 'top_logprobs')})
        if label == 'tool':
            continue
        yield case('_extra', body=dict(request, top_logprobs=0))
        yield case('_default', body={k:v for k,v in request.items() if k != 'top_logprobs'})
        for index in range(request.get('n', 1)):
            for kind in ('absent', 'empty', 'wrong_lane'):
                count = 0

                def edit(envelope):
                    nonlocal count
                    for choice in envelope['choices']:
                        if choice['index'] != index or choice.get('logprobs') is None:
                            continue
                        lp = choice['logprobs']
                        if lp['content']:
                            count += 1
                        if kind == 'absent':
                            choice['logprobs'] = None
                        elif kind == 'empty':
                            lp['content'] = []
                        else:
                            lp['content'], lp['refusal'] = None, lp['content']
                    return json.dumps(envelope, separators=(',',':'))

                if stream:
                    changed = ''.join('data: '+edit(json.loads(line[6:]))+'\r\n'
                        if line.startswith('data: {') else line
                        for line in raw.splitlines(keepends=True))
                else:
                    changed = edit(json.loads(raw))
                assert count, (label, index, kind)
                yield case('_'+kind+'_'+str(index), wire=changed)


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
        outcome = 'ok'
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
