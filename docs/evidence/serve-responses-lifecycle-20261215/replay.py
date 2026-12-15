"""Use exact unmodified positive wires, then change only selected SSE frames."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REG = HERE.parent / 'serve-guardian-readers-20261215/registration'
ARCHIVE = REG / 'managed.http.tar.gz'
TOOLS = HERE.parent / 'serve-tool-identity-business-20261112/business-03'
CLIENT = Path('tools/serve_responses')
MEMBERS = ['LICENSE', *(str(CLIENT / ('stream_client.' + ext)) for ext in ('py', 'mjs', 'd.mts'))]
ROLES = ('primary', 'fallback')


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sources():
    for name in ('namespace-function', 'namespace-custom', 'truncated'):
        content = gzip.decompress((TOOLS / (name + '.wire.gz')).read_bytes()).decode()
        body = json.loads(gzip.decompress((TOOLS / (name + '.request.json.gz')).read_bytes()))
        yield name, body['request'], content, None
    with tarfile.open(ARCHIVE) as archive:
        for role in ROLES:
            raw = archive.extractfile(role + '/client/http.json.gz').read()
            reply = json.loads(gzip.decompress(raw))
            answer, saved = reply['answer'], reply['saved']
            assert answer['status'] == saved['status'] == 200 and saved['method'] == 'GET'
            assert saved['path'] == '/v1/responses/' + json.loads(saved['body'])['id']
            yield role, answer['request'], answer['body'], saved['body']


def fixtures():
    rows = {}
    for name, request, wire, saved in sources():
        frames = wire.split('\r\n\r\n')
        assert frames.pop() == '' and request['stream'] is True
        events = [json.loads(frame.split('\r\ndata: ')[1]) for frame in frames]
        assert [e['sequence_number'] for e in events] == list(range(len(frames)))
        assert [e['type'] for e in events[:2]] == ['response.created', 'response.in_progress']
        final = events[-1]['response']
        assert saved is None or final == json.loads(saved)

        def add(key, parts, cursor=False):
            rows[name + '/' + key] = dict(id=final['id'], cursor=cursor, request=request,
                stream='\r\n\r\n'.join([*parts, '']), saved=saved)

        def change(index, **updates):
            item = dict(events[index], **updates)
            parts = frames.copy()
            parts[index] = 'event: ' + item['type'] + '\r\ndata: ' + json.dumps(item, separators=(',', ':'))
            return parts

        add('original', frames)
        add('checkpoint', frames, True)
        active = events[1]['response']
        add('second_create', change(1, type='response.created'))
        add('status', change(1, response=dict(active, status='failed')), True)
        add('object', change(1, response=dict(active, object='thread')))
        add('duplicate', change(1, sequence_number=0))
        add('gap', change(1, sequence_number=2))
        add('missing_progress', frames[:1] + frames[2:])
        add('terminal_gap', change(-1, sequence_number=len(frames)))
        if name == 'truncated':
            continue
        missing = frames.copy()
        assert missing[2].endswith(',"sequence_number":2}')
        missing[2] = missing[2][:-len(',"sequence_number":2}')] + '}'
        add('missing_number', missing)
        add('rewind', change(1, type='response.queued', response=dict(active, status='queued')), True)
        add('contradiction', change(1, response=dict(active, error=dict(code='server_error', message='bad'))))
        if saved is not None:
            add('lookup', frames[:-1], True)
            add('corrupt_prefix', change(1, sequence_number=3)[:2])
            add('bad_checkpoint', change(1, response=dict(active, output=None))[:2], True)
    return rows


def collect(plan, old, packed):
    packages = read(REG / 'packages.json')
    paths = {'rev788': old / 'primary/bundle/engine/clients', 'standalone': packed / 'client'}
    for role in ROLES:
        for name in MEMBERS[1:]:
            value = digest(old / role / 'bundle/engine/clients' / name)
            assert value == packages[role]['client_files'][name] == digest(paths['rev788'] / name)
    members = {name: digest(paths['standalone'] / name) for name in MEMBERS}
    assert members == {name: digest(ROOT / name) for name in MEMBERS}
    payload = json.dumps(fixtures()).encode()

    def run(key):
        group, version = key
        sdk = plan['sdks'][version]
        client = paths[group] / CLIENT
        if version.startswith('python-'):
            args = [sdk, '-IBWignore', HERE / 'python.py', client / 'stream_client.py']
        else:
            args = [plan['node'], HERE / 'node.mjs', sdk, client / 'stream_client.mjs']
        proc = subprocess.run(args, input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        if proc.returncode:
            raise RuntimeError((key, proc.stderr.decode()[-1400:]))
        return json.loads(proc.stdout)

    results = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for group in paths:
            names = sorted(plan['sdks'])
            results[group] = dict(zip(names, pool.map(run, [(group, v) for v in names])))
    return dict(packages={role: packages[role]['manifest_sha256'] for role in ROLES},
                shipped={name: digest(paths['rev788'] / name) for name in MEMBERS[1:]},
                standalone=members, archive=digest(packed / 'q4t-readers.tar.gz'),
                payload=sha256(payload).hexdigest(), results=results)


if __name__ == '__main__':
    plan, old, packed = map(Path, sys.argv[1:])
    data = collect(read(plan), old, packed)
    (packed / 'observed.json').write_text(json.dumps(data, indent=2) + '\n')
