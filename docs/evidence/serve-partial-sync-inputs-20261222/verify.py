"""Check partial append paths and run the two clients from both archives."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
DATA = HERE / 'observed.json.gz'
BUILD = runpy.run_path(str(HERE / 'cases.py'))
PRIOR = BUILD['PRIOR']
PREVIOUS = runpy.run_path(str(PRIOR / 'verify.py'))
VERSIONS = PREVIOUS['VERSIONS']


def probes(work, case, packs):
    result = {}
    for side in ('old', 'new'):
        root = work / side
        proof = packs[side]
        assert sha256((work / (side + '.tar.gz')).read_bytes()).hexdigest() == proof['final_archive_sha256']
        assert {p: sha256((root / p).read_bytes()).hexdigest() for p in proof['files']} == proof['files']
        for runtime, command in [('python', [sys.executable, '-IB', HERE/'probe.py']), ('node', ['node', HERE/'probe.mjs'])]:
            data = subprocess.check_output(command + [root, side], input=json.dumps(case).encode(), timeout=30)
            result[runtime + '-' + side] = json.loads(data)
    return result


def verify(records, samples):
    counts, gets, mismatches = Counter(), 0, []
    for version in VERSIONS:
        item = records[version]
        assert item["version"] == version.split("-")[1]
        for mode in (["node"] if version.startswith("node-") else ["sync", "async_"]):
            run = item[mode]
            assert len(run) == 2 * len(samples)
            for name, sample in samples.items():
                path = "/v1/responses/" + sample["rid"]
                for beta in (False, True):
                    key = ("beta-" if beta else "") + name
                    outcome, sent = run[key]
                    stage = sample["outcome"]
                    expected = sample["answer"] if stage == "answer" else stage
                    if (json.dumps(outcome, sort_keys=True) != json.dumps(expected, sort_keys=True)
                            or len(sent) != sample["calls"]):
                        mismatches.append((version, mode, key, outcome, len(sent), stage, sample["calls"]))
                        continue
                    counts[stage] += 1
                    gets += len(sent)
                    for pos, raw in enumerate(sent):
                        url = urlsplit(raw)
                        assert url.path == path + ("/input_items" if pos else "")
                        assert not url.netloc and not url.fragment
                        wanted = dict(beta="true") if beta else {}
                        if pos:
                            wanted.update(order="asc", limit=str(sample["limit"]))
                        if pos > 1:
                            wanted["after"] = sample["pages"][pos-2]["last_id"]
                        assert sorted(parse_qsl(url.query, keep_blank_values=True)) == sorted(wanted.items()), raw
    assert not mismatches, (len(mismatches), mismatches[:10])
    print(sum(counts.values()), dict(counts), gets, "GETs")
    assert counts == dict(answer=240, rejected=320, disconnect=60) and gets == 1300


def main():
    work = Path(sys.argv[1]) if len(sys.argv) == 3 else None
    sdk = json.loads(Path(sys.argv[2]).read_bytes()) if work else None
    samples = BUILD['cases']()
    packs = {k: json.loads((root/'readback.json').read_bytes()) for k, root in
             [('old', HERE.parent/'serve-implicit-tool-targets-20261222'), ('new', HERE)]}
    assert packs['old']['final_archive_sha256'] == packs['new']['previous_archive_sha256']
    changed = sorted(key for key, h in packs['new']['files'].items() if h != packs['old']['files'][key])
    assert len(changed) == 3 and changed == packs['new']['changed']
    pins = {key: row['final_archive_sha256'] for key, row in packs.items()}
    if sdk:
        data = dict(archives=pins, probes=probes(work, samples['sync/file'], packs),
                    records=PREVIOUS['collect'](samples, sdk))
    else:
        data = json.loads(gzip.decompress(DATA.read_bytes()))
    assert data['archives'] == pins
    for side in ('old', 'new'):
        expected = ['Missing synchronous tool result'] * 2
        if side == 'new':
            expected += ['partial', 'receipt']
        for kind in ('python', 'node'):
            assert data['probes'][kind + '-' + side] == expected + ['complete']
    verify(data['records'], samples)
    old = json.loads(gzip.decompress(PREVIOUS['DATA'].read_bytes()))
    cases = BUILD['SPLIT']['cases']()
    PREVIOUS['verify'](old, cases)
    if sdk:
        assert PREVIOUS['collect'](cases, sdk) == old
    PREVIOUS['previous'](BUILD['SPLIT']['BASE'], sdk)
    if sdk:
        DATA.write_bytes(gzip.compress(json.dumps(data, sort_keys=True, separators=(',', ':')).encode(), mtime=0))


if __name__ == '__main__':
    main()
