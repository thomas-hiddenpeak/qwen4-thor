"""Replay recorded GETs offline. Pass an SDK path table to collect on in-memory transports."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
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
    assert counts == dict(answer=320, rejected=880, disconnect=40) and gets == 1920


def previous(sdk=None):
    # Reuse the exact prior requests and expected GET paths. Never rewrite
    # the published observation archive when checking the shared helper.
    folder = HERE.parent / "serve-confirmed-tool-inputs-20261222"
    runner = runpy.run_path(str(folder / 'verify.py'))
    samples = runpy.run_path(str(folder / 'cases.py'))['cases']()
    archive = json.loads(gzip.decompress(runner['DATA'].read_bytes()))
    runner['verify'](archive, samples)
    observed = runner['collect'](samples, sdk) if sdk else archive
    encoded = lambda x: json.dumps(x, sort_keys=True, separators=(',', ':')).encode()
    assert encoded(observed) == encoded(archive)
    summary = dict(sha256=sha256(encoded(observed)).hexdigest(), rows=len(samples), versions=len(VERSIONS))
    path = HERE / 'previous.json'
    if sdk:
        path.write_text(json.dumps(summary, indent=2) + '\n')
    else:
        assert json.loads(path.read_bytes()) == summary


def main():
    samples = runpy.run_path(str(HERE / "cases.py"))["cases"]()
    if len(sys.argv) == 1:
        verify(json.loads(gzip.decompress(DATA.read_bytes())), samples)
        previous()
    else:
        sdk = json.loads(Path(sys.argv[1]).read_bytes())
        records = collect(samples, sdk)
        verify(records, samples)
        previous(sdk)
        DATA.write_bytes(gzip.compress(json.dumps(records, separators=(",", ":"), sort_keys=True).encode(), mtime=0))


if __name__ == "__main__":
    main()
