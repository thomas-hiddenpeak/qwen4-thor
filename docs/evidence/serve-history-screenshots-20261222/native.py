"""Run the same local storage probe with the previous and current server libraries."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MEDIA = HERE.parent / 'serve-history-media-pages-20261221'
SELECT = 'computer_call_output.output.image_url'
URL = 'https://example.invalid/a'
URL_LIMIT = URL + 'a' * (8192 - len(URL) - 3) + '红'
PNG = 'data:image/png;base64,AQ=='
GOOD = dict(url=dict(image_url=URL), limit=dict(image_url=URL_LIMIT),
            raw=dict(image_url='AQ=='), inline=dict(image_url=PNG),
            file=dict(file_id='a' * 128))
BAD = dict(missing={}, both=dict(file_id='file_x', image_url=URL),
           blank=dict(file_id=''), long=dict(file_id='a' * 129), slash=dict(file_id='a/b'),
           newline=dict(file_id='a\n'), empty=dict(image_url=''),
           padding=dict(image_url='AB=='), corrupt=dict(image_url='data:x'),
           mime=dict(image_url='data:image/svg+xml;base64,AQ=='),
           limit_over=dict(image_url=URL_LIMIT + 'a'), user=dict(image_url='https://u@x/'),
           hidden_user=dict(image_url='https://x\\y'), space=dict(image_url=URL + ' '),
           no_host=dict(image_url='http:///path'), null_file=dict(file_id=None, image_url=URL),
           null_url=dict(image_url=None, file_id='file_x'), extra=dict(image_url=URL, detail='low'))


def item(source):
    return dict(type='computer_call_output', status='completed', call_id='call_a',
                output=dict(type='computer_screenshot', **source))


def record(binary, folder, previous):
    pin = json.loads(((MEDIA if previous else HERE) / 'native-link.json').read_bytes())
    assert sha256(binary.read_bytes()).hexdigest() == pin['binary']
    steps = {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp, subprocess.Popen(
            [binary, Path(tmp) / 'objects'], text=True, stdin=-1, stdout=-1) as child:
        def request(name, **task):
            print(json.dumps(task), file=child.stdin, flush=True)
            reply = json.loads(child.stdout.readline())
            steps[name] = reply
            return reply['value']

        for label, source in ({'both': BAD['both']} if previous else GOOD | BAD).items():
            rows = [item(source)]
            request(label, op='resolve', body=rows)
            conv = request(label + '/create', op='POST', path='/v1/conversations', body={'items': rows})
            if 'id' not in conv:
                continue
            path = '/v1/conversations/' + conv['id'] + '/items'
            for view, query in [('default', ''), ('selected', '?include[]=' + SELECT)]:
                key = label + '/' + view
                row = request(key, op='GET', path=path + query)['data'][0]
                request(key + '/single', op='GET', path=path + '/' + row['id'] + query)
        child.stdin.close()
        assert child.wait(timeout=10) == 0
    return steps


def verify(data):
    link = json.loads((HERE / 'native-link.json').read_bytes())
    anchor = json.loads((HERE.parent / 'serve-compaction-agents-20261221' / 'review-units-link.json').read_bytes())
    assert all(link[k] == anchor[k] for k in ('engine', 'linked', 'manifest'))
    assert link['inputs'] == {'probe.cpp': sha256((MEDIA / 'probe.cpp').read_bytes()).hexdigest()}
    for phase, accepted, refused in [('legacy', {'both': BAD['both']}, {}), ('current', GOOD, BAD)]:
        rows = data[phase]
        assert len(rows) == 6 * len(accepted) + 2 * len(refused)
        for name in refused:
            for suffix in ('', '/create'):
                assert rows[name + suffix]['status'] == 400, (name, suffix, rows[name + suffix])
        for name, source in accepted.items():
            assert rows[name + '/create']['status'] == 200
            for suffix in ('', '/default', '/selected'):
                response = rows[name + suffix]
                assert response['status'] == 200, (name, suffix, response)
                row, = response['value']['data']
                visible = dict(source)
                if suffix != '/selected':
                    visible.pop('image_url', None)
                assert row == dict(item(visible), id=row['id'])
                if suffix:
                    single = rows[name + suffix + '/single']
                    assert single['status'] == 200 and single['value'] == row
                    assert row['id'] == rows[name + '/default']['value']['data'][0]['id']
        print(phase, len(rows), 'storage operations,', 2 * len(refused), 'refused')


if __name__ == '__main__':
    path = HERE / 'native.json.gz'
    if len(sys.argv) > 1:
        old, new, tmp = map(Path, sys.argv[1:])
        data = dict(legacy=record(old, tmp, True), current=record(new, tmp, False))
        path.write_bytes(gzip.compress(json.dumps(data).encode(), mtime=0))
    verify(json.loads(gzip.decompress(path.read_bytes())))
