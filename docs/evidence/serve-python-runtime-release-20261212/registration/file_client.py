"""Read the real empty list, committed file and bytes through a pinned Python SDK."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

import openai


def main(source):
    wire = json.loads(gzip.decompress(source.read_bytes()))
    stored, = json.loads(wire['committed'])['data']
    container, file_id = stored['container_id'], stored['id']
    path = f'/v1/containers/{container}/files'
    expected = [('empty', path), ('committed', path), ('content', f'{path}/{file_id}/content')]
    http = __import__(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
    seen = []

    def send(req):
        name, route = expected[len(seen)]
        assert req.method == 'GET' and req.url.path == route and not req.url.query
        seen.append(name)
        mime = 'application/octet-stream' if name == 'content' else 'application/json'
        return http.Response(200, headers={'content-type': mime}, content=wire[name].encode())

    with openai.OpenAI(api_key='offline', base_url='https://fixture.invalid/v1', max_retries=0,
                       http_client=http.Client(transport=http.MockTransport(send), trust_env=False)) as sdk:
        files = sdk.containers.files
        assert files.list(container).data == []
        item, = files.list(container).data
        assert (item.id, item.container_id, item.path, item.bytes) == (file_id, container, stored['path'], 1)
        content = files.content.retrieve(item.id, container_id=container).read()
    assert seen == ['empty', 'committed', 'content'] and content == b'X'
    print(json.dumps(dict(version=openai.__version__, requests=seen, file=item.id, container=container,
                          path=item.path, bytes=len(content), content_sha256=hashlib.sha256(content).hexdigest())))


if __name__=='__main__':
    main(Path(sys.argv[1]))
