"""Replay the retained management requests with an installed official Python client."""
from collections import Counter
import gzip
import hashlib
import importlib
import json
from pathlib import Path
import sys
from urllib.parse import parse_qsl

import openai


def read(path):
    return json.loads(path.read_bytes())


def run(directory, version, prefix):
    assert openai.__version__ == version
    receipt = read(directory / (prefix + 'business.json'))
    wire = (directory / (prefix + 'wire.json.gz')).read_bytes()
    digest = hashlib.sha256(wire).hexdigest()
    assert receipt['wire_gzip_sha256'] == digest
    captures = json.loads(gzip.decompress(wire))
    http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
    checked = {}
    for role, records in captures.items():
        rows = [r for r in records if r['path'].startswith('/v1/chatkit/threads')]
        profile = receipt['profiles'][role]
        ids = []
        outcomes = Counter()

        def respond(request):
            row = rows[len(ids)]
            assert request.method == 'GET' and request.url.path == row['path']
            assert request.url.host == 'example.invalid'
            assert list(request.url.params.multi_items()) == parse_qsl(row['query'].lstrip('?'))
            actor = 'peer' if row['action'] == 'peer.get_foreign' else 'owner'
            assert request.headers['authorization'] == 'Bearer ' + actor
            ids.append(row['trace'])
            return http.Response(row['status'], content=row['body'].encode(), headers={
                'content-type': 'application/json', 'x-request-id': row['trace']})

        with http.Client(transport=http.MockTransport(respond)) as carrier:
            options = dict(http_client=carrier, base_url='https://example.invalid/v1',
                           max_retries=0, _strict_response_validation=True)
            owner = openai.OpenAI(api_key='owner', **options).beta.chatkit.threads
            peer = openai.OpenAI(api_key='peer', **options).beta.chatkit.threads
            for row in rows:
                body = json.loads(row['body'])
                action = row['action']
                try:
                    if action == 'peer.get_foreign':
                        result = peer.retrieve(profile['thread'])
                    elif row['path'].endswith('/items'):
                        result = owner.list_items(profile['thread'], order='asc')
                    else:
                        params = dict(parse_qsl(row['query'].lstrip('?')))
                        result = owner.list(**params)
                except (openai.InternalServerError, openai.NotFoundError) as error:
                    assert row['status'] in (404, 503) and error.status_code == row['status']
                    assert error.code == body['error']['code'] == (
                        'object_not_found' if row['status'] == 404 else 'chatkit_thread_invalid')
                    assert error.response.headers['x-request-id'] == row['trace']
                else:
                    assert row['status'] == 200 and result.has_more is False
                    items = [item.model_dump(mode='json', by_alias=True, exclude_unset=True)
                             for item in result.data]
                    assert items == body['data']
                    if action == 'management.list_reader':
                        expected = [profile['thread']]
                    elif action == 'reader.original_items':
                        expected = profile['original_item_ids']
                    else:
                        assert action == 'reader.current_items'
                        expected = profile['final_item_ids']
                    assert [item.id for item in result.data] == expected
                outcomes[str(row['status'])] += 1
        assert len(ids) == len(set(ids)) == len(rows) == 6
        assert outcomes == {'200': 3, '404': 1, '503': 2}
        checked[role] = dict(requests=len(ids), outcomes=dict(outcomes))
    return dict(sdk='python-' + version, wire_sha256=digest, profiles=checked)


if __name__ == '__main__':
    version, directory, prefix = sys.argv[1:]
    print(json.dumps(run(Path(directory), version, prefix)))
