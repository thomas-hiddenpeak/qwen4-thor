"""Replay an actual mixed refusal/tool history with OpenAI and no network."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())
sys.path.append(sys.argv[1])
sys.path.insert(0, str(ROOT))
from tools.ci.selected_unit import schema_versions_match
from tools.examples import chat_client
from tools.serve_chat_storage.python_client import (
    list_stored_messages, restore_stored_history, stored_messages_validator)

assert schema_versions_match()
wire = json.loads(gzip.decompress((ROOT/'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz').read_bytes()))
path = wire[3]['path'].split('?')[0]
completion = path.split('/')[4]
rows = [row for r in wire[3:5] for row in json.loads(r['body'])['data']]
assert len(rows) == 6
validator = stored_messages_validator()


def page(items, more=False):
    return dict(object='list', data=items, first_id=items[0]['id'] if items else None,
                last_id=items[-1]['id'] if items else None, has_more=more)


pages = [page(rows[:2], True), page(rows[2:4], True), page(rows[4:])]
reference = chat_client.restore_stored_messages(completion, pages, expected_count=6)
assert reference[1]['content'][1]['refusal'] == 'No '
assert reference[4]['tool_call_id'] == reference[3]['tool_calls'][0]['id']
assert json.loads(reference[4]['content']) == {'revision': 762}


def body(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


class Stream(httpx.SyncByteStream):
    def __init__(self, data):
        self.data, self.reads, self.closed = data, 0, 0

    def __iter__(self):
        for i in range(0, len(self.data), 65536):
            self.reads += 1
            yield self.data[i:i+65536]

    def close(self):
        self.closed += 1


def run():
    cases = {}
    normal = [(p, dict(order='asc', limit='2', **({'after': pages[i-1]['last_id']} if i else {})))
              for i, p in enumerate(pages)]
    calls = []

    def dispatch(request):
        assert request.method == 'GET' and request.url.host == 'q4t.invalid'
        assert request.url.path == path
        data, params = plan[len(calls)]
        assert dict(request.url.params) == params
        status = {'partial': 206, 'missing': 404, 'busy': 503}.get(label, 200)
        if status >= 400:
            data = dict(error=dict(message='unavailable', type='error'))
        encoded = body(data)
        if label == 'duplicate':
            encoded = b'{"has_more":true,' + encoded[1:]
        if label in ('single', 'partial'):
            encoded = encoded.ljust(3 * 65536)
        if label in ('across', 'exact'):
            encoded = encoded.ljust(65536)
        stream = Stream(encoded)
        calls.append(stream)
        return httpx.Response(status, headers={'content-type': 'application/json'}, stream=stream)

    with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
        for label in ['single', 'across', 'exact', 'partial', 'duplicate', 'cursor',
                      'wrong-tool', 'missing', 'busy', 'restore']:
            plan = normal.copy()
            calls.clear()
            if label == 'cursor':
                plan[0] = (dict(pages[0], first_id='wrong'), normal[0][1])
            if label == 'wrong-tool':
                last = json.loads(body(pages[2]))
                last['data'][0]['tool_call_id'] = 'wrong'
                plan[2] = (last, normal[2][1])
            limit = {'single': 65535, 'across': 2 * 65536 - 1,
                     'exact': 3 * 65536}.get(label, chat_client.MAX_RESPONSE_BYTES)
            try:
                with patch.object(chat_client, 'MAX_RESPONSE_BYTES', limit):
                    if label == 'single':
                        assert list_stored_messages(client, completion, validator=validator,
                            expected_count=6, order='asc', limit=2) == pages[0]
                        result = 'page'
                    else:
                        value = restore_stored_history(client, completion, validator=validator,
                                                       expected_count=6, page_size=2)
                        assert value == reference
                        result = 'history'
            except openai.APIStatusError as error:
                result = str(error.status_code)
            except ValueError as error:
                result = next((s for s in ['history exceeds byte limit', 'complete stored message JSON page',
                    'duplicate JSON key', 'page cursors', 'unexpected stored tool result'] if s in str(error)), None)
                assert result, (label, error)
            assert all(s.closed == 1 for s in calls)
            cases[label] = dict(gets=len(calls), closed=sum(s.closed for s in calls),
                                chunks=[s.reads for s in calls], result=result)
    print(json.dumps(dict(version=openai.__version__, cases=cases,
                          history_sha256=hashlib.sha256(body(reference)).hexdigest())))


run()
