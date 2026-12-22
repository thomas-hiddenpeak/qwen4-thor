"""Replay recorded GETs offline. Pass an SDK path table to collect on in-memory transports."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import runpy
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VERSIONS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0')
DATA = HERE / "observed.json.gz"


def collect(samples, sdk):
    payload = json.dumps(samples).encode()

    def run(version):
        command = ([sdk[version], "-IB", HERE / "client.py", ROOT] if version.startswith("python-")
                   else ["node", HERE / "client.mjs", ROOT, sdk[version]])
        return json.loads(subprocess.check_output(command, input=payload, timeout=85))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(VERSIONS, pool.map(run, VERSIONS), strict=True))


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
    assert counts == dict(answer=280, rejected=680, disconnect=100) and gets == 1880


def previous(base, sdk):
    # Compare the canonical output of every old case including all GET paths.
    old = runpy.run_path(str(base/'verify.py'))
    archive = json.loads(gzip.decompress(old['DATA'].read_bytes()))
    samples = old['BUILD']['cases']()
    for group, folder in old['FOLDERS'].items():
        run = runpy.run_path(str(folder/'verify.py'))
        observed = archive[group]['observed']
        old['check'](group, samples[group], observed, VERSIONS)
        if sdk:
            assert old['canonical'](observed) == old['canonical'](run['collect'](samples[group], sdk))
        assert archive[group]['previous_sha256'] == old['previous'](folder, run, sdk)


def main():
    sdk = json.loads(Path(sys.argv[1]).read_bytes()) if len(sys.argv) == 2 else None
    builder = runpy.run_path(str(HERE / 'cases.py'))
    samples = builder['cases']()
    records = collect(samples, sdk) if sdk else json.loads(gzip.decompress(DATA.read_bytes()))
    verify(records, samples)
    previous(builder['BASE'], sdk)
    if sdk:
        DATA.write_bytes(gzip.compress(json.dumps(records, sort_keys=True, separators=(',', ':')).encode(), mtime=0))


if __name__ == '__main__':
    main()
