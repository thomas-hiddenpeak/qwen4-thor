"""Verify transcript controls. Optional SDK replay uses recorded HTTP bodies only."""
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BINDING = HERE.parent / 'serve-chat-audio-binding-20261215'
PRIOR = HERE.parent / 'serve-sdk-project-defaults-20261222/readback.json'
NODE = ['6.34.0', '7.47.0']
LIMIT = 1 << 20
BAD = {'empty', 'nul', 'over'}
PATHS = ('json', 'sse', 'request', 'schema', 'final', 'prepare', 'results', 'errors', 'receipt')


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def fixtures():
    with tarfile.open(HERE.parent / 'serve-chat-audio-output-http-20261118/records.tar.gz') as tar:
        packet = json.load(tar.extractfile('chat-http-07/json.wire'))
        tool = json.load(tar.extractfile('chat-http-06/tool.wire'))
    base = packet['choices'][0]['message']['audio']
    full = '界' * (LIMIT // 3) + 'x'
    assert len(full.encode()) == LIMIT
    for label, transcript in [('recorded', base['transcript']), ('limit', full), ('empty', ''),
                              ('nul', 'o\0k'), ('over', full + 'x')]:
        value = deepcopy(packet)
        audio = value['choices'][0]['message']['audio']
        audio['transcript'] = transcript
        # Edited SSE and tool combinations are controls, not synthesis results.
        def frame(delta, finish=None):
            return dict(index=0, delta=delta, finish_reason=finish, logprobs=None)
        frames = [frame(dict(role='assistant', content=None)),
                  frame(dict(audio=dict(id=audio['id'], data=audio['data'], transcript='')))]
        for i in range(0, len(transcript), 65536):
            text = transcript[i:i + 65536]
            frames.append(frame(dict(audio=dict(transcript=text))))
        frames.extend([frame(dict(audio=dict(expires_at=audio['expires_at']))), frame({}, 'stop'), None])
        chunks = [dict(id=value['id'], model=value['model'], created=value['created'],
                       object='chat.completion.chunk', choices=[f] if f else [],
                       usage=None if f else value['usage']) for f in frames]
        sse = ''.join('data: ' + encode(item) + '\n\n' for item in chunks) + 'data: [DONE]\n\n'
        yield label, [value, sse, tool]


def collect(root, sdk):
    def run(args, payload=b''):
        return json.loads(subprocess.check_output(args, input=payload, cwd=root, timeout=60))

    payload = encode(dict(fixtures())).encode()
    python = [sys.executable, '-IB']
    edits = {'python': run([*python, HERE / 'probe.py'], payload),
             'node': run(['node', HERE / 'probe.mjs'], payload)}
    scripts = root / 'tools/examples'
    replay = [*python, BINDING / 'replay.py', scripts]
    runs = {'python': run(replay)}
    bodies = encode(run([*replay, '--fixtures'])).encode()
    for version in NODE:
        name = 'node-' + version
        item = run(['node', BINDING / 'replay.mjs', sdk[name], version, scripts / 'js/chat_client.mjs'], bodies)
        assert item['version'] == version
        runs[name] = item['results']['original']
    return dict(edits=edits, runs=runs)


def check(row, old):
    original = json.loads((BINDING / 'candidate.json').read_bytes())
    assert len(original) == 33 and list(original.values()).count(['ok', 1]) == 6
    assert row['runs'] == {mode: original for mode in ['python', *('node-' + v for v in NODE)]}
    wanted = {}
    for name in ('recorded', 'limit', 'empty', 'nul', 'over'):
        for path in PATHS:
            accepted = name not in BAD or (old and (path != 'receipt' or name != 'empty'))
            wanted[name + '/' + path] = 'ok' if accepted else 'rejected'
        wanted[name + '/callbacks'] = int(old or name not in BAD)
    for mode in ('python', 'node'):
        assert row['edits'][mode] == wanted, [(k, x, wanted[k]) for k, x in row['edits'][mode].items()
                                             if wanted.get(k) != x]
    assert set(row['edits']) == {'python', 'node'}
    print('previous' if old else 'current', '90 path checks, 99 recorded-body checks,',
          2 * sum(wanted[k + '/callbacks'] for k in BAD), 'callbacks for invalid inputs')


def replay_archive(archive, proof, sdk):
    sys.path.insert(0, str(ROOT))
    from tools.ci.client_handoff import verify_archive
    raw = archive.read_bytes()
    verify_archive(io.BytesIO(raw), proof['final_archive_sha256'], proof['files'])
    with tempfile.TemporaryDirectory(dir=archive.resolve().parent) as tmp:
        root = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            for name, digest in proof['files'].items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(tar.extractfile(name).read())
                assert sha256(path.read_bytes()).hexdigest() == digest
        return collect(root, sdk)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions are required')
    previous = json.loads(PRIOR.read_bytes())
    current = json.loads((HERE / 'readback.json').read_bytes())
    assert current['previous_archive_sha256'] == previous['final_archive_sha256']
    assert len(current['files']) == len(previous['files']) == 8
    assert [k for k, v in current['files'].items() if previous['files'][k] != v] == [
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs']
    if len(sys.argv) == 4:
        sdk = json.loads(Path(sys.argv[3]).read_bytes())
    elif len(sys.argv) != 1:
        raise SystemExit('Under a lease optionally supply previous and current archives and SDK path table')
    for i, proof in enumerate((previous, current)):
        row = json.loads((HERE / ('after.json' if i else 'before.json')).read_bytes())
        check(row, not i)
        if len(sys.argv) == 4:
            assert replay_archive(Path(sys.argv[1 + i]), proof, sdk) == row
            if i:
                assert collect(ROOT, sdk) == row
