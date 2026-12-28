"""Verify the SDK client handoff from the retained L1 records."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy
import sys

if not __debug__:
    raise RuntimeError('Run with assertions enabled')

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as clients

SOURCE = 'aa6638fa9e5316abdd69494144e436c1490be3b2'
PARENT = '7a1b33fb4bc299d78965b74cf8f14854dd73e0c8'
ORIGINAL = HERE.parent / 'serve-sdk-project-defaults-20261222' / 'after.json.gz'


def load(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def verify_defaults(path, excluded, count):
    reference = load(ORIGINAL)
    expected = {version: {mode: {case: row for case, row in cases.items()
                                if case.split('/')[0] not in excluded}
                          for mode, cases in modes.items()}
                for version, modes in reference.items()}
    assert sum(len(rows) for modes in expected.values() for rows in modes.values()) == count
    assert json.dumps(load(path), sort_keys=True) == json.dumps(expected, sort_keys=True)


def delivery(folder, label):
    suffix, files = {'reader': ('', clients.FILES),
                     'followup': ('followup-', clients.FOLLOWUP_FILES),
                     'title': ('title-', clients.PROJECT_TITLE_FILES)}[label]
    previous = HERE.parent / ('serve-speech-contract-' + suffix + '20261228')
    before, now = [load(d / 'readback.json') for d in (previous, folder)]
    assert now['source_commit'] == SOURCE and now['previous_receipt_commit'] == PARENT
    assert now['previous_archive_sha256'] == before['final_archive_sha256']
    assert now['final_archive_sha256'] != now['previous_archive_sha256']
    assert now['installed'] is False and now['cross_archive_rejections'] == 2
    assert set(files) == set(before['files']) == set(now['files'])
    assert {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in files} == now['files']
    expected = ['tools/serve_responses/stream_client.py']
    if suffix:
        expected.append('tools/serve_responses/write_client.py')
    assert sorted(p for p in files if before['files'][p] != now['files'][p]) == now['changed'] == expected
    verify_defaults(folder / 'defaults.json.gz', {'eval'} if suffix else {'eval', 'write', 'delete'},
                    1040 if suffix else 720)
    replay = load(folder / 'project.json.gz')
    assert replay == load(previous / 'project.json.gz')
    runpy.run_path(str(HERE.parent / 'serve-stream-options-20261228/project.py'))['verify'](replay)
    print(label, len(files), 'files, SDK defaults and 1440 project controls verified')


def check_clients():
    rows = (HERE / 'batch-evals.sha256').read_text().splitlines()
    files = {name: signature for signature, name in (line.split('  ') for line in rows)}
    modules = {'tools/serve_responses/' + name + '.' + ext
               for name in ('write_client', 'batch_results', 'eval_client')
               for ext in ('py', 'mjs', 'd.mts')}
    assert set(files) == set(clients.FILES) | modules | {'tools/serve_responses/eval_client.d.ts'}
    assert len(files) == len(rows) == 18
    assert all(sha256((ROOT / p).read_bytes()).hexdigest() == digest for p, digest in files.items())
    result = load(HERE / 'clients.json')
    assert set(result['older_failed_batch_tests']) == {
        'test_receipt_from_first_read_can_pin_a_later_async_read',
        'test_second_file_is_rechecked_even_when_same_length'}
    assert set(result['python']) == set(load(ORIGINAL))
    for entry in result['python'].values():
        assert entry['older_failed_get_pairs'] == 3 and entry['adapter_tests'] == 5
        assert entry['batch_eval_tests'] == 35
        for stage, observed in [('before', 'later'), ('after', 'initial')]:
            assert entry[stage] == {k: ['initial', observed] for k in ('batch', 'eval', 'responses')}
    assert set(result['node']) == {'node-6.34.0', 'node-7.47.0'}
    for version, entry in result['node'].items():
        pages, fields = entry['pages'], entry['required_fields']
        assert version[5:] == pages['version'] == fields['version']
        assert pages['calls'] == 44 and pages['write_lookups'] == 7 and pages['repeated_cursor']
        assert pages['verified_pages'] == 2 and pages['foreign_status'] == 404 and pages['bound_run_requests']
        assert fields['required_fields'] == 31 and fields['requests'] == 187
    baseline = load(HERE.parent / 'serve-batch-download-20261221/results.json.gz')
    assert result['batch'] == dict(modes=len(baseline), cases=sum(map(len, baseline.values())),
                                   gets=sum(v[1] for cases in baseline.values() for v in cases.values()))
    verify_defaults(HERE / 'source.json.gz', set(), 1120)
    print('18 source checks and 1120 SDK controls verified')


if __name__ == '__main__':
    check_clients()
    delivery(HERE, 'reader')
