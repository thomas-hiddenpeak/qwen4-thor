"""Offline client and journal cases against a selected source root."""
from dataclasses import asdict
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path.cwd()
EXAMPLES = Path(sys.argv[1]).resolve()/'tools/examples'
sys.path.insert(0, str(EXAMPLES))
import chat_client as c
if (EXAMPLES/'tool_recovery.py').exists():
    import tool_recovery as r
else:
    r = None
CAPS = ROOT/'docs/evidence/serve-sampling-20261108/business-01/capabilities.json'


def probe(n, count):
    initial = [dict(role='user', content='use lookup')]
    tools = [dict(type='function', function=dict(name='lookup'))]
    request = c.make_request(initial, tools, stream=False)
    request['n'] = n
    call = dict(id='call-0', type='function', function=dict(name='lookup', arguments='{"key":"audit"}'))
    message = dict(role='assistant', content=None, reasoning_content='思考\n', tool_calls=[call])
    choices = [dict(index=0, message=message, finish_reason='tool_calls')]
    if count == 2:
        choices.append(dict(index=1, message=dict(role='assistant', content='Done'), finish_reason='stop'))
    body = dict(id=request['request_id'], model=request['model'], choices=choices,
                object='chat.completion', usage=dict(prompt_tokens=10, completion_tokens=4,
                    total_tokens=14, prompt_tokens_details=dict(cached_tokens=3)))
    raw = json.dumps(body).encode()
    wire = BytesIO(raw)
    wire.status = 200
    wire.headers = Message()
    wire.headers['Content-Type'] = 'application/json'
    result = {}
    client = c.ChatClient('http://127.0.0.1')
    with patch.object(client, '_post', return_value=wire) as submit:
        try:
            result['client'] = type(client.complete(request)).__name__
        except c.ProtocolError:
            result['client'] = 'rejected'
        assert submit.call_count == 1
    if r is None:
        return result
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
        p = Path(tmp)
        with r.journal_lock(p, create=True):
            r.save_receipt(p/'run-started.json', dict(journal_version=c.COMPLETION_RECEIPT_VERSION,
                           max_requests=2, max_tool_calls=1, model=request['model'], initial_messages=initial))
            r.save_receipt(p/'capabilities.json', json.loads(CAPS.read_bytes()))
            r.save_receipt(p/'round-00-request.json', request)
            r.save_receipt(p/'round-00-submitted.json', dict(request_id=request['request_id']))
            (p/'round-00-wire.bin').write_bytes(raw)
            r.save_receipt(p/'round-00-response.json', asdict(c.read_json(BytesIO(raw))))
        try:
            plan = r.inspect_recovery(p)
            assert not plan['automatic_retry']
            result['inspected'] = plan['state']
            result['pending'] = len(plan.get('pending_tool_calls', []))
        except AttributeError as error:
            result['inspected'] = str(error)
    return result


if __name__ == '__main__':
    (ROOT/'build').mkdir(exist_ok=True)
    rows = [(2,1), (2,2), (1,2), (1,1), (None,1), (0,1), (False,1), (True,1)]
    with patch('socket.socket.connect', side_effect=AssertionError('network forbidden')):
        results = {f'{n}/{count}':probe(n, count) for n,count in rows}
    digests = {f:sha256((EXAMPLES/f).read_bytes()).hexdigest()
               for f in ['chat_client.py','tool_recovery.py'] if (EXAMPLES/f).exists()}
    print(json.dumps(dict(sources=digests, results=results), indent=2))
