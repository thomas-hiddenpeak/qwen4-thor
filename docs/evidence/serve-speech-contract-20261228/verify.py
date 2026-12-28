"""Verify saved SDK observations and the reader delivery without starting any service."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as clients


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes())


def delivery(folder, previous, files):
    now = load(folder/'readback.json')
    before = load(HERE.parent/previous/'readback.json')
    assert now['previous_archive_sha256'] == before['final_archive_sha256']
    assert now['source_commit'] == 'cb164bae5df24646e46a19066a7b6edc9300fd21'
    assert not now['installed'] and now['cross_archive_rejections'] == 2
    assert set(now['files']) == set(before['files']) == set(files)
    assert now['files'] == {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in files}
    changes = sorted(name for name in files if before['files'][name] != now['files'][name])
    expected = ['tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    assert changes == now['changed'] == expected
    replay = load(folder/'project.json.gz')
    assert replay == load(HERE.parent/previous/'project.json.gz')
    runpy.run_path(str(HERE.parent/'serve-stream-options-20261228'/'project.py'))['verify'](replay)
    print(len(files), 'files, 1440 project controls unchanged', now['final_archive_sha256'])


def audio(key, row, fixed):
    name = key.split('/')[0]
    issue = row['invalid']
    query = [['beta', 'true']] if row['beta'] else []
    first = list(query)
    if row['stream']:
        if name in ('suffix', 'strict-suffix', 'aligned', 'unaligned'):
            first.append(['starting_after', '8'])
        first.append(['stream', 'true'])
    sent = [first]
    if (name.startswith(('eof-', 'cancel-')) or name in ('aligned', 'unaligned', 'early-eof', 'strict-eof') or
            issue == 'transcript' or (issue in ('frame', 'progress', 'order', 'parent') and not fixed)):
        sent.append(query)
    cursor = None
    terminal = False
    if row['stream']:
        terminal = name in ('full', 'suffix', 'strict-full', 'strict-suffix') or (issue == 'duplicate' and not fixed)
        if terminal:
            cursor = 24 if issue == 'duplicate' else 23
        elif name in ('empty-parent', 'strict-eof'):
            cursor = 1
        elif name.startswith('cancel-'):
            cursor = 25
        elif name == 'early-receipt':
            cursor = None if fixed else 0
        elif name in ('early-eof', 'early-pcm'):
            cursor = 6
        else:
            cursor = 8 if name in ('aligned', 'unaligned') else 7
    return [sent, 'rejected' if fixed and issue else row['status'], cursor, terminal]


def verify():
    delivery(HERE, 'serve-stream-options-20261228', clients.FILES)
    source = runpy.run_path(str(HERE/'cases.py'))
    prior = runpy.run_path(str(source['CONTROL']/'verify.py'))
    native = load(HERE.parent/'serve-responses-audio-20261212'/'execution.json')['business']
    assert (native['events'], native['audio_frames'], native['pcm_bytes']) == (24, 9, 72960)
    counts = Counter()
    for name, size in [('recordings', 72), ('operations', 64)]:
        samples = source[name]()
        if name == 'recordings':
            assert samples['full/ordinary']['digest'] == native['pcm_sha256']
            assert samples['full/beta']['id'] == native['id']
        assert len(samples) == size and len(source['VERSIONS']) == 6
        evidence = load(HERE/(name+'.json.gz'))
        assert evidence.pop('samples') == sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest()
        assert set(evidence) == {'old', 'new'}
        for side, versions in evidence.items():
            assert versions.keys() == set(source['VERSIONS'])
            for tag, suites in versions.items():
                assert suites.keys() == ({'node'} if tag.startswith('node-') else {'sync','asynchronous'})
                for api, observed in suites.items():
                    assert observed.keys() == samples.keys()
                    for key, row in samples.items():
                        if row.get('invalid_receipt'):
                            want = prior['expected'](dict(row, valid=True), True)
                            if side == 'new':
                                want[1] = 'rejected'
                            category = 'receipt'
                        elif name == 'operations':
                            # Both packages already propagate stream_options.
                            baseline = dict(row, valid=True) if side == 'old' else row
                            want = prior['expected'](baseline, True)
                            category = 'valid_operation' if row['valid'] else 'before_send'
                        else:
                            want = audio(key, row, side == 'new')
                            category = row['invalid'] or 'valid_audio'
                        assert observed[key] == want, (side, tag, api, key, observed[key], want)
                        if side == 'new':
                            old = evidence['old'][tag][api][key]
                            assert (old == want) == category.startswith('valid_')
                            counts[category] += 1
    assert counts == dict(valid_audio=320, valid_operation=320, before_send=300,
                          frame=160, transcript=20, duplicate=20, option=80, progress=20,
                          order=20, answer=20, alignment=20, cancel=20,
                          parent=20, receipt=20)
    print(counts)


if __name__ == '__main__':
    assert __debug__
    verify()
