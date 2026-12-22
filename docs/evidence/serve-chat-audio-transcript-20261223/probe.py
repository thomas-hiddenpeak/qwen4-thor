"""Read recorded packets, then separately exercise edited history and tool turns."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd() / 'tools/examples'))
import chat_client as chat

rows = {}
for label, item in json.load(sys.stdin).items():
    packet, sse, tool = item
    msg = packet['choices'][0]['message']
    audio = msg['audio']
    ref = {'id': audio['id']}
    history = [dict(role='user', content='hi'), msg]
    turn = chat.parse_completion(tool)
    turn.message['audio'] = audio
    results = {turn.message['tool_calls'][0]['id']: 'done'}
    final = chat.parse_completion(packet | {'choices': [dict(packet['choices'][0], message=dict(
        role='assistant', content='ok'))]})
    final.message.update(msg)
    before = deepcopy([packet, tool, history, turn.message, final.message])
    checks = []

    def probe(path, func, expected):
        try:
            value = func()
        except chat.ProtocolError as exc:
            assert 'transcript' in str(exc), str(exc)
            rows[label + '/' + path] = 'rejected'
        else:
            assert value == expected, path
            rows[label + '/' + path] = 'ok'

    probe('json', lambda: chat.read_json(BytesIO(json.dumps(packet, ensure_ascii=False).encode())).message['audio'], audio)
    probe('sse', lambda: chat.read_sse(BytesIO(sse.encode())).message['audio'], audio)
    probe('request', lambda: chat.make_request(history, [])['messages'][-1]['audio'], ref)
    probe('schema', lambda: chat.with_json_schema(dict(messages=history), dict(type='object'))['messages'][-1]['audio'], ref)
    probe('final', lambda: chat.append_final([], final)[-1]['audio'], ref)
    probe('receipt', lambda: chat.validate_output_receipts(
        dict(audio=dict(voice='ryan', format='wav'), modalities=['audio']), final), None)
    probe('prepare', lambda: chat.prepare_tool_calls(turn, {'read_record': checks.append})[0].arguments, {})
    probe('results', lambda: chat.append_tool_results([], turn, results)[0]['audio'], ref)
    probe('errors', lambda: chat.append_tool_errors([], turn, results)[0]['audio'], ref)
    assert checks in ([], [{}])
    rows[label + '/callbacks'] = len(checks)
    assert [packet, tool, history, turn.message, final.message] == before
    projected = [dict(msg, audio=ref)]
    assert chat.make_request(projected, [])['messages'] == projected
print(json.dumps(rows))
