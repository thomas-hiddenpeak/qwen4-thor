"""Replay the recorded ChatKit thread and item responses with the installed OpenAI SDK.

Usage: python read_thread.py 3.55.1 [evidence-directory]
"""
import gzip
import hashlib
import importlib
import json
import sys
from pathlib import Path

import openai


def replay(expected_version, directory):
    assert openai.__version__ == expected_version
    proof = json.loads((directory / 'candidate-managed.json').read_bytes())
    wire = (directory / 'candidate-switch-wire.json.gz').read_bytes()
    assert hashlib.sha256(wire).hexdigest() == proof['wire_sha256']
    captures = json.loads(gzip.decompress(wire))
    rows = [row for phase in ('primary', 'fallback') for row in captures[phase]
            if '/chatkit/threads/' in row['path']]
    transport_name = openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0]
    transport = importlib.import_module(transport_name)
    ids = []

    def respond(request):
        row = rows[len(ids)]
        assert request.method == 'GET' and request.url.path == row['path']
        actor = 'peer' if row['status'] == 404 else 'owner'
        assert request.headers['authorization'] == 'Bearer ' + actor
        params = [('order', 'asc')] if row['path'].endswith('/items') else []
        assert list(request.url.params.multi_items()) == params
        ids.append(row['id'])
        return transport.Response(
            row['status'], content=row['body'].encode(),
            headers={'content-type': 'application/json', 'x-request-id': row['id']})

    totals = {'locked_threads': 0, 'item_pages': 0, 'foreign_404': 0}
    thread = proof['receipt']['thread']
    pages = [proof['receipt']['ids'], proof['fallback']['final_ids']]
    with transport.Client(transport=transport.MockTransport(respond)) as http:
        options = dict(http_client=http, base_url='https://example.invalid/v1',
                       max_retries=0, _strict_response_validation=True)
        owner = openai.OpenAI(api_key='owner', **options).beta.chatkit.threads
        peer = openai.OpenAI(api_key='peer', **options).beta.chatkit.threads
        for row in rows:
            body = json.loads(row['body'])
            if row['status'] == 404:
                try:
                    peer.retrieve(thread)
                except openai.NotFoundError as exc:
                    assert exc.status_code == 404
                    assert exc.code == body['error']['code'] == 'object_not_found'
                else:
                    raise AssertionError('Foreign thread returned an object')
                totals['foreign_404'] += 1
            elif row['path'].endswith('/items'):
                page = owner.list_items(thread, order='asc')
                result = [item.model_dump(mode='json', by_alias=True, exclude_unset=True)
                          for item in page.data]
                assert result == body['data'] and page.has_more is False
                assert [item.id for item in page.data] == pages[totals['item_pages']]
                totals['item_pages'] += 1
            else:
                obj = owner.retrieve(thread)
                assert obj.model_dump(mode='json', exclude_unset=True, by_alias=True) == body
                assert obj.id == thread and obj.status.type == 'locked'
                assert obj.status.reason == 'Review required'
                totals['locked_threads'] += 1

    assert totals == {'locked_threads': 2, 'item_pages': 2, 'foreign_404': 1}
    assert len(ids) == len(set(ids)) == len(rows) == 5
    return dict(sdk='python-' + expected_version, strict=True,
                source_sha256=proof['wire_sha256'], replies=len(ids), **totals)


if __name__ == '__main__':
    evidence = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent
    print(json.dumps(replay(sys.argv[1], evidence)))
