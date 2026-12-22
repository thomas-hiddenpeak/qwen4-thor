"""Replay known fixed-parent GET calls with the existing official SDK drivers."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
DATA = HERE / 'observed.json.gz'
BUILD = runpy.run_path(str(HERE / 'cases.py'))
FOLDERS = {'project': BUILD['MCP'], 'media': BUILD['VIDEO']}


def canonical(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True).encode()


def previous(folder, run, sdk):
    archive = json.loads(gzip.decompress(run['DATA'].read_bytes()))
    rows = runpy.run_path(str(folder / 'cases.py'))['cases']()
    run['verify'](archive, rows)
    if sdk:
        assert canonical(run['collect'](rows, sdk)) == canonical(archive)
    return sha256(canonical(archive)).hexdigest()


def check(group, rows, records, versions):
    counts, gets, errors = Counter(), 0, []
    assert set(records) == set(versions)
    for version in versions:
        data = records[version]
        assert data['version'] == version.split('-')[1]
        for mode in (['node'] if version.startswith('node-') else ['sync', 'async_']):
            measured = data[mode]
            assert len(measured) == len(rows) * 2
            for key, row in rows.items():
                for beta in (False, True):
                    label = ('beta-' if beta else '') + key
                    value, sent = measured[label]
                    stage = row['outcome']
                    expected = row['answer'] if stage == 'answer' else stage
                    if canonical(value) != canonical(expected) or len(sent) != row['calls']:
                        errors.append((version, mode, label, str(value)[:42], len(sent), stage, row['calls']))
                        continue
                    counts[stage] += 1
                    gets += len(sent)
                    for offset, path in enumerate(sent):
                        parsed = urlsplit(path)
                        assert not (parsed.scheme or parsed.netloc or parsed.fragment)
                        assert parsed.path == '/v1/responses/' + row['rid'] + ('/input_items' if offset else '')
                        wanted = {'beta': 'true'} if beta else {}
                        if offset:
                            wanted.update(limit=str(row['limit']), order='asc')
                        if offset >= 2:
                            wanted['after'] = row['pages'][offset-2]['last_id']
                        assert sorted(parse_qsl(parsed.query, keep_blank_values=True)) == sorted(wanted.items())
    assert not errors, (group, len(errors), errors[:8])
    expected = {'project': (200, 560, 40, 1240), 'media': (260, 240, 20, 1040)}
    assert (counts['answer'], counts['rejected'], counts['disconnect'], gets) == expected[group]
    print(group, dict(counts), gets, 'GETs')


def main():
    sdk = json.loads(Path(sys.argv[1]).read_bytes()) if len(sys.argv) == 2 else None
    records = {} if sdk else json.loads(gzip.decompress(DATA.read_bytes()))
    samples = BUILD['cases']()
    for group, folder in FOLDERS.items():
        run = runpy.run_path(str(folder / 'verify.py'))
        if sdk:
            records[group] = dict(observed=run['collect'](samples[group], sdk))
        check(group, samples[group], records[group]['observed'], run['VERSIONS'])
    for group, folder in FOLDERS.items():
        digest = previous(folder, runpy.run_path(str(folder / 'verify.py')), sdk)
        if sdk:
            records[group]['previous_sha256'] = digest
        else:
            assert records[group]['previous_sha256'] == digest
    if sdk:
        DATA.write_bytes(gzip.compress(canonical(records), mtime=0))


if __name__ == '__main__':
    main()
