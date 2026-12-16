"""Real SSE and JSON replay plus isolated conflicts. Do not start the model."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'serve-chat-creation-receipt-20261217'


def cases():
    with gzip.open(SOURCE / 'observation.json.gz') as handle:
        business = json.load(handle)['after']['business']
    rows = []
    requests = {r['name']: r for r in business['requests']}
    wire = business['wire']
    for first, recovered in [('sse-0', 'sse-explicit'), ('sse-0', 'sse-detail'),
                             ('tool-first', 'tool-lookup')]:
        item = requests[recovered]
        get = item['method'] == 'GET'
        tool = first == 'tool-first'
        body = json.loads(requests[first]['body'])
        assert body['stream'] and body['store'] and body['stream_options']['include_usage']
        cid = business['ids']['tool' if tool else 'sse']
        expected = business['reads'][0]['call_id'] if tool else '42'
        sent = None if get else json.loads(item['body'])
        assert get or sent == dict(body, q4t_replay_only=True)
        raw = wire[recovered]
        parts = wire[first].split('\r\n\r\n')
        assert len(parts) == 7 and parts[-2:] == ['data: [DONE]', '']
        frames = [p + '\r\n\r\n' for p in parts[:-1]]

        def add(name, seen, outcome='invalid', sends=1, reply=raw, status=200):
            rows.append(dict(name=recovered+'-'+name, method=item['method'], id=cid,
                             path=item['path'], raw=reply, media=item['headers']['content-type'],
                             prior=seen, expected=outcome, sends=sends, status=status,
                             key=item['stored'], original=body, sent=sent))

        for n in range(1, 7):
            add('frame-'+str(n), ''.join(frames[:n]), expected)
        prefix = ''.join(frames[:2])
        usage = ''.join(frames[:5])
        add('cut', prefix + frames[2][:109], expected)
        add('keepalive', ': note\n\n' + prefix.replace('\r\n', '\n'), expected)
        add('cut-utf8', prefix + 'data: ', expected)
        add('empty', '', sends=0)
        add('no-event', frames[0][:-2], sends=0)
        add('malformed', prefix + 'data: {}\n\n', sends=0)
        add('wrong-model', prefix.replace(body['model'], 'other'), sends=0)
        add('wrong-choice', prefix.replace('"index":0', '"index":1'), sends=0)
        add('changed-id', prefix.replace(cid, 'changed', 1), sends=0)
        add('wrong-created', prefix.replace('"created":', '"created":1'))
        add('wrong-tier', prefix.replace('default', 'flex'))
        add('early-stop', prefix.replace('"finish_reason":null', '"finish_reason":"stop"', 1), sends=0)
        add('after-done', wire[first] + 'data: [DONE]\n\n', sends=0)
        add('done-no-usage', ''.join(frames[:4] + frames[5:]), sends=0)
        finish = 'tool_calls' if tool else 'stop'
        add('terminal', usage.replace('"finish_reason":"'+finish+'"', '"finish_reason":"length"'))
        wrong = json.loads(frames[4][6:])
        wrong['usage']['total_tokens'] += 1
        wrong['usage']['prompt_tokens'] += 1
        add('usage', ''.join(frames[:4]) + 'data: '+json.dumps(wrong)+'\n\n')
        if tool:
            assert expected in prefix
            add('id', prefix.replace(expected, 'other-call'))
            add('name', prefix.replace('read_release_record', 'read_release'))
            add('arg', prefix.replace('"arguments":"{"', '"arguments":"["'))
            add('other-tool', prefix, reply=raw.replace(expected, 'other-call'))
            add('other-args', prefix, reply=raw.replace('"arguments":"{}"', '"arguments":" {}"'))
            add('unknown', prefix, outcome='unknown', reply=wire['missing'], status=409)
        else:
            add('text', prefix.replace('"content":"4"', '"content":"9"'))
            add('reply', prefix, reply=raw.replace('"content":"42"', '"content":"52"'))
            add('extra', usage, reply=raw.replace('"content":"42"', '"content":"420"'))
            add('other-id', prefix.replace(cid, business['ids']['json']), sends=0 if get else 1)
            add('reasoning', prefix.replace('"content":"4"', '"reasoning_content":"4"'))
            add('refusal', prefix.replace('"content":"4"', '"refusal":"4"'))
    return dict(caps=wire['capabilities'], rows=rows)


def formats():
    """GET after each emitted event in the server's 13 archived replay formats."""
    with gzip.open(HERE / 'formats.json.gz') as handle:
        formats = json.load(handle)
    rows = []
    for sample in formats:
        name, value = sample['name'], sample['row']
        choices = value['choices']
        msg = choices[0]['message']
        request = dict(model=value['model'], store=True, stream=True,
                       stream_options=dict(include_usage=True), n=len(choices))
        if 'tool_calls' in msg:
            request['tools'] = [{'type': c['type'], c['type']: dict(name=c[c['type']]['name'])}
                                for c in msg['tool_calls']]
        if 'function_call' in msg:
            request['functions'] = [dict(name=msg['function_call']['name'])]
        if 'audio' in msg:
            request.update(modalities=['audio'], audio=dict(voice='Ryan', format='pcm16'))
        if choices[0].get('logprobs') is not None:
            request.update(logprobs=True)
        if name == 'stored':
            stored = HERE.parent / 'serve-chat-storage-prefix-20261109/business-01'
            request = json.loads((stored / 'stream.request.json').read_bytes())['request']
            assert request['n'] == 2 and request['top_logprobs'] == 2
        if 'moderation' in value:
            request.update(moderation={})
        frames = sample['wire'].split('\r\n\r\n')
        assert frames[-2:] == ['data: [DONE]', '']
        seen = ''
        for i, frame in enumerate(frames[:-1]):
            seen += frame + '\r\n\r\n'
            rows.append(dict(name=name+'-'+str(i), method='GET', id=value['id'],
                             path='/v1/chat/completions/'+value['id'], raw=json.dumps(value),
                             media='application/json', prior=seen, expected='match', sends=1,
                             status=200, key=None, original=request, sent=None, format=True))
    return dict(caps=cases()['caps'], rows=rows)


def conflicts():
    data = formats()
    by_name = {r['name']: r for r in data['rows']}
    data['rows'] = []
    for source, old, new in [
        ('url-2', 'example.com/', 'example.org/'),
        ('unicode-1', '思考', '错误'),
        ('function_call-1', 'xxxxxx', 'yxxxxx'),
        ('mixed-1', 'xxxxxx', 'yxxxxx'),
        ('mixed-4', '"input":"xxxxxx', '"input":"yxxxxx'),
        ('audio-1', 'audio_a', 'audio_b'),
        ('audio-2', '早安', '晚安'),
        ('audio-3', 'AQID', 'AQIE'),
        ('audio-6', '"expires_at":42', '"expires_at":43'),
        ('scores-2', '"logprob":-1', '"logprob":-2'),
        ('refusal-1', '"refusal":"x"', '"refusal":"y"'),
        ('refusal-2', '"logprob":-1', '"logprob":-2'),
        ('length-2', '"length"', '"stop"'),
        ('multi-4', '"content":"B"', '"content":"A"'),
        ('review-2', 'No score', 'Other error'),
        ('review-3', '"input_tokens":3', '"input_tokens":4'),
    ]:
        row = by_name[source]
        assert old in row['prior'], (source, old)
        data['rows'].append(dict(row, prior=row['prior'].replace(old, new, 1),
                                 name=source+'-conflict', expected='invalid'))
    return data
