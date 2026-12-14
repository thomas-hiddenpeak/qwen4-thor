"""Bind real Chat JSON and SSE to the original audio options without transport."""
from copy import deepcopy
import tarfile
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import chat_client as chat


def fixtures():
    archive = HERE.parent / 'serve-chat-audio-output-http-20261118/records.tar.gz'
    with tarfile.open(archive) as tar:
        for label in ['07/json', '06/python', '06/javascript', '06/schema', '06/tool', '06/core']:
            key = 'chat-http-' + label
            req = json.load(tar.extractfile(key + '.request.json'))
            body = req.get('request', req)
            raw = tar.extractfile(key + '.wire').read().decode()
            mime = 'text/event-stream' if body.get('stream') else 'application/json'

            def case(suffix, payload=raw, request=body):
                return dict(label=label + suffix, body=request, mime=mime, raw=payload,
                            expected='ok' if not suffix else 'invalid')

            yield case('')
            if label == '06/tool':
                continue  # A tool-only answer carries no spoken message.
            if label == '06/core':
                yield case('_missing', request=dict(body, modalities=['text', 'audio'],
                                                    audio=dict(format='wav', voice='ryan')))
                yield case('_text_only', request=dict(body, modalities=['audio'],
                                                      audio=dict(format='wav', voice='ryan')))
                continue
            text = {k: v for k, v in body.items() if k not in ('audio', 'modalities')}
            yield case('_unrequested', request=text)
            if body.get('stream'):
                parts = raw.splitlines(keepends=True)
                modified = list(parts)
                removed = []
                for i, line in enumerate(parts):
                    if line.startswith('data: {'):
                        packet = json.loads(line[6:])
                        choice = next(iter(packet['choices']), None)
                        if choice and 'audio' in choice['delta']:
                            audio = choice['delta']['audio']
                            if 'transcript' in audio:
                                audio['transcript'] += '!'
                                modified[i] = 'data: ' + json.dumps(packet) + '\n'
                            continue
                    removed.append(line)
                yield case('_changed', ''.join(modified))
                yield case('_missing', ''.join(removed))
                yield case('_wrong_projection', request=dict(body, modalities=['audio']))
                continue
            value = json.loads(raw)
            for i in range(len(value['choices'])):
                def edit(change):
                    clone = deepcopy(value)
                    change(clone['choices'][i]['message'])
                    return json.dumps(clone)
                tag = '_' + str(i)
                yield case(tag + '_missing', edit(lambda m: m.pop('audio')))
                yield case(tag + '_empty', edit(lambda m: m['audio'].update(transcript='')))
                if label != '07/json':
                    yield case(tag + '_changed', edit(lambda m: m['audio'].update(transcript='!')))
                    yield case(tag + '_no_text', edit(lambda m: m.update(content=None)))
            if label == '07/json':
                yield case('_wrong_projection', request=dict(body, modalities=['text', 'audio']))
            else:
                yield case('_wrong_projection', request=dict(body, modalities=['audio']))
            if len(value['choices']) == 2:
                value['choices'][1]['message']['audio']['id'] = value['choices'][0]['message']['audio']['id']
                yield case('_shared_id', json.dumps(value))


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
